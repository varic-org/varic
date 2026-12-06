"""OpenRouter on the chat-completions wire: the id it is sent, the address, the key, and
nothing about reasoning. No network.

Run: cd services && python3 -m pytest llm_core/providers/tests/test_openrouter.py -q
"""

import json
import os
import unittest
from unittest.mock import patch

import httpx

from llm_core import vendor_complete as vc
from llm_core import vendor_tools as vt
from llm_core.catalog import pricing

_TEXT = {
    'model': 'anthropic/x',
    'choices': [{'message': {'role': 'assistant', 'content': 'a'}, 'finish_reason': 'stop'}],
    'usage': {'prompt_tokens': 11, 'completion_tokens': 7, 'cost': 0.0001},
}
_CALL = {
    'choices': [
        {
            'message': {
                'role': 'assistant',
                'content': None,
                'tool_calls': [
                    {
                        'id': 'call_1',
                        'type': 'function',
                        'function': {'name': 'read_file', 'arguments': '{"path": "README.md"}'},
                    }
                ],
            },
            'finish_reason': 'tool_calls',
        }
    ],
    'usage': {'prompt_tokens': 20, 'completion_tokens': 9},
}
_TOOLS = [
    {
        'name': 'read_file',
        'description': 'Read a file',
        'input_schema': {'type': 'object', 'properties': {'path': {'type': 'string'}}},
    }
]
_ASK = [{'role': 'user', 'content': 'what is in the README?'}]
#: Stored id -> the id OpenRouter is sent: exactly one `openrouter/` taken off.
_ON_THE_WIRE = {
    'openrouter/anthropic/x': 'anthropic/x',
    'openrouter/meta-llama/y:free': 'meta-llama/y:free',
    'openrouter/openrouter/auto': 'openrouter/auto',
    # OpenRouter's own id, as an agent holds it: another vendor's name leads it and stays.
    'anthropic/x': 'anthropic/x',
    'meta-llama/y:free': 'meta-llama/y:free',
}


def _transport(reply, seen):
    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=reply)

    return httpx.MockTransport(handler)


def _sent(request):
    return json.loads(request.content)


class OpenRouterOnTheWire(unittest.TestCase):
    def test_a_completion_sends_the_gateways_own_id_to_its_address_on_the_key(self):
        for stored, wire in _ON_THE_WIRE.items():
            with self.subTest(stored):
                seen = []
                got = vc.complete(
                    'openrouter', stored, 'sk-or-1', 'hi', transport=_transport(_TEXT, seen)
                )
                self.assertEqual(_sent(seen[0])['model'], wire)
                self.assertEqual(str(seen[0].url), 'https://openrouter.ai/api/v1/chat/completions')
                self.assertEqual(seen[0].headers['authorization'], 'Bearer sk-or-1')
                self.assertEqual((got.text, got.input_tokens, got.output_tokens), ('a', 11, 7))

    def test_a_tool_round_sends_the_gateways_own_id_and_reads_the_call(self):
        for stored, wire in _ON_THE_WIRE.items():
            with self.subTest(stored):
                seen = []
                got = vt.tool_round(
                    'openrouter', stored, 'sk-or-1', list(_ASK), _TOOLS,
                    transport=_transport(_CALL, seen),
                )  # fmt: skip
                body = _sent(seen[0])
                self.assertEqual(body['model'], wire)
                self.assertEqual(body['tools'][0]['function']['name'], 'read_file')
                self.assertEqual(got.stop_reason, 'tool_use')
                self.assertEqual(
                    got.tool_calls,
                    [{'id': 'call_1', 'name': 'read_file', 'input': {'path': 'README.md'}}],
                )
                self.assertEqual((got.input_tokens, got.output_tokens), (20, 9))

    def test_the_tool_result_goes_back_and_the_answer_is_read(self):
        first = vt.tool_round(
            'openrouter', 'openrouter/anthropic/x', 'k', list(_ASK), _TOOLS,
            transport=_transport(_CALL, []),
        )  # fmt: skip
        messages = [
            *_ASK,
            vt.assistant_blocks(first),
            vt.tool_results_message([('call_1', 'hello from the folder')]),
        ]
        seen = []
        got = vt.tool_round(
            'openrouter', 'openrouter/anthropic/x', 'k', messages, _TOOLS,
            transport=_transport(_TEXT, seen),
        )  # fmt: skip
        sent = _sent(seen[0])['messages']
        self.assertEqual(sent[1]['tool_calls'][0]['id'], 'call_1')
        self.assertEqual(
            sent[2], {'role': 'tool', 'tool_call_id': 'call_1', 'content': 'hello from the folder'}
        )
        self.assertEqual((got.text, got.tool_calls), ('a', []))

    def test_no_reasoning_level_is_sent_whatever_the_surface_asks(self):
        for effort in ('', 'none', 'low', 'high'):
            seen = []
            vc.complete('openrouter', 'openrouter/anthropic/x', 'k', 'hi', effort=effort,
                        transport=_transport(_TEXT, seen))  # fmt: skip
            vt.tool_round('openrouter', 'openrouter/anthropic/x', 'k', list(_ASK), _TOOLS,
                          effort=effort, transport=_transport(_CALL, seen))  # fmt: skip
            for request in seen:
                self.assertEqual(
                    sorted(_sent(request)) if 'tools' not in _sent(request) else
                    sorted(k for k in _sent(request) if k != 'tools'),
                    ['max_tokens', 'messages', 'model'],
                )  # fmt: skip

    def test_an_address_that_names_the_api_version_is_not_given_it_twice(self):
        seen = []
        with patch.dict(os.environ, {'VARIC_OPENROUTER_BASE_URL': 'http://127.0.0.1:9/api/v1/'}):
            vc.complete(
                'openrouter', 'openrouter/a/b', 'k', 'hi', transport=_transport(_TEXT, seen)
            )
        self.assertEqual(str(seen[0].url), 'http://127.0.0.1:9/api/v1/chat/completions')


