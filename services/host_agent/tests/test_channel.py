"""Run: PYTHONPATH=services python -m unittest host_agent.tests.test_channel -v"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.frames import Close
from websockets.http11 import Response

from host_agent import channel, config

REAL_BACKOFF = channel.backoff


class FakeClient:
    def assignments(self):
        return {'projects': [{'project_id': 7}]}


class FakeSocket:
    def __init__(self, frames=(), code=None, then=None, closed=False):
        self.frames, self.code, self.then, self.sent = list(frames), code, then, []
        self.closed = closed

    def _gone(self):
        return ConnectionClosed(Close(self.code, '') if self.code else None, None)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def send(self, raw):
        if self.closed:
            raise self._gone()
        self.sent.append(json.loads(raw))

    def recv(self, timeout=None):
        if self.frames:
            return json.dumps(self.frames.pop(0))
        if self.then:
            self.then()
            raise TimeoutError
        raise self._gone()


class FakeHttp:
    def __init__(self, polls, stop):
        self.polls, self.stop, self.replies = list(polls), stop, []

    def post(self, url, *, headers, json, timeout):
        if url.endswith('/reply/'):
            self.replies.extend(json['results'])
            return mock.Mock(status_code=200)
        if not self.polls:
            self.stop()
        reqs = self.polls.pop(0) if self.polls else []
        return mock.Mock(status_code=200, json=lambda: {'reqs': reqs})


READ = {'t': 'req', 'id': 'a' * 32, 'op': 'read', 'args': {'project_id': 7, 'path': 'hi.txt'},
        'deadline_ms': 5000}  # fmt: skip


class ChannelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        ref = Path(self.tmp, 'projects', '7', 'ref')
        ref.mkdir(parents=True)
        (ref / 'hi.txt').write_text('hello from the box\n')
        self.cfg = config.Config(
            url='https://uat.varic.ai', token='t' * 8, name='b', workspace_root=self.tmp
        )
        patcher = mock.patch.object(channel, 'backoff', return_value=0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def channel(self, *sockets):
        queue, urls = list(sockets), []

        def connect(url, **opts):
            urls.append(url)
            item = queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        return channel.Channel(self.cfg, FakeClient(), connect=connect), queue, urls

    def test_reconnects_after_a_drop_and_answers_on_both_connections(self):
        first = FakeSocket([READ], code=1006)
        ch, queue, urls = self.channel(first)
        second = FakeSocket([dict(READ, id='b' * 32)], then=ch.stop)
        queue.append(second)
        ch.run()
        ch.pool.shutdown(wait=True)

        self.assertEqual(urls, ['wss://uat.varic.ai/box/ws/'] * 2)
        for sock, rid in ((first, 'a' * 32), (second, 'b' * 32)):
            hello, answer = sock.sent[0], sock.sent[-1]
            self.assertEqual(hello['t'], 'hello')
            self.assertEqual(hello['projects'], [{'id': 7, 'head': ''}])
            self.assertEqual((answer['t'], answer['id'], answer['ok']), ('res', rid, True))
            self.assertIn('hello from the box', answer['data']['text'])

    def test_superseded_or_revoked_stops_for_good_and_says_why(self):
        cases = [(c, closed) for c in (4409, 4401) for closed in (False, True)]
        for code, closed in cases:
            with self.subTest(code=code, closed_before_hello=closed):
                ch, queue, urls = self.channel(FakeSocket(code=code, closed=closed))
                queue.append(FakeSocket(then=ch.stop))
                with self.assertLogs('varic.host_agent', 'ERROR') as logs:
                    ch.run()
                words = 'standing down' if code == 4409 else 'not valid'
                self.assertEqual(len(urls), 1, 'it must not reconnect')
                self.assertTrue(ch.stopping.is_set())
                self.assertIn(words, ' '.join(logs.output))

    def test_a_proxy_that_strips_upgrade_falls_back_to_long_poll(self):
        stripped = InvalidStatus(Response(426, 'Upgrade Required', Headers()))
        ch, _, _ = self.channel(stripped)
        ch.http = FakeHttp([[READ]], stop=ch.stop)
        ch.run()
        ch.pool.shutdown(wait=True)

        [answer] = ch.http.replies
        self.assertEqual((answer['id'], answer['ok']), ('a' * 32, True))

    def test_a_varic_that_is_down_is_retried_on_the_socket_not_long_polled(self):
        down = InvalidStatus(Response(502, 'Bad Gateway', Headers()))
        ch, queue, urls = self.channel(down)
        queue.append(FakeSocket(then=ch.stop))
        ch.http = FakeHttp([], stop=ch.stop)
        ch.run()
        self.assertEqual(len(urls), 2)
        self.assertEqual(ch.http.replies, [])

    def test_a_request_past_its_deadline_is_never_executed(self):
        ch, _, _ = self.channel()
        sent = []
        with mock.patch.object(channel.executor, 'execute') as execute:
            ch._answer(sent.append, dict(READ, deadline_ms=0))
        execute.assert_not_called()
        self.assertEqual(sent, [])

    def test_backoff_is_capped_with_jitter(self):
        self.assertEqual(REAL_BACKOFF(0, rand=lambda a, b: 1.0), 1)
        self.assertEqual(REAL_BACKOFF(10, rand=lambda a, b: 1.0), 60)
        self.assertEqual(REAL_BACKOFF(10, rand=lambda a, b: b), 78)


if __name__ == '__main__':
    unittest.main()
