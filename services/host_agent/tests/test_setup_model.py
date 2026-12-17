"""Run: PYTHONPATH=services python -m unittest host_agent.tests.test_setup_model -v"""

from __future__ import annotations

import unittest
from unittest import mock

from host_agent import setup_model
from host_agent.setup_model import NotReady, conversation_kwargs

PROXY = {
    'anthropic': 'https://zz.example/llm/anthropic',
    'openai': 'https://zz.example/llm/openai/v1',
}


def _found(*names):
    return mock.patch.object(
        setup_model, '_cli', side_effect=lambda n: f'/pinned/{n}' if n in names else None
    )


class OnThisComputerTest(unittest.TestCase):
    def test_a_claude_project_spends_its_own_token_or_key(self):
        with _found('claude'):
            token = conversation_kwargs(
                {
                    'setup_model': 'claude-sonnet-5-5',
                    'auth_mode': 'subscription',
                    'oauth_token': 'zz-tok',
                },
                '/zz/home',
            )['oauth_token']
            key = conversation_kwargs(
                {
                    'setup_model': 'claude-sonnet-5-5',
                    'auth_mode': 'api_key',
                    'anthropic_key': 'zz-key',
                },
                '/zz/home',
            )
        self.assertEqual(token.cli_path, '/pinned/claude')
        self.assertEqual(type(token).__name__, 'SubscriptionToken')
        self.assertEqual(type(key['oauth_token']).__name__, 'ApiKey')
        self.assertEqual(key['model'], 'claude-sonnet-5-5')

    def test_a_chatgpt_project_spends_its_openai_key_and_no_claude_credential(self):
        cred = {
            'setup_model': 'gpt-6.1-terra',
            'provider_keys': {'openai': 'zz-openai'},
            'oauth_token': 'zz-claude-canary',
        }
        with _found('codex'):
            spends = conversation_kwargs(cred, '/zz/home')
        self.assertEqual(spends['provider_keys'], {'openai': 'zz-openai'})
        self.assertEqual(spends['base_urls'], {})
        self.assertEqual(spends['model'], 'gpt-6.1-terra')
        self.assertNotIn('stronger', spends, 'setup runs exactly the model it was handed')
        self.assertNotIn('oauth_token', spends)

    def test_a_chatgpt_sign_in_is_spent_with_no_key_beside_it(self):
        cred = {'setup_model': 'gpt-6.1-terra', 'codex_auth': '{"tokens": {}}', 'oauth_token': 'zz'}
        with _found('codex'):
            spends = conversation_kwargs(cred, '/zz/home')
        self.assertEqual(spends['codex_auth'], '{"tokens": {}}')
        self.assertNotIn('provider_keys', spends)
        self.assertNotIn('oauth_token', spends)

    def test_a_gemini_project_spends_its_google_key(self):
        cred = {'setup_model': 'gemini-4-hydrogen', 'provider_keys': {'google': 'zz-google'}}
        with _found():
            self.assertEqual(
                conversation_kwargs(cred, '/zz')['provider_keys'], {'google': 'zz-google'}
            )

    def test_a_project_on_openrouter_spends_its_openrouter_key_on_the_model_it_named(self):
        model = 'openrouter/anthropic/claude-sonnet-4.5'
        cred = {'setup_model': model, 'provider_keys': {'openrouter': 'zz-or'}, 'oauth_token': 'zz'}
        with _found():
            spends = conversation_kwargs(cred, '/zz')
        self.assertEqual(spends['model'], model)
        self.assertNotIn('stronger', spends)
        self.assertEqual(spends['provider_keys'], {'openrouter': 'zz-or'})
        self.assertEqual(spends['base_urls'], {})
        self.assertNotIn('oauth_token', spends)
        with _found(), self.assertRaises(NotReady) as caught:
            conversation_kwargs({'setup_model': model}, '/zz')
        self.assertIn('builds with OpenRouter and has no key saved', str(caught.exception))

    def test_on_a_box_it_spends_the_job_token_at_varics_relay(self):
        relay = 'https://zz.example/llm/openrouter/v1'
        cred = {
            'setup_model': 'openrouter/meta-llama/llama-3.3-70b-instruct:free',
            'llm_token': 'vjt_zz',
            'llm_base_urls': {**PROXY, 'openrouter': relay},
        }
        with _found():
            spends = conversation_kwargs(cred, '/zz', where='the worker')
        self.assertEqual(spends['provider_keys'], {'openrouter': 'vjt_zz'})
        self.assertEqual(spends['base_urls'], {'openrouter': relay})
        self.assertNotIn('window', spends)

    def test_a_gateway_models_listed_window_reaches_the_conversation(self):
        cred = {
            'setup_model': 'openrouter/zz-vendor/zz-model',
            'provider_keys': {'openrouter': 'zz-or'},
            'setup_window': 1048576,
        }
        with _found():
            self.assertEqual(conversation_kwargs(cred, '/zz')['window'], 1048576)
            cred['setup_window'] = None
            self.assertNotIn('window', conversation_kwargs(cred, '/zz'))

    def test_a_credential_naming_no_model_is_refused_never_claude(self):
        with _found('claude'), self.assertRaises(NotReady) as caught:
            conversation_kwargs({'auth_mode': 'api_key', 'anthropic_key': 'zz-key'}, '/zz')
        self.assertIn('No AI chosen for this project', str(caught.exception))


