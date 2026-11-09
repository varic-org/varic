"""Two wires, one connection (docs/private/ENDPOINT_PLAN.md §6, R369).

A user's server speaks the Messages API or the OpenAI-compatible chat-completions API. The
connect DETECTS which (`serverprobe._serves`, Messages first, the other only on 404/405) and
records it in the compat record; `target.resolve` remembers it per host; `endpoint.py`
dispatches on it, falls through on a missing route, and renders on the chat wire only the
thinking switch the connect found the server accepts.

Run: cd services && python3 -m unittest llm_core.providers.tests.test_second_wire -v
"""

import json
import os
import unittest
from unittest import mock

import httpx

from llm_core import vendor_complete as vc
from llm_core import vendor_tools as vt
from llm_core.providers import base, endpoint, target

HOST = 'http://127.0.0.1:8080'
TOOLS = [{'name': 'read_file', 'description': 'Read.', 'input_schema': {'type': 'object'}}]
_CHAT_REPLY = {
    'choices': [
        {
            'message': {
                'role': 'assistant',
                'content': None,
                'tool_calls': [
                    {
                        'id': 'call_1',
                        'type': 'function',
                        'function': {'name': 'read_file', 'arguments': '{"path": "a.py"}'},
                    }
                ],
            },
            'finish_reason': 'tool_calls',
        }
    ],
    'usage': {'prompt_tokens': 3, 'completion_tokens': 4},
}
_CHAT_TEXT = {
    'choices': [
        {'message': {'role': 'assistant', 'content': 'from the chat wire'}, 'finish_reason': 'stop'}
    ],
    'usage': {'prompt_tokens': 3, 'completion_tokens': 4},
}
_MSG_TEXT = {
    'content': [{'type': 'text', 'text': 'from the messages wire'}],
    'stop_reason': 'end_turn',
    'usage': {'input_tokens': 1, 'output_tokens': 1},
}


def _server(routes):
    """`routes`: path → (status, json). Anything else 404s. Records every request."""
    seen = []

    def handler(request):
        seen.append(request)
        status, body = routes.get(request.url.path, (404, {'error': 'no such route'}))
        return httpx.Response(status, json=body)

    return seen, httpx.MockTransport(handler)


