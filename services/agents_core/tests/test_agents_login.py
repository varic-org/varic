"""Pi on an OpenAI-compatible server dials `/v1/chat/completions`, whichever spelling was saved.

Run from services/:
    python -m unittest agents_core.tests.test_agents_login -v

The stored base has its `/v1` absorbed (`urlguard.canonical`), and pi hands its `baseUrl` to the
openai SDK, which appends only `/chat/completions`. Proved live against pi 1.0.2 and a recording
stub on 2026-10-18: before this, pi dialled `host/chat/completions` and the listing
`host/models`, both 404 on Ollama, vLLM and LM Studio.

A login can also be pointed at another address than its vendor's (`FromKey`): a team pass is
spent at Varic's model proxy, never at the vendor, sandboxed or not.
"""

import json
import tempfile
import unittest
from unittest import mock

from agents_core import login, models, proxy, sandbox
from agents_core.harnesses import Codex
from agents_core.login import endpoint
from credentials_core import urlguard

STORED = urlguard.canonical('http://box:11434/v1')


def _base(login):
    return json.loads(login.files['models.json'])['providers']['endpoint']['baseUrl']


class AnAgentOnAnOllamaStyleServer(unittest.TestCase):
    def test_pi_dials_v1_chat_completions(self):
        # The openai SDK's join: `${baseURL}/chat/completions`.
        self.assertEqual(STORED, 'http://box:11434')
        self.assertEqual(
            _base(endpoint(STORED, 'k', 'm')) + '/chat/completions',
            'http://box:11434/v1/chat/completions',
        )

    def test_a_base_saved_before_the_v1_was_absorbed_is_not_doubled(self):
        self.assertEqual(_base(endpoint('http://box:11434/v1', 'k', 'm')), 'http://box:11434/v1')

    def test_its_models_are_listed_from_v1_models(self):
        with mock.patch.object(models, '_get', return_value={'data': [{'id': 'qwen'}]}) as get:
            found = models.fetch(endpoint(STORED, 'k', ''))
        self.assertEqual(found, [{'id': 'qwen', 'name': 'qwen'}])
        self.assertEqual(get.call_args.args[0], 'http://box:11434/v1/models')

    def test_the_sandbox_proxy_forwards_to_v1_chat_completions(self):
        upstream = sandbox._plan(endpoint(STORED, 'k', 'm'))[0]
        self.assertEqual(
            proxy._join(upstream, 'chat/completions'), 'http://box:11434/v1/chat/completions'
        )


class AnAgentOnAMessagesOnlyServer(unittest.TestCase):
    """H1: pi follows the connection's detected wire. Proved live against pi 1.0.2 and a
    Messages-only stub on 2026-10-18: before, pi dialled /v1/chat/completions and got 404;
    after, it posted /v1/messages with x-api-key and read the file."""

    def _login(self, typed='http://box:11434/v1'):
        return endpoint(urlguard.canonical(typed), 'k', 'm', 'messages')

    def test_pi_is_on_anthropic_messages_with_a_version_less_base(self):
        entry = json.loads(self._login().files['models.json'])['providers']['endpoint']
        self.assertEqual(entry['api'], 'anthropic-messages')
        # The Anthropic SDK appends `/v1/messages` itself: one version, never two.
        self.assertEqual(entry['baseUrl'] + '/v1/messages', 'http://box:11434/v1/messages')
        self.assertEqual(
            entry['baseUrl'] + '/v1/messages',
            urlguard.probe_url('http://box:11434/v1', '/v1/messages'),
        )

    def test_the_sandbox_proxy_sends_x_api_key_and_forwards_v1_messages(self):
        upstream, auth, _ = sandbox._plan(self._login())
        self.assertEqual(auth, {'x-api-key': 'k'})
        self.assertEqual(proxy._join(upstream, 'v1/messages'), 'http://box:11434/v1/messages')

    def test_its_models_are_listed_from_v1_models(self):
        with mock.patch.object(models, '_get', return_value={'data': [{'id': 'm'}]}) as get:
            models.fetch(self._login())
        self.assertEqual(get.call_args.args[0], 'http://box:11434/v1/models')
        self.assertEqual(get.call_args.kwargs['headers']['x-api-key'], 'k')

    def test_no_wire_said_keeps_chat_completions(self):
        entry = json.loads(endpoint(STORED, 'k', 'm').files['models.json'])['providers']['endpoint']
        self.assertEqual(entry['api'], 'openai-completions')


PROXY = 'https://varic.example/llm'


class FromKey(unittest.TestCase):
    def test_a_plain_key_goes_to_its_vendor(self):
        got = login.from_key('anthropic', 'sk-ant')
        self.assertEqual(
            (got.env, got.files, got.base_url), ({'ANTHROPIC_API_KEY': 'sk-ant'}, {}, '')
        )

    def test_claude_is_pointed_at_the_proxy(self):
        got = login.from_key('anthropic', 'vmp_x', f'{PROXY}/anthropic')
        self.assertEqual(got.env['ANTHROPIC_BASE_URL'], f'{PROXY}/anthropic')
        self.assertEqual(got.base_url, f'{PROXY}/anthropic')

    def test_pi_vendors_are_pointed_at_the_proxy_through_models_json(self):
        for provider in ('google', 'openrouter'):
            with self.subTest(provider=provider):
                got = login.from_key(provider, 'vmp_x', f'{PROXY}/{provider}')
                entry = json.loads(got.files['models.json'])['providers'][provider]
                self.assertEqual(entry, {'baseUrl': f'{PROXY}/{provider}'})

    def test_the_sandbox_relay_forwards_to_the_proxy(self):
        for provider in ('anthropic', 'openai', 'google', 'openrouter'):
            with self.subTest(provider=provider):
                upstream, _, _ = sandbox._plan(
                    login.from_key(provider, 'vmp_x', f'{PROXY}/{provider}')
                )
                self.assertEqual(upstream, f'{PROXY}/{provider}')
        upstream, _, _ = sandbox._plan(login.from_key('anthropic', 'sk-ant'))
        self.assertEqual(upstream, 'https://api.anthropic.com')

    def test_codex_on_the_host_is_pointed_at_the_proxy_by_config(self):
        agent = {'model': '', 'instructions': '', 'tools': ['read']}
        with tempfile.TemporaryDirectory() as home:
            args, env = Codex(['codex']).spawn_args(
                agent, login.from_key('openai', 'vmp_x', f'{PROXY}/openai/v1'), home
            )
            plain, _ = Codex(['codex']).spawn_args(agent, login.from_key('openai', 'sk-oai'), home)
        self.assertIn(f'model_providers.varic.base_url="{PROXY}/openai/v1"', args)
        self.assertEqual(env['VARIC_TURN_TOKEN'], 'vmp_x')
        self.assertFalse(any('model_providers.varic' in a for a in plain))


if __name__ == '__main__':
    unittest.main()