class OwnServerTest(unittest.TestCase):
    SERVER = {'base_url': 'http://127.0.0.1:11434', 'token': 'zz-own', 'wire': 'chat-completions'}

    def test_this_computer_dials_the_server_itself_with_no_cli(self):
        cred = {'setup_model': 'endpoint/zz-qwen', 'endpoint': self.SERVER}
        with _found():
            spends = conversation_kwargs(cred, '/zz')
        self.assertEqual(spends['model'], 'endpoint/zz-qwen')
        self.assertEqual(spends['endpoint'], self.SERVER)

    def test_a_box_dials_the_relay_on_its_job_token_never_the_servers_key(self):
        cred = {
            'setup_model': 'endpoint/zz-qwen',
            'llm_token': 'vjt_zz',
            'llm_base_urls': {'endpoint': 'https://varic.example/llm/endpoint'},
            'endpoint': {'wire': 'messages'},
        }
        with _found():
            spends = conversation_kwargs(cred, '/zz', where='this worker')
        self.assertEqual(
            spends['endpoint'],
            {
                'base_url': 'https://varic.example/llm/endpoint',
                'token': 'vjt_zz',
                'wire': 'messages',
            },
        )

    def test_no_address_handed_over_is_a_sentence(self):
        with _found(), self.assertRaises(NotReady) as caught:
            conversation_kwargs({'setup_model': 'endpoint/zz-qwen'}, '/zz')
        self.assertIn('own server', str(caught.exception))


class OnABoxTest(unittest.TestCase):
    def test_claude_through_the_proxy(self):
        cred = {'setup_model': 'claude-sonnet-5-5', 'llm_token': 'vjt_zz', 'llm_base_urls': PROXY}
        with _found('claude'):
            credential = conversation_kwargs(cred, '/zz/home', where='this worker')['oauth_token']
        self.assertEqual(type(credential).__name__, 'ApiKey')
        self.assertEqual(credential.base_url, PROXY['anthropic'])

    def test_openai_through_the_proxy_is_the_token_and_the_proxys_address(self):
        cred = {'setup_model': 'gpt-6.1-terra', 'llm_token': 'vjt_zz', 'llm_base_urls': PROXY}
        with _found('codex'):
            spends = conversation_kwargs(cred, '/zz/home', where='this worker')
        self.assertEqual(spends['provider_keys'], {'openai': 'vjt_zz'})
        self.assertEqual(spends['base_urls'], {'openai': PROXY['openai']})

    def test_a_box_with_no_proxy_spends_the_projects_own_key(self):
        cred = {'setup_model': 'gpt-6.1-terra', 'provider_keys': {'openai': 'zz-openai'}}
        with _found('codex'):
            spends = conversation_kwargs(cred, '/zz/home', where='this worker')
        self.assertEqual(
            (spends['provider_keys'], spends['base_urls']), ({'openai': 'zz-openai'}, {})
        )


class NotReadyTest(unittest.TestCase):
    def test_a_missing_key_names_the_vendor_the_project_chose(self):
        with _found('codex'), self.assertRaises(NotReady) as caught:
            conversation_kwargs({'setup_model': 'gpt-6.1-terra', 'anthropic_key': 'zz'}, '/zz')
        self.assertIn('OpenAI', str(caught.exception))
        self.assertNotIn('Claude', str(caught.exception))

    def test_a_missing_cli_names_it_and_the_machine(self):
        keys = {'openai': 'k', 'google': 'k'}
        for model, cli in (
            ('gpt-6.1-terra', 'Codex'),
            ('claude-sonnet-5-5', 'Claude'),
        ):
            cred = {'setup_model': model, 'anthropic_key': 'k', 'provider_keys': keys}
            with self.subTest(cli=cli), _found(), self.assertRaises(NotReady) as caught:
                conversation_kwargs(cred, '/zz', where='this worker')
            self.assertIn(f'The {cli} CLI was not found on this worker', str(caught.exception))

    def test_gemini_needs_no_cli_setup_runs_on_varics_own_loop(self):
        cred = {'setup_model': 'gemini-4-hydrogen', 'provider_keys': {'google': 'zz-google'}}
        with _found():
            spends = conversation_kwargs(cred, '/zz', where='this worker')
        self.assertEqual(spends['provider_keys'], {'google': 'zz-google'})


if __name__ == '__main__':
    unittest.main()