class OpenRouterRefusals(unittest.TestCase):
    def test_no_key_is_refused_by_name_and_nothing_is_sent(self):
        seen = []
        for call in (
            lambda: vc.complete('openrouter', 'openrouter/a/b', '', 'hi',
                                transport=_transport(_TEXT, seen)),
            lambda: vt.tool_round('openrouter', 'openrouter/a/b', '', list(_ASK), _TOOLS,
                                  transport=_transport(_CALL, seen)),
        ):  # fmt: skip
            with self.assertRaises(vc.VendorRefused) as refused:
                call()
            self.assertEqual(refused.exception.provider, 'openrouter')
            self.assertIn('no OpenRouter credential connected', str(refused.exception))
        self.assertEqual(seen, [])

    def test_it_cannot_be_pointed_somewhere_else_per_call(self):
        seen = []
        with self.assertRaises(vc.VendorRefused) as refused:
            vc.complete('openrouter', 'openrouter/a/b', 'k', 'hi', base_url='https://evil.test',
                        transport=_transport(_TEXT, seen))  # fmt: skip
        self.assertIn('OpenRouter runs at a fixed address', str(refused.exception))
        self.assertEqual(seen, [])

    def test_a_rejected_key_names_openrouter(self):
        def handler(_request):
            return httpx.Response(401, json={'error': {'message': 'No auth', 'code': 401}})

        with self.assertRaises(vc.VendorRefused) as refused:
            vc.complete('openrouter', 'openrouter/a/b', 'k', 'hi',
                        transport=httpx.MockTransport(handler))  # fmt: skip
        self.assertEqual(refused.exception.status, 401)
        self.assertIn('OpenRouter', str(refused.exception))


class AnErrorInsideA200IsARefusal(unittest.TestCase):
    """OpenRouter answers 200 and puts an upstream provider's failure in the body."""

    def _both(self, reply):
        for ask in (
            lambda t: vc.complete('openrouter', 'openrouter/a/b', 'k', 'hi', transport=t),
            lambda t: vt.tool_round('openrouter', 'openrouter/a/b', 'k', _ASK, _TOOLS, transport=t),
        ):
            with self.assertRaises(vc.VendorRefused) as refused:
                ask(_transport(reply, []))
            yield refused.exception

    def test_a_choice_that_ended_in_an_error_is_not_an_empty_answer(self):
        reply = {
            'choices': [
                {
                    'finish_reason': 'error',
                    'error': {'code': 429, 'message': 'upstream rate limited'},
                    'message': {'role': 'assistant', 'content': ''},
                }
            ]
        }
        for refused in self._both(reply):
            self.assertEqual(refused.status, 429)
            self.assertIn('upstream rate limited', str(refused))
            self.assertIn('OpenRouter', str(refused))

    def test_an_error_body_keeps_the_gateways_words_and_its_class(self):
        reply = {'error': {'code': 402, 'message': 'This request requires more credits'}}
        for refused in self._both(reply):
            self.assertEqual(refused.status, 402)
            self.assertIn('This request requires more credits', str(refused))
            self.assertNotIn('no choices', str(refused))

    def test_an_error_with_no_words_is_still_refused(self):
        for refused in self._both({'choices': [{'finish_reason': 'error', 'message': {}}]}):
            self.assertIn('OpenRouter', str(refused))


class OpenRouterIsDarkUntilLit(unittest.TestCase):
    def test_it_is_a_provider_only_the_environment_lights(self):
        self.assertIn('openrouter', vc.PROVIDERS)
        with patch.dict(os.environ, {'VARIC_HTTP_PROVIDERS': 'openai,google,endpoint'}):
            self.assertNotIn('openrouter', vc.enabled_providers())
        with patch.dict(os.environ, {'VARIC_HTTP_PROVIDERS': 'openrouter'}):
            self.assertIn('openrouter', vc.enabled_providers())

    def test_it_declares_tools_and_no_reasoning_control(self):
        row = vc.REGISTRY['openrouter']
        self.assertTrue(row.can('tools'))
        for absent in ('tool-effort', 'reasoning-effort', 'keyless', 'endpoint-target'):
            self.assertFalse(row.can(absent), absent)


class AnOpenRouterTurnIsUnpriced(unittest.TestCase):
    def test_its_cost_is_unknown_not_a_crash_and_not_a_log_line_per_turn(self):
        with self.assertNoLogs(pricing.logger, level='WARNING'):
            for model in ('openrouter/anthropic/x', 'openrouter/meta-llama/y:free'):
                self.assertIsNone(pricing.compute_cost_usd(model, 1200, 300))
                self.assertIsNone(pricing.compute_cost_usd(model, 1200, 300, 100, 50))

    def test_an_id_nobody_knows_still_says_so(self):
        with self.assertLogs(pricing.logger, level='WARNING'):
            self.assertIsNone(pricing.compute_cost_usd('nobody-knows-this', 1, 1))


if __name__ == '__main__':
    unittest.main()
