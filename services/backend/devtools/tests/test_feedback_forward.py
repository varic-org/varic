"""Feedback sent from the desktop app reaches the hosted server, not only this machine's DB.

On the desktop profile (`settings.FEEDBACK_FORWARD_URL` set) `POST /feedback/` keeps the row
and hands `forward_feedback` to `core.background`; the task POSTs the same six fields the
old local server passed through, with `X-Voice-Token`, and marks the row `sent` or `failed`.
A `failed` or still-`pending` row goes again with the next feedback sent. Hosted has no
such setting: nothing is submitted and the row's state stays blank.

The "hosted server" is an `http.server` on 127.0.0.1; nothing leaves this machine.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_feedback_forward
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_feedback_forward
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings, tag

from .. import feedback_forward
from ..models import Feedback
from ..tasks import forward_feedback


class _Hosted:
    """A loopback stand-in for the hosted server: records each request, answers `status`."""

    def __init__(self):
        self.seen, self.status = [], 200
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
                stub.seen.append((self.path, dict(self.headers.items()), json.loads(body)))
                self.send_response(stub.status)
                self.send_header('Content-Length', '2')
                self.end_headers()
                self.wfile.write(b'{}')

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.server.server_port}/api/devtools/feedback/'

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def _closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class _App(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(self.user)

    def send(self, **fields):
        body = {'type': 'idea', 'body': 'a harmless idea', 'source': 'desktop', **fields}
        res = self.client.post('/api/devtools/feedback/', body, content_type='application/json')
        self.assertEqual(res.status_code, 200, res.content)
        return Feedback.objects.get(pk=res.json()['id'])


@tag('desktop')
class FromTheDesktop(_App):
    def setUp(self):
        super().setUp()
        self.hosted = _Hosted()
        self.addCleanup(self.hosted.close)
        on = override_settings(
            FEEDBACK_FORWARD_URL=self.hosted.url, FEEDBACK_FORWARD_TOKEN='not-a-real-token'
        )
        on.enable()
        self.addCleanup(on.disable)

    def test_it_is_kept_here_and_handed_to_the_background_not_sent_in_the_request(self):
        with patch('core.background.submit') as submit:
            row = self.send()
        submit.assert_called_once_with(forward_feedback)
        self.assertEqual(row.forward_state, 'pending')
        self.assertEqual(self.hosted.seen, [])

    def test_the_hosted_server_gets_the_same_fields_and_the_shared_token(self):
        with patch('core.background.submit'):
            row = self.send(app_version='0.3.0', page='/board', logs='H4sIAAAA')
        forward_feedback()
        ((path, headers, body),) = self.hosted.seen
        self.assertEqual(path, '/api/devtools/feedback/')
        self.assertEqual(headers['X-Voice-Token'], 'not-a-real-token')
        self.assertNotIn('Cookie', headers)
        self.assertNotIn('Authorization', headers)
        self.assertEqual(
            body,
            {
                'type': 'idea',
                'body': 'a harmless idea',
                'source': 'desktop',
                'app_version': '0.3.0',
                'page': '/board',
                'logs': 'H4sIAAAA',
            },
        )
        row.refresh_from_db()
        self.assertEqual(row.forward_state, 'sent')

    def test_a_sent_row_is_not_sent_twice(self):
        with patch('core.background.submit'):
            self.send()
        forward_feedback()
        forward_feedback()
        self.assertEqual(len(self.hosted.seen), 1)

    def test_a_refusal_is_marked_failed_and_goes_again_with_the_next_one(self):
        self.hosted.status = 503
        with patch('core.background.submit'):
            first = self.send(body='first')
        forward_feedback()
        first.refresh_from_db()
        self.assertEqual(first.forward_state, 'failed')
        self.hosted.status = 200
        with patch('core.background.submit'):
            second = self.send(body='second')
        forward_feedback()
        self.assertEqual(
            [seen[2]['body'] for seen in self.hosted.seen], ['first', 'first', 'second']
        )
        for row in (first, second):
            row.refresh_from_db()
            self.assertEqual(row.forward_state, 'sent')

    def test_offline_marks_it_failed_and_stops_asking(self):
        url = f'http://127.0.0.1:{_closed_port()}/api/devtools/feedback/'
        with patch('core.background.submit'), override_settings(FEEDBACK_FORWARD_URL=url):
            rows = [self.send(body='one'), self.send(body='two')]
            with patch.object(
                feedback_forward.requests, 'post', wraps=feedback_forward.requests.post
            ) as post:
                forward_feedback()
        self.assertEqual(post.call_count, 1)
        states = [Feedback.objects.get(pk=row.pk).forward_state for row in rows]
        self.assertEqual(states, ['failed', 'pending'])

    def test_no_token_sends_no_token_header(self):
        with patch('core.background.submit'), override_settings(FEEDBACK_FORWARD_TOKEN=''):
            self.send()
            forward_feedback()
        self.assertNotIn('X-Voice-Token', self.hosted.seen[0][1])


class TheTokenGoesOnlyToItsServer(SimpleTestCase):
    """The app's shared token is its default server's (`VOICE_TOKEN_ORIGIN`). Pointed at any
    other server -- a company's own -- the desktop profile forwards feedback without it.

    `config.settings_desktop` is read in a child: it is a settings module, read once per process.
    """

    BACKEND = Path(__file__).resolve().parents[2]

    def token(self, varic_url, origin):
        with tempfile.TemporaryDirectory() as data:
            env = {
                'PATH': os.environ.get('PATH', ''),
                'HOME': data,
                'PYTHONPATH': str(self.BACKEND.parent),
                'DJANGO_SETTINGS_MODULE': 'config.settings_desktop',
                'VARIC_DATA_DIR': data,
                'VARIC_PORT': '8123',
                'VARIC_INSTALL_SECRET': 's' * 64,
                'VARIC_HOST_TOKEN': 'h' * 64,
                'VARIC_URL': varic_url,
                'VOICE_TOKEN': 'not-a-real-token',
                **({'VOICE_TOKEN_ORIGIN': origin} if origin is not None else {}),
            }
            code = (
                'import json, os; from django.conf import settings; '
                'print(json.dumps([settings.FEEDBACK_FORWARD_URL, settings.FEEDBACK_FORWARD_TOKEN,'
                " os.environ.get('VOICE_TOKEN')]))"
            )
            out = subprocess.run(
                [sys.executable, '-c', code],
                cwd=self.BACKEND,
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
                check=True,
            )
        return json.loads(out.stdout.strip().splitlines()[-1])

    def test_its_own_server_gets_it(self):
        url, token, left = self.token('https://varic.example', 'https://varic.example')
        self.assertEqual(url, 'https://varic.example/api/devtools/feedback/')
        self.assertEqual(token, 'not-a-real-token')
        self.assertIsNone(left, 'popped from the environment')

    def test_its_own_server_spelled_differently_still_gets_it(self):
        for url, origin in (
            ('https://Varic.Example:443/', 'https://varic.example'),
            ('https://varic.example', 'HTTPS://VARIC.EXAMPLE/'),
            ('http://localhost:5175', 'http://LOCALHOST:5175'),
        ):
            self.assertEqual(self.token(url, origin)[1], 'not-a-real-token', (url, origin))

    def test_a_lookalike_or_other_port_does_not(self):
        for url in (
            'https://varic.example:8443',
            'http://varic.example',
            'https://varic.example.evil',
        ):
            self.assertEqual(self.token(url, 'https://varic.example')[1], '', url)

    def test_any_other_server_gets_the_feedback_without_it(self):
        for origin in ('https://varic.example', '', None):
            url, token, left = self.token('https://varic.acme.com', origin)
            self.assertEqual(url, 'https://varic.acme.com/api/devtools/feedback/')
            self.assertEqual(token, '', origin)
            self.assertIsNone(left)


@override_settings(FEEDBACK_FORWARD_URL='')
class OnHosted(_App):
    def test_nothing_is_forwarded_and_the_row_says_so(self):
        with patch('core.background.submit') as submit:
            row = self.send()
        submit.assert_not_called()
        self.assertEqual(row.forward_state, '')
        with patch.object(feedback_forward.requests, 'post') as post:
            forward_feedback()
        post.assert_not_called()
