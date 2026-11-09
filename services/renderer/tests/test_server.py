"""The render sidecar: what it answers, what it refuses, and what it leaves behind.

Hermetic: a REAL server on a temp unix socket, with the render function injected — a fake
for the status codes, a `sleep` child for the wall. Nothing here starts Chromium except the
one case at the bottom, which is skipped when Playwright or its browser is absent. Every
child is handed a private HOME inside the test's own temp dir; the real one is never written.

Run from services/:
    PYTHONPATH=. python3 -m unittest renderer.tests.test_server -v
"""

import functools
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from llm_core.outputs import MAX_BYTES

from .. import health, probe, server

PDF = b'%PDF-1.4 fake'


class Harness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='rnd-')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.sock = os.path.join(self.tmp, 's')
        quiet = mock.patch.object(server.Handler, 'log_message', lambda *a, **k: None)
        quiet.start()
        self.addCleanup(quiet.stop)

    def serve(self, render=lambda html: PDF, **kwargs):
        srv = server.Server(self.sock, render=render, **kwargs)
        thread = threading.Thread(target=srv.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv

    def req(self, method, path, body=None, headers=None):
        conn = health.UnixHTTPConnection(self.sock, timeout=20)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            return resp.status, resp.getheader('Content-Type'), resp.read()
        finally:
            conn.close()

    def render(self, html=b'<p>hi</p>'):
        return self.req('POST', '/render/pdf', body=html)

    def error(self, status, body):
        payload = json.loads(body)
        self.assertEqual(sorted(payload), ['detail', 'error'], payload)
        self.assertLessEqual(len(payload['detail']), 200)
        return payload['error']


class AMalformedRequestIsARefusal(Harness):
    def raw(self, request: bytes, half_close=False):
        import socket

        self.serve()
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(10)
            conn.connect(self.sock)
            conn.sendall(request)
            if half_close:
                conn.shutdown(socket.SHUT_WR)
            answer = b''
            while chunk := conn.recv(65536):
                answer += chunk
        return answer

    def test_a_length_that_is_not_plain_digits_is_411_not_a_traceback(self):
        for length in ('\u00b2', '9' * 5000):
            head = f'POST /render/pdf HTTP/1.1\r\nContent-Length: {length}\r\n\r\n'
            answer = self.raw(head.encode('latin-1'))
            self.assertTrue(answer.startswith(b'HTTP/1.1 411 '), answer[:60])

    def test_a_body_shorter_than_it_claimed_is_not_rendered(self):
        answer = self.raw(
            b'POST /render/pdf HTTP/1.1\r\nContent-Length: 500\r\n\r\n<p>trunc', half_close=True
        )
        self.assertTrue(answer.startswith(b'HTTP/1.1 400 '), answer[:60])

    def test_a_request_line_that_is_not_http_still_gets_its_400(self):
        # No version was parsed, so the stock answer is a bare HTTP/0.9 body with no status line.
        self.assertIn(b'Error code: 400', self.raw(b'\x00\x01\x02\r\n\r\n'))
        self.assertEqual(self.render()[0], 200, 'the server did not survive it')


class TheProbeReportsWhatTheApiWouldGet(Harness):
    """`renderer.probe` is how the container check asks from a neighbour: HTML on stdin,
    exit 0 only on a PDF."""

    def ask(self, html):
        out = io.StringIO()
        stdin = mock.Mock(buffer=io.BytesIO(html))
        with mock.patch.object(sys, 'stdin', stdin), mock.patch.object(sys, 'stdout', out):
            return probe.main(self.sock), out.getvalue()

    def test_a_pdf_is_exit_zero_and_named(self):
        self.serve()
        code, line = self.ask(b'<p>hi</p>')
        self.assertEqual(code, 0)
        self.assertTrue(line.startswith("200 b'%PDF' "), line)

    def test_a_refusal_is_exit_one_with_its_status(self):
        self.serve()
        code, line = self.ask(b'')
        self.assertEqual(code, 1)
        self.assertTrue(line.startswith('400 '), line)

    def test_no_server_is_exit_one_and_says_unreachable(self):
        code, line = self.ask(b'<p>hi</p>')
        self.assertEqual(code, 1)
        self.assertTrue(line.startswith('unreachable '), line)


class WhatItAnswers(Harness):
    def test_html_in_pdf_out(self):
        seen = []
        self.serve(lambda html: seen.append(html) or PDF)
        status, ctype, body = self.render(b'<h1>report</h1>')
        self.assertEqual((status, ctype, body), (200, 'application/pdf', PDF))
        self.assertEqual(seen, [b'<h1>report</h1>'])

    def test_health_is_503_until_the_boot_render_has_passed(self):
        srv = self.serve()
        self.assertEqual(self.req('GET', '/healthz')[0], 503)
        self.assertEqual(health.main(self.sock), 1)
        srv.self_test()
        status, _, body = self.req('GET', '/healthz')
        self.assertEqual((status, json.loads(body)), (200, {'ok': True, 'busy': 0, 'max': 2}))
        self.assertEqual(health.main(self.sock), 0)

    def test_a_boot_render_that_is_not_a_pdf_never_reports_healthy(self):
        srv = self.serve(lambda html: b'<p>ok</p>')
        srv.self_test()
        self.assertEqual(self.req('GET', '/healthz')[0], 503)

    def test_a_boot_render_that_raises_never_reports_healthy(self):
        def boom(html):
            raise server.RenderError('render_failed', 'no chromium')

        srv = self.serve(boom)
        with mock.patch.object(sys, 'stderr', io.StringIO()) as said:
            srv.self_test()
        self.assertIn('self-test failed: no chromium', said.getvalue())
        self.assertEqual(self.req('GET', '/healthz')[0], 503)

    def test_the_health_client_says_down_when_there_is_no_socket(self):
        self.assertEqual(health.main(os.path.join(self.tmp, 'absent')), 1)

    def test_a_pdf_over_the_chat_cap_is_returned_for_the_caller_to_refuse(self):
        # `Outputs._render` owns the sentence about the cap; a 413 here would replace it.
        big = b'%PDF' + b'0' * MAX_BYTES
        self.serve(lambda html: big)
        status, _, body = self.render()
        self.assertEqual((status, len(body)), (200, len(big)))

    def test_a_stale_socket_is_replaced_and_any_local_user_may_connect(self):
        open(self.sock, 'w').close()
        self.serve()
        self.assertEqual(os.stat(self.sock).st_mode & 0o777, 0o666)
        self.assertEqual(self.render()[0], 200)


class WhatItRefuses(Harness):
    def test_empty_body_is_400(self):
        self.serve()
        status, ctype, body = self.render(b'')
        self.assertEqual((status, ctype), (400, 'application/json'))
        self.assertEqual(self.error(status, body), 'empty')

    def test_no_content_length_is_411(self):
        self.serve()
        conn = health.UnixHTTPConnection(self.sock, timeout=5)
        self.addCleanup(conn.close)
        conn.putrequest('POST', '/render/pdf')
        conn.endheaders()
        resp = conn.getresponse()
        self.assertEqual(resp.status, 411)
        self.assertEqual(self.error(411, resp.read()), 'length_required')

    def test_html_over_the_cap_is_413_and_never_rendered(self):
        seen = []
        self.serve(lambda html: seen.append(1) or PDF)
        status, _, body = self.render(b'x' * (MAX_BYTES + 1))
        self.assertEqual(status, 413)
        self.assertEqual(self.error(status, body), 'too_large')
        self.assertEqual(seen, [])

    def test_a_failed_render_is_422_with_a_short_pathless_detail(self):
        def boom(html):
            raise server.RenderError(
                'render_failed',
                'Executable missing at /ms-playwright/chromium-1/chrome see /tmp/r-1/log '
                + 'x' * 400,
            )

        self.serve(boom)
        status, _, body = self.render()
        self.assertEqual(status, 422)
        self.assertEqual(self.error(status, body), 'render_failed')
        detail = json.loads(body)['detail']
        self.assertNotIn('/ms-playwright', detail)
        self.assertNotIn('/tmp', detail)
        self.assertIn('Executable missing', detail)

    def test_a_render_that_dies_unexpectedly_is_422_not_a_dropped_connection(self):
        def boom(html):
            raise OSError('cannot fork')

        self.serve(boom)
        status, _, body = self.render()
        self.assertEqual((status, self.error(status, body)), (422, 'render_failed'))

    def test_a_pdf_far_over_the_cap_is_500(self):
        self.serve(lambda html: b'%PDF' + b'0' * (4 * MAX_BYTES))
        status, _, body = self.render()
        self.assertEqual((status, self.error(status, body)), (500, 'pdf_too_large'))

    def test_wrong_path_is_404_and_wrong_method_is_405(self):
        self.serve()
        for method, path, want in (
            ('GET', '/nope', 404),
            ('POST', '/render/png', 404),
            ('GET', '/render/pdf', 405),
            ('POST', '/healthz', 405),
            ('PUT', '/render/pdf', 405),
        ):
            status, _, body = self.req(method, path, body=b'x' if method != 'GET' else None)
            self.assertEqual(status, want, (method, path))
            self.error(status, body)

    def test_no_free_slot_is_429_and_the_slot_comes_back(self):
        started, release = threading.Event(), threading.Event()

        def slow(html):
            started.set()
            release.wait(10)
            return PDF

        self.serve(slow, max_concurrent=1, slot_wait_s=0.05)
        first = []
        holder = threading.Thread(target=lambda: first.append(self.render()))
        holder.start()
        self.assertTrue(started.wait(5))
        self.assertEqual(json.loads(self.req('GET', '/healthz')[2])['busy'], 1)
        status, _, body = self.render()
        self.assertEqual((status, self.error(status, body)), (429, 'busy'))
        release.set()
        holder.join()
        self.assertEqual(first[0][0], 200)
        self.assertEqual(json.loads(self.req('GET', '/healthz')[2])['busy'], 0)
        self.assertEqual(self.render()[0], 200)

    def test_a_failed_render_gives_its_slot_back(self):
        def boom(html):
            raise server.RenderError('render_failed', 'nope')

        self.serve(boom, max_concurrent=1, slot_wait_s=0.05)
        self.assertEqual([self.render()[0] for _ in range(3)], [422, 422, 422])


def child(code, *args):
    return [sys.executable, '-c', code, *args]


class OneChildPerRender(Harness):
    def run_child(self, code, *args, wall_s=10):
        return server.render_in_child(
            b'<p>hi</p>', argv=child(code, *args), wall_s=wall_s, tmp=self.tmp
        )

    def test_the_child_gets_the_html_on_stdin_and_answers_on_stdout(self):
        out = self.run_child('import sys; sys.stdout.buffer.write(sys.stdin.buffer.read()[::-1])')
        self.assertEqual(out, b'>p/<ih>p<')

    def test_the_child_has_a_private_home_that_is_gone_afterwards(self):
        code = (
            'import os, sys\n'
            'home = os.environ["HOME"]\n'
            'open(os.path.join(home, "profile"), "w").close()\n'
            'sys.stdout.write(home + "|" + os.environ["TMPDIR"])'
        )
        home, tmpdir = self.run_child(code).decode().split('|')
        self.assertEqual(os.path.dirname(home), self.tmp)
        self.assertTrue(os.path.basename(home).startswith('r-'))
        self.assertEqual(tmpdir, home, 'Chromium profile dirs must die with the HOME')
        self.assertNotEqual(home, os.path.expanduser('~'))
        self.assertFalse(os.path.exists(home))

    def test_a_child_that_exits_nonzero_is_a_failed_render_with_its_last_words(self):
        with self.assertRaises(server.RenderError) as caught:
            self.run_child(
                'import sys; sys.stderr.write("noise\\nTimeout 20000ms exceeded\\n"); sys.exit(1)'
            )
        self.assertEqual(caught.exception.code, 'render_failed')
        self.assertEqual(caught.exception.detail, 'Timeout 20000ms exceeded')
        self.assertEqual(os.listdir(self.tmp), [])

    def test_a_child_past_the_wall_is_killed_with_everything_it_started(self):
        # The grandchild leads a session of its OWN, as Chromium does under Playwright: killing
        # the worker's process group alone leaves it running, holding the pipes open.
        pids = os.path.join(self.tmp, 'pids')
        code = (
            'import os, subprocess, sys, time\n'
            'nap = [sys.executable, "-c", "import time; time.sleep(30)"]\n'
            'kid = subprocess.Popen(nap, start_new_session=True)\n'
            'open(sys.argv[1], "w").write(f"{os.getpid()} {kid.pid}")\n'
            'os.rename(sys.argv[1], sys.argv[1] + ".ready")\n'
            'time.sleep(60)'
        )
        began = time.monotonic()
        with self.assertRaises(server.RenderError) as caught:
            self.run_child(code, pids, wall_s=1.5)
        self.assertEqual(caught.exception.code, 'timeout')
        self.assertLess(time.monotonic() - began, 10)
        with open(pids + '.ready') as fh:
            parent, grandchild = (int(p) for p in fh.read().split())
        for pid in (parent, grandchild):
            self.assertTrue(_gone(pid), f'pid {pid} outlived the wall')
        self.assertEqual(os.listdir(self.tmp), ['pids.ready'], 'the HOME outlived the wall')

    def test_the_wall_is_504_and_the_next_request_is_served(self):
        calls = []

        def render(html):
            calls.append(1)
            if len(calls) == 1:
                return server.render_in_child(
                    html, argv=child('import time; time.sleep(60)'), wall_s=0.3, tmp=self.tmp
                )
            return PDF

        self.serve(render)
        status, _, body = self.render()
        self.assertEqual((status, self.error(status, body)), (504, 'timeout'))
        self.assertEqual(self.render()[0], 200)


def _gone(pid, within=5.0):
    """True once `pid` is dead. A killed grandchild is reaped by init a moment later — where
    there is an init. In a container whose pid 1 reaps nothing (the test gate's) it stays a
    zombie for ever, still answering signal 0, and a zombie is as dead as a process gets."""
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        if _zombie(pid):
            return True
        time.sleep(0.05)
    return False


def _zombie(pid):
    try:
        with open(f'/proc/{pid}/stat') as fh:  # Linux only; elsewhere init reaps
            return fh.read().rsplit(')', 1)[1].split()[0] == 'Z'
    except (OSError, IndexError):
        return False


def _browsers_path():
    """Where this machine's Playwright keeps Chromium. Resolved HERE because the child's HOME
    is private, and Playwright's default cache is derived from HOME. Read, never written."""
    explicit = os.environ.get('PLAYWRIGHT_BROWSERS_PATH')
    if explicit:
        return explicit
    sub = 'Library/Caches/ms-playwright' if sys.platform == 'darwin' else '.cache/ms-playwright'
    return os.path.join(os.path.expanduser('~'), sub)


def _playwright_importable():
    try:
        import playwright.sync_api  # noqa: F401
    except Exception:  # noqa: BLE001 — not installed or half-installed
        return False
    return True


@unittest.skipUnless(_playwright_importable(), 'playwright not installed')
class ARealChromiumBehindTheRealWorker(Harness):
    def test_the_real_worker_renders_a_real_pdf_through_the_socket(self):
        render = functools.partial(server.render_in_child, tmp=self.tmp)
        with mock.patch.dict(os.environ, {'PLAYWRIGHT_BROWSERS_PATH': _browsers_path()}):
            try:
                server.render_in_child(b'<p>probe</p>', tmp=self.tmp)
            except server.RenderError as exc:
                self.skipTest(f'no chromium here: {exc.detail}')
            srv = self.serve(render)
            srv.self_test()
            self.assertEqual(self.req('GET', '/healthz')[0], 200)
            status, ctype, body = self.render(b'<h1>Quarterly report</h1>')
        self.assertEqual((status, ctype), (200, 'application/pdf'))
        self.assertEqual(body[:4], b'%PDF')
        self.assertEqual(os.listdir(self.tmp), ['s'])


if __name__ == '__main__':
    unittest.main()
