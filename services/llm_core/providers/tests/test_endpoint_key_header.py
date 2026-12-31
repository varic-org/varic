"""A turn on the user's server names the key once, in the header its wire uses.

cd services && python3 -m unittest llm_core.providers.tests.test_endpoint_key_header -v
"""

import unittest

import httpx

from llm_core import vendor_complete as vc
from llm_core.providers import base

HOST = 'https://gw.example'
MESSAGE = {'content': [{'type': 'text', 'text': 'hi'}], 'stop_reason': 'end_turn', 'usage': {}}
CHAT = {'choices': [{'message': {'content': 'hi'}, 'finish_reason': 'stop'}], 'usage': {}}


class TheKeyIsSentOnce(unittest.TestCase):
    def setUp(self):
        self.addCleanup(base._SERVER_FACTS.pop, HOST, None)
        base._SERVER_FACTS.pop(HOST, None)
        self.sent = []

    def turn(self, routes):
        def handler(request):
            names = {'authorization', 'x-api-key'} & set(request.headers)
            self.sent.append((request.url.path, names))
            status, body = routes.get(request.url.path, (404, {}))
            return httpx.Response(status, json=body)

        return vc.complete(
            'endpoint', 'endpoint/m', 'k', 'p', base_url=HOST,
            transport=httpx.MockTransport(handler),
        )  # fmt: skip

    def test_on_chat_it_is_authorization(self):
        base.remember_server(HOST, wire='chat-completions')
        self.assertEqual(self.turn({'/v1/chat/completions': (200, CHAT)}).text, 'hi')
        self.assertEqual({n for _, names in self.sent for n in names}, {'authorization'})

    def test_on_messages_it_is_x_api_key(self):
        base.remember_server(HOST, wire='messages')
        self.assertEqual(self.turn({'/v1/messages': (200, MESSAGE)}).text, 'hi')
        self.assertEqual({n for _, names in self.sent for n in names}, {'x-api-key'})

    def test_falling_through_to_chat_drops_the_second_header(self):
        self.assertEqual(self.turn({'/v1/chat/completions': (200, CHAT)}).text, 'hi')
        self.assertEqual(self.sent[-1], ('/v1/chat/completions', {'authorization'}))


if __name__ == '__main__':
    unittest.main()
