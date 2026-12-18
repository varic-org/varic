"""Prompt-cache breakpoints on the chat-completions wire: sent ONLY where the OpenRouter gateway
documents them (Claude and Gemini ids), never to any other model or server — and the cache
counts the wire reports carried disjoint from the uncached input.

Hermetic: no key, no network.

Run: cd services && python3 -m pytest llm_core/providers/tests/test_gateway_prompt_cache.py -q
"""

import json
import unittest
from unittest import mock

import httpx

from llm_core import vendor_complete as vc
from llm_core import vendor_tools as vt
from llm_core.providers import base, endpoint
from llm_core.providers.openrouter import cache_breakpoints

_MARK = {'type': 'ephemeral'}
_TOOLS = [{'name': 'ping', 'description': 'p', 'input_schema': {'type': 'object'}}]
_ASK = [{'role': 'user', 'content': 'hi'}]
_CHAT = {
    'choices': [{'message': {'role': 'assistant', 'content': 'a'}, 'finish_reason': 'stop'}],
    'usage': {'prompt_tokens': 11, 'completion_tokens': 7},
}
_MESSAGES = {'content': [{'type': 'text', 'text': 'ok'}], 'stop_reason': 'end_turn'}


def _transport(reply, seen):
    def handler(request):
        seen.append(request)
        return httpx.Response(
            200, content=json.dumps(reply), headers={'content-type': 'application/json'}
        )

    return httpx.MockTransport(handler)


def _both(provider, model, reply=_CHAT, **kw):
    """The completion and the tool round's request bodies."""
    seen = []
    vc.complete(provider, model, 'k', 'hi', system='sys', transport=_transport(reply, seen), **kw)
    vt.tool_round(provider, model, 'k', list(_ASK), _TOOLS, system='sys',
                  transport=_transport(reply, seen), **kw)  # fmt: skip
    return [json.loads(r.content) for r in seen]


def _markers(body):
    return json.dumps(body).count('"cache_control"')


class TheDecision(unittest.TestCase):
    def test_only_claude_and_gemini_behind_openrouter_take_markers(self):
        for args, want in (
            (('openrouter', None, 'anthropic/claude-sonnet-5.5'), ('system', 'auto')),
            (('openrouter', None, 'google/gemini-3-pro'), ('system',)),
            (('openrouter', None, 'deepseek/deepseek-v4'), ()),
            (('openrouter', None, 'moonshotai/kimi-k3'), ()),
            (('openrouter', None, 'z-ai/glm-5'), ()),
            (('openrouter', None, 'openai/gpt-5.5'), ()),
            (('openai', None, 'anthropic/claude-x'), ()),
            (('endpoint', 'https://api.groq.com/openai', 'anthropic/claude-x'), ()),
            (('endpoint', 'http://localhost:11434', 'anthropic/claude-x'), ()),
            (('endpoint', 'https://openrouter.ai/api', 'anthropic/claude-x'), ('system', 'auto')),
            (('endpoint', 'https://openrouter.ai.evil.example', 'anthropic/claude-x'), ()),
            (('endpoint', 'https://openrouter.ai/api', 'qwen/qwen3'), ()),
        ):
            with self.subTest(args):
                self.assertEqual(cache_breakpoints(*args), want)


class OpenRouterOnTheWire(unittest.TestCase):
    def test_a_claude_id_carries_the_system_marker_and_the_automatic_one(self):
        for body in _both('openrouter', 'openrouter/anthropic/claude-x'):
            self.assertEqual(body['cache_control'], _MARK)
            self.assertEqual(
                body['messages'][0],
                {'role': 'system', 'content': [{'type': 'text', 'text': 'sys', 'cache_control': _MARK}]},
            )  # fmt: skip
            self.assertEqual(body['messages'][1:], _ASK)
            self.assertNotIn('cache_control', json.dumps(body.get('tools', [])))
            self.assertLessEqual(_markers(body), 4)

    def test_a_gemini_id_carries_the_system_marker_only(self):
        for body in _both('openrouter', 'openrouter/google/gemini-x'):
            self.assertNotIn('cache_control', body)
            self.assertEqual(body['messages'][0]['content'][0]['cache_control'], _MARK)
            self.assertEqual(_markers(body), 1)

    def test_no_system_means_no_system_marker(self):
        seen = []
        vt.tool_round('openrouter', 'openrouter/anthropic/claude-x', 'k', list(_ASK), _TOOLS,
                      transport=_transport(_CHAT, seen))  # fmt: skip
        body = json.loads(seen[0].content)
        self.assertEqual(body['messages'], _ASK)
        self.assertEqual(_markers(body), 1)

    def test_every_other_model_sends_none(self):
        for model in ('openrouter/deepseek/deepseek-x', 'openrouter/meta-llama/y:free'):
            with self.subTest(model):
                for body in _both('openrouter', model):
                    self.assertEqual(_markers(body), 0)
                    self.assertEqual(body['messages'][0], {'role': 'system', 'content': 'sys'})


