"""A runner under a box reaches its model through Varic's LLM proxy (R435).

The control plane serves job tokens in place of keys plus `llm_base_urls`; the runner points
each CLI at them, and a runtime that cannot be pointed elsewhere is refused at dispatch
rather than handed a token it would send to the vendor.

No network, no real CLI. Run:
    cd services && python3 -m unittest runner.tests.test_llm_proxy_creds
"""

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import main  # noqa: E402
import runtime as runtime_seam  # noqa: E402

from runner.runtime.dispatch_harness import _Spy  # noqa: E402

URLS = {
    'anthropic': 'https://varic.test/llm/anthropic',
    'openai': 'https://varic.test/llm/openai/v1',
    'google': 'https://varic.test/llm/google/v1beta',
}
BOX = {
    'anthropic_key': 'vjt_job',
    'provider_keys': {'anthropic': 'vjt_job', 'openai': 'vjt_job'},
    'llm_base_urls': URLS,
}


class ApplyAuthUnderABox(unittest.TestCase):
    def test_the_token_and_both_base_urls_reach_the_child_env(self):
        env = {}
        main.apply_claude_auth(env, BOX)
        self.assertEqual(env['ANTHROPIC_API_KEY'], 'vjt_job')
        self.assertEqual(env['ANTHROPIC_BASE_URL'], URLS['anthropic'])
        self.assertEqual(env['OPENAI_BASE_URL'], URLS['openai'])

    def test_a_fleet_runner_sets_no_base_url(self):
        env = {}
        main.apply_claude_auth(env, {'anthropic_key': 'sk-ant-KEY'})
        self.assertNotIn('ANTHROPIC_BASE_URL', env)
        self.assertNotIn('OPENAI_BASE_URL', env)


class DispatchUnderABox(unittest.TestCase):
    def setUp(self):
        self._saved = dict(runtime_seam._REGISTRY)
        for rid in ('claude', 'codex', 'pi'):
            runtime_seam._REGISTRY[rid] = _Spy(rid, self._saved[rid])
        self.addCleanup(runtime_seam._REGISTRY.update, self._saved)

    def test_claude_is_pointed_at_the_proxy(self):
        # The claude key rides the env every caller builds with apply_claude_auth.
        extra = main.apply_claude_auth({}, BOX)
        main.run_model(prompt='p', model='claude-opus-5-5', creds=BOX, extra_env=extra)
        env = runtime_seam._REGISTRY['claude'].calls[0]['env']
        self.assertEqual(env['ANTHROPIC_API_KEY'], 'vjt_job')
        self.assertEqual(env['ANTHROPIC_BASE_URL'], URLS['anthropic'])

    def test_codex_is_pointed_at_the_proxy_with_the_token_in_its_auth_file(self):
        seen = {}

        def capture(**kw):
            seen['env'] = kw['env']
            with open(os.path.join(kw['env']['CODEX_HOME'], 'auth.json')) as f:
                seen['auth'] = json.load(f)
            with open(os.path.join(kw['env']['CODEX_HOME'], 'config.toml')) as f:
                seen['config'] = f.read()
            return 'ok'

        runtime_seam._REGISTRY['codex'].run = capture
        main.run_model(prompt='p', model='gpt-6.2-sol', creds=BOX)
        # codex 0.144.5 IGNORES the OPENAI_BASE_URL env var (proven live: it sent the job
        # token to api.openai.com); only the `openai_base_url` config key moves it.
        self.assertEqual(seen['config'], f'openai_base_url = "{URLS["openai"]}"\n')
        self.assertEqual(seen['auth']['OPENAI_API_KEY'], 'vjt_job')

    def test_gemini_is_pointed_at_the_relay_with_the_token_in_its_env(self):
        creds = {**BOX, 'provider_keys': {**BOX['provider_keys'], 'google': 'vjt_job'}}
        main.run_model(prompt='p', model='gemini-4-hydrogen', creds=creds)
        spy = runtime_seam._REGISTRY['pi']
        server = spy.models[0]['providers']['endpoint']
        self.assertEqual(server['baseUrl'], URLS['google'])
        self.assertEqual(server['api'], 'google-generative-ai')
        self.assertEqual(server['apiKey'], '$VARIC_ENDPOINT_KEY')
        self.assertEqual(spy.calls[0]['env']['VARIC_ENDPOINT_KEY'], 'vjt_job')

    def test_a_runtime_that_cannot_use_the_proxy_is_refused_before_it_spawns(self):
        spy = runtime_seam._REGISTRY['pi']
        spy.profile = runtime_seam.RuntimeProfile(id='pi', control_transport='cli-jsonl')
        creds = {**BOX, 'provider_keys': {**BOX['provider_keys'], 'google': 'vjt_job'}}
        with self.assertRaises(runtime_seam.RuntimeCapabilityMissing) as caught:
            main.run_model(prompt='p', model='gemini-4-hydrogen', creds=creds)
        self.assertIn('llm-proxy', str(caught.exception))
        self.assertEqual(spy.calls, [])

    def test_another_vendors_routing_never_refuses_a_stage_on_its_own_key(self):
        # A desktop whose Anthropic key is the team pass (routed) and whose Google key is the
        # project's own: the Gemini stage spends no proxied credential, so a runtime that
        # cannot be pointed at the relay still runs it, on the plain key, with no base URL.
        spy = runtime_seam._REGISTRY['pi']
        spy.profile = runtime_seam.RuntimeProfile(id='pi', control_transport='cli-jsonl')
        creds = {
            'anthropic_key': 'vjt_pass',
            'provider_keys': {'anthropic': 'vjt_pass', 'google': 'AIza-own-key'},
            'llm_base_urls': {'anthropic': URLS['anthropic']},
        }
        main.run_model(prompt='p', model='gemini-4-hydrogen', creds=creds)
        server = spy.models[0]['providers']['endpoint']
        self.assertEqual(server['baseUrl'], 'https://generativelanguage.googleapis.com/v1beta')
        self.assertEqual(spy.calls[0]['env']['VARIC_ENDPOINT_KEY'], 'AIza-own-key')

    def test_every_runtime_a_box_runs_can_be_pointed_at_the_relay(self):
        declared = {rid for rid, rt in self._saved.items() if rt.profile.can('llm-proxy')}
        self.assertEqual(declared, set(runtime_seam.registered_runtimes()))


if __name__ == '__main__':
    unittest.main()