class _Facts(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop('VARIC_ENDPOINT_BASE_URL', None)
        base._SERVER_FACTS.clear()
        self.addCleanup(base._SERVER_FACTS.clear)

    def remember(self, stored=HOST, **facts):
        target.resolve('endpoint', '', base_url=stored, token='k', execution_mode='local', **facts)


class TheWireIsRemembered(_Facts):
    def test_resolve_remembers_what_the_connect_found_against_the_host(self):
        self.remember(wire='chat-completions', accepts=['enable_thinking'])
        self.assertEqual(
            base.server_facts(HOST), {'wire': 'chat-completions', 'accepts': ('enable_thinking',)}
        )

    def test_the_spelling_matches_the_probes(self):
        from credentials_core import serverprobe

        self.assertEqual(endpoint._WIRE_CHAT, serverprobe.WIRE_CHAT)


class AStoredAddressThatAlreadyNamesV1(_Facts):
    """The connect's findings must be readable UNDER THE KEY THE CALL DIALS WITH.

    `https://host/v1` is the form every OpenAI-compatible client asks for, so it is what
    people paste and what gets stored. `urlguard.canonical` absorbs that trailing segment
    (every dialler appends its own), and `base._base_url` — which `endpoint._wire` resolves
    the host through — runs it. `target.endpoint_target` did NOT: it kept a private
    `.strip().rstrip("/")`, so `remember_server` filed the wire under `.../v1` and the wire
    module looked it up under `...`. The miss is silent and total — `facts['wire']` reads
    empty, an OpenAI-only server is dialled on the Messages wire, and its edge answers with
    an HTML page that chat's sanitizer then mutes into "your server refused this request".

    Observed end to end against a real MLX server, 2026-09-24. `target.py`'s own docstring
    already forbids the second rule; the `/v1` rule is what made the third one bite.
    """

    def test_the_wire_the_connect_found_survives_the_address_it_was_found_at(self):
        self.remember(HOST + '/v1', wire='chat-completions', accepts=['enable_thinking'])
        self.assertEqual(
            base.server_facts(base._base_url('endpoint', HOST + '/v1')).get('wire'),
            'chat-completions',
        )

    def test_a_turn_on_that_connection_is_dialled_on_the_wire_the_connect_found(self):
        self.remember(HOST + '/v1', wire='chat-completions')
        seen, transport = _server({'/v1/chat/completions': (200, _CHAT_TEXT)})
        r = vc.complete(
            'endpoint',
            'endpoint/m',
            'k',
            'hi',
            transport=transport,
            base_url=HOST + '/v1',
            max_tokens=99,
        )
        self.assertEqual([s.url.path for s in seen], ['/v1/chat/completions'])
        self.assertEqual(r.text, 'from the chat wire')


class DispatchOnTheWire(_Facts):
    def test_a_chat_wire_server_is_dialled_on_chat_completions_with_max_tokens(self):
        self.remember(wire='chat-completions')
        seen, transport = _server({'/v1/chat/completions': (200, _CHAT_REPLY)})
        r = vt.tool_round(
            'endpoint',
            'endpoint/m',
            'k',
            [{'role': 'user', 'content': 'hi'}],
            TOOLS,
            transport=transport,
            base_url=HOST,
            max_tokens=999,
        )
        self.assertEqual([s.url.path for s in seen], ['/v1/chat/completions'])
        body = json.loads(seen[0].content)
        self.assertEqual(body['max_tokens'], 999)
        self.assertNotIn(
            'max_completion_tokens', body
        )  # gpt-5's spelling; the servers take this one
        self.assertEqual(body['tools'][0]['function']['name'], 'read_file')
        self.assertEqual(r.tool_calls[0]['input'], {'path': 'a.py'})

    def test_a_messages_wire_server_is_unchanged(self):
        self.remember(wire='messages')
        seen, transport = _server({'/v1/messages': (200, _MSG_TEXT)})
        r = vc.complete('endpoint', 'endpoint/m', 'k', 'hi', transport=transport, base_url=HOST)
        self.assertEqual([s.url.path for s in seen], ['/v1/messages'])
        self.assertEqual(r.text, 'from the messages wire')

    def test_nothing_remembered_means_messages_first(self):
        seen, transport = _server({'/v1/messages': (200, _MSG_TEXT)})
        vc.complete('endpoint', 'endpoint/m', 'k', 'hi', transport=transport, base_url=HOST)
        self.assertEqual([s.url.path for s in seen], ['/v1/messages'])


class FallingThrough(_Facts):
    def test_a_missing_messages_route_falls_through_to_chat_and_is_remembered(self):
        """A server that changed under us: the connect said Messages, the route is gone."""
        self.remember(wire='messages')
        seen, transport = _server({'/v1/chat/completions': (200, _CHAT_TEXT)})
        r = vc.complete('endpoint', 'endpoint/m', 'k', 'hi', transport=transport, base_url=HOST)
        self.assertEqual([s.url.path for s in seen], ['/v1/messages', '/v1/chat/completions'])
        self.assertEqual(r.text, 'from the chat wire')
        self.assertEqual(base.server_facts(HOST)['wire'], 'chat-completions')
        # The next call goes straight to the wire that answered.
        seen2, transport2 = _server({'/v1/chat/completions': (200, _CHAT_TEXT)})
        vc.complete('endpoint', 'endpoint/m', 'k', 'hi', transport=transport2, base_url=HOST)
        self.assertEqual([s.url.path for s in seen2], ['/v1/chat/completions'])

    def test_a_400_does_not_fall_through(self):
        """The route exists and dislikes the payload — nothing about which wire it speaks."""
        seen, transport = _server({'/v1/messages': (400, {'error': 'bad'})})
        with self.assertRaises(base.VendorRefused) as caught:
            vc.complete('endpoint', 'endpoint/m', 'k', 'hi', transport=transport, base_url=HOST)
        self.assertEqual([s.url.path for s in seen], ['/v1/messages'])
        self.assertEqual(caught.exception.status, 400)

    def test_a_405_falls_through_like_a_404(self):
        seen, transport = _server(
            {'/v1/messages': (405, {}), '/v1/chat/completions': (200, _CHAT_TEXT)}
        )
        vc.complete('endpoint', 'endpoint/m', 'k', 'hi', transport=transport, base_url=HOST)
        self.assertEqual([s.url.path for s in seen], ['/v1/messages', '/v1/chat/completions'])

    def test_neither_route_is_the_second_refusal_not_a_third_try(self):
        seen, transport = _server({})
        with self.assertRaises(base.VendorRefused) as caught:
            vc.complete('endpoint', 'endpoint/m', 'k', 'hi', transport=transport, base_url=HOST)
        self.assertEqual([s.url.path for s in seen], ['/v1/messages', '/v1/chat/completions'])
        self.assertEqual(caught.exception.status, 404)
        self.assertIn('your server', str(caught.exception))


class ThinkingControlOnTheChatWire(_Facts):
    """The template's thinking switch, for a surface that asked for `low` only — a tool step has
    nothing to deliberate, and on a 4k box the thinking is the budget. Sent without a connect
    finding (a 200 there proves only that the field is not rejected); a 400 drops it, once."""

    def test_low_effort_switches_thinking_off_where_the_server_takes_the_switch(self):
        self.remember(wire='chat-completions', accepts=['enable_thinking'])
        seen, transport = _server({'/v1/chat/completions': (200, _CHAT_TEXT)})
        vc.complete(
            'endpoint', 'endpoint/m', 'k', 'hi', transport=transport, base_url=HOST, effort='low'
        )
        body = json.loads(seen[0].content)
        self.assertEqual(body['chat_template_kwargs'], {'enable_thinking': False})
        self.assertNotIn('reasoning_effort', body)

    def test_reasoning_effort_rides_where_props_said_so(self):
        self.remember(wire='chat-completions', accepts=['supports_reasoning_effort'])
        seen, transport = _server({'/v1/chat/completions': (200, _CHAT_TEXT)})
        vc.complete(
            'endpoint', 'endpoint/m', 'k', 'hi', transport=transport, base_url=HOST, effort='low'
        )
        self.assertEqual(json.loads(seen[0].content)['reasoning_effort'], 'low')

    def test_nothing_accepted_still_switches_thinking_off_but_sends_no_effort(self):
        self.remember(wire='chat-completions', accepts=[])
        seen, transport = _server({'/v1/chat/completions': (200, _CHAT_TEXT)})
        vc.complete(
            'endpoint', 'endpoint/m', 'k', 'hi', transport=transport, base_url=HOST, effort='low'
        )
        body = json.loads(seen[0].content)
        self.assertEqual(body['chat_template_kwargs'], {'enable_thinking': False})
        self.assertNotIn('reasoning_effort', body)

    def test_a_server_that_400s_the_switch_is_asked_without_it_and_not_asked_again(self):
        self.remember(wire='chat-completions')
        seen = []

        def handler(request):
            body = json.loads(request.content)
            seen.append(body)
            if 'chat_template_kwargs' in body:
                return httpx.Response(400, json={'error': {'message': 'unknown field'}})
            return httpx.Response(200, json=_CHAT_TEXT)

        transport = httpx.MockTransport(handler)
        for _ in range(2):
            vc.complete(
                'endpoint', 'endpoint/m', 'k', 'hi', transport=transport, base_url=HOST,
                effort='low',
            )  # fmt: skip
        self.assertEqual(['chat_template_kwargs' in b for b in seen], [True, False, False])

    def test_a_400_that_is_not_the_switch_is_still_the_refusal(self):
        self.remember(wire='chat-completions')
        seen, transport = _server({'/v1/chat/completions': (400, {'error': 'too long'})})
        with self.assertRaises(base.VendorRefused):
            vc.complete(
                'endpoint', 'endpoint/m', 'k', 'hi', transport=transport, base_url=HOST,
                effort='low',
            )  # fmt: skip
        self.assertEqual(len(seen), 2)
        self.assertNotIn('refuses', base.server_facts(HOST))

    def test_high_effort_never_switches_thinking_off(self):
        self.remember(wire='chat-completions', accepts=['enable_thinking'])
        seen, transport = _server({'/v1/chat/completions': (200, _CHAT_TEXT)})
        vc.complete(
            'endpoint', 'endpoint/m', 'k', 'hi', transport=transport, base_url=HOST, effort='high'
        )
        self.assertNotIn('chat_template_kwargs', json.loads(seen[0].content))


if __name__ == '__main__':
    unittest.main()