class OtherDestinationsSendNone(unittest.TestCase):
    def test_openai_direct(self):
        for body in _both('openai', 'gpt-x'):
            self.assertEqual(_markers(body), 0)

    def test_a_users_server_even_serving_a_claude_named_model(self):
        for url in ('https://api.groq.com/openai', 'https://box.example'):
            with self.subTest(url):
                bodies = _both('endpoint', 'endpoint/anthropic/claude-x', _MESSAGES, base_url=url)
                for body in bodies:
                    self.assertEqual(_markers(body), 0)

    def test_the_chat_wire_on_a_users_server(self):
        url = 'https://chat-only.example'
        with mock.patch.dict(base._SERVER_FACTS, {url: {'wire': 'chat-completions'}}):
            for body in _both('endpoint', 'endpoint/anthropic/claude-x', base_url=url):
                self.assertEqual(_markers(body), 0)


class EndpointPointedAtTheGateway(unittest.TestCase):
    def test_the_messages_wire_takes_claudes_breakpoints(self):
        url = 'https://openrouter.ai/api'
        bodies = _both('endpoint', 'endpoint/anthropic/claude-x', _MESSAGES, base_url=url)
        round_ = bodies[1]
        self.assertEqual(round_['cache_control'], _MARK)
        self.assertEqual(round_['tools'][-1]['cache_control'], _MARK)
        self.assertEqual(round_['system'][-1]['cache_control'], _MARK)
        self.assertLessEqual(_markers(round_), 4)
        self.assertEqual(bodies[0]['system'][-1]['cache_control'], _MARK)

    def test_the_chat_wire_takes_them_too(self):
        url = 'https://openrouter.ai/api'
        with mock.patch.dict(base._SERVER_FACTS, {url: {'wire': 'chat-completions'}}):
            for body in _both('endpoint', 'endpoint/anthropic/claude-x', base_url=url):
                self.assertEqual(body['cache_control'], _MARK)
        self.assertEqual(endpoint._cache(url, 'endpoint/google/gemini-x'), ('system',))


class TheCacheCountsRideTheResult(unittest.TestCase):
    """This wire's `prompt_tokens` includes the cached part; the results keep the three disjoint,
    which `budget.reported` sums back to the whole prompt."""

    _CACHED = {
        **_CHAT,
        'usage': {
            'prompt_tokens': 10_339,
            'completion_tokens': 60,
            'prompt_tokens_details': {'cached_tokens': 10_000, 'cache_write_tokens': 300},
            'cost': 0.004,
        },
    }

    def test_read_and_write_come_out_of_the_prompt_count(self):
        seen = []
        got = vc.complete('openrouter', 'openrouter/anthropic/x', 'k', 'hi',
                          transport=_transport(self._CACHED, seen))  # fmt: skip
        self.assertEqual((got.input_tokens, got.cache_read, got.cache_write), (39, 10_000, 300))
        self.assertEqual(got.cost, 0.004)
        r = vt.tool_round('openrouter', 'openrouter/anthropic/x', 'k', list(_ASK), _TOOLS,
                          transport=_transport(self._CACHED, seen))  # fmt: skip
        self.assertEqual((r.input_tokens, r.cache_read, r.cache_write), (39, 10_000, 300))

    def test_a_read_alone_leaves_write_unreported(self):
        reply = {**_CHAT, 'usage': {'prompt_tokens': 50, 'completion_tokens': 1,
                                    'prompt_tokens_details': {'cached_tokens': 40}}}  # fmt: skip
        got = vc.complete('openai', 'gpt-x', 'k', 'hi', transport=_transport(reply, []))
        self.assertEqual((got.input_tokens, got.cache_read, got.cache_write), (10, 40, None))

    def test_no_details_is_no_count_never_a_zero(self):
        got = vc.complete('openrouter', 'openrouter/deepseek/x', 'k', 'hi',
                          transport=_transport(_CHAT, []))  # fmt: skip
        self.assertEqual((got.input_tokens, got.cache_read, got.cache_write), (11, None, None))

    def test_a_reported_count_is_logged(self):
        with self.assertLogs('llm_core.providers.vendor_http', 'INFO') as logs:
            vc.complete('openrouter', 'openrouter/anthropic/x', 'k', 'hi',
                        transport=_transport(self._CACHED, []))  # fmt: skip
        self.assertIn('read=10000 write=300 uncached=39', logs.output[0])


if __name__ == '__main__':
    unittest.main()
