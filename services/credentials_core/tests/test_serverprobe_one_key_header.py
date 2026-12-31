"""A server that refuses a key sent twice, and one that answers 200 on a route it lacks.

cd services && python3 -m unittest credentials_core.tests.test_serverprobe_one_key_header -v
"""

import json
import time
import unittest
from unittest import mock

import httpx

from credentials_core import serverprobe

BASE = 'https://gw.example'
KEY = 'k-123'
MESSAGE = {'content': [{'type': 'text', 'text': 'h'}], 'stop_reason': 'max_tokens'}
CHAT = {'choices': [{'message': {'content': 'h'}, 'finish_reason': 'length'}]}
NO_SUCH_OPERATION = {'Output': {'__type': 'UnknownOperationException'}, 'Version': '1.0'}


def _answer(answers, sent, *, strict=True):
    """`(status, body)` per path; a strict server 401s a request with both key headers."""

    def handler(request):
        both = 'authorization' in request.headers and 'x-api-key' in request.headers
        sent.append((request.url.path, both))
        if strict and both:
            return httpx.Response(401, json={'error': {'message': 'not both'}})
        status, body = answers.get(request.url.path, (404, {}))
        return httpx.Response(status, content=json.dumps(body))

    return handler


class _Probe(unittest.TestCase):
    def ask(self, answers, *, strict=True, listed=True):
        self.sent = []
        transport = httpx.MockTransport(_answer(answers, self.sent, strict=strict))
        real = httpx.Client

        def client(*a, **kw):
            kw.pop('transport', None)
            return real(*a, transport=transport, **kw)

        until = time.monotonic() + 30
        headers = serverprobe._headers(KEY)
        self.seen = {}
        with mock.patch.object(httpx, 'Client', client):
            found = serverprobe.connect(KEY, BASE, headers, until, model='m')
            served = serverprobe._serves(
                BASE, headers, 'm', KEY, until, listed=listed, seen=self.seen
            )
        return found, served


class AServerThatRefusesTheKeyTwice(_Probe):
    def test_a_chat_server_connects_and_lists(self):
        found, served = self.ask(
            {'/v1/models': (200, {'data': [{'id': 'm'}]}), '/v1/chat/completions': (200, CHAT)}
        )
        self.assertEqual((found.error, found.models), ('', ('m',)))
        self.assertEqual(served, (None, serverprobe.WIRE_CHAT))

    def test_a_messages_server_connects(self):
        _, served = self.ask({'/v1/messages': (200, MESSAGE)})
        self.assertEqual(served, (None, serverprobe.WIRE_MESSAGES))

    def test_a_key_refused_alone_too_is_still_a_bad_key(self):
        found, (sentence, _) = self.ask(
            {'/v1/models': (401, {}), '/v1/messages': (401, {}), '/v1/chat/completions': (401, {})}
        )
        self.assertIn('rejected that key', found.error)
        self.assertIn('rejected that key', sentence)

    def test_a_server_that_takes_both_is_asked_once(self):
        self.ask({'/v1/models': (200, {'data': [{'id': 'm'}]}), '/v1/messages': (200, MESSAGE)},
                 strict=False)  # fmt: skip
        self.assertEqual(self.sent, [('/v1/models', True), ('/v1/messages', True)])


class A200ThatIsNotAMessage(_Probe):
    def test_the_chat_route_is_asked_and_wins(self):
        _, served = self.ask(
            {'/v1/messages': (200, NO_SUCH_OPERATION), '/v1/chat/completions': (200, CHAT)},
            strict=False, listed=False,
        )  # fmt: skip
        self.assertEqual(served, (None, serverprobe.WIRE_CHAT))

    def test_with_no_chat_route_the_messages_answer_stands(self):
        _, served = self.ask({'/v1/messages': (200, NO_SUCH_OPERATION)}, strict=False)
        self.assertEqual(served, (None, serverprobe.WIRE_MESSAGES))
        self.assertEqual(self.seen, {'status': 200, 'json': True})

    def test_a_wrong_model_on_the_chat_route_is_named(self):
        _, (sentence, _) = self.ask(
            {'/v1/messages': (200, NO_SUCH_OPERATION), '/v1/chat/completions': (400, {})},
            strict=False, listed=False,
        )  # fmt: skip
        self.assertIn('for that model', sentence)


class OneHeaderPerWire(unittest.TestCase):
    def test_each_wire_names_the_key_once(self):
        chat = serverprobe.key_headers(KEY, serverprobe.WIRE_CHAT)
        messages = serverprobe.key_headers(KEY, serverprobe.WIRE_MESSAGES)
        self.assertEqual(chat, {'Authorization': f'Bearer {KEY}'})
        self.assertEqual(messages, {**serverprobe.MESSAGES_VERSION, 'x-api-key': KEY})


if __name__ == '__main__':
    unittest.main()
