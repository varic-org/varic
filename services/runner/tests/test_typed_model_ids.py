"""A model id typed in the picker is stored as `<provider>/<id>` and runs on THAT provider's CLI,
handed the vendor's own id -- never on whichever CLI the id's shape suggests (R602).

Run:
    cd services && python3 -m pytest runner/tests/test_typed_model_ids.py -q
"""

import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
#: One table of id -> what it names, read by the backend's and the app's suites too.
with open(os.path.join(os.path.dirname(HERE), 'model_id_cases.json')) as _f:
    CASES = json.load(_f)['cases']
sys.path.insert(0, HERE)

import main  # noqa: E402
import model_catalog_gen as catalog  # noqa: E402

from runner.runtime import claude as claude_rt  # noqa: E402
from runner.runtime import codex as codex_rt  # noqa: E402
from runner.runtime import pi as pi_rt  # noqa: E402


class TypedModelIdTest(unittest.TestCase):
    def test_a_typed_id_runs_on_its_providers_cli(self):
        self.assertEqual(main.runtime_for('google/gemini-9-pro').profile.id, 'pi')
        self.assertEqual(main.runtime_for('openai/gpt-5.7').profile.id, 'codex')
        self.assertEqual(main.runtime_for('anthropic/claude-opus-9').profile.id, 'claude')
        self.assertEqual(catalog.provider_for('google/gemini-9-pro'), 'google')

    def test_a_bare_unlisted_id_names_no_vendor_and_is_refused(self):
        with self.assertRaises(main.UnknownModel):
            main.runtime_for('gemini-9-pro')

    def test_the_vendor_is_handed_its_own_id(self):
        cmd = claude_rt.ClaudeRuntime().build_cmd(prompt='p', model='anthropic/claude-opus-9')
        self.assertEqual(cmd[cmd.index('--model') + 1], 'claude-opus-9')
        cmd = codex_rt.CodexRuntime().build_cmd(prompt='p', model='openai/gpt-5.7')
        self.assertEqual(cmd[cmd.index('-m') + 1], 'gpt-5.7')
        cmd = pi_rt.HOSTED.build_cmd(model='google/gemini-9-pro')
        self.assertEqual(cmd[cmd.index('--model') + 1], 'gemini-9-pro')
        models = pi_rt.models_json({'base_url': 'u', 'wire': 'google'}, 'google/gemini-9-pro')
        self.assertEqual(models['providers']['endpoint']['models'], [{'id': 'gemini-9-pro'}])

    def test_the_prefix_never_captures_an_own_server_or_catalog_or_gateway_id(self):
        self.assertEqual(catalog.provider_for('endpoint/qwen3:8b'), 'endpoint')
        self.assertEqual(catalog.dialect_for('endpoint/qwen3:8b'), 'endpoint')
        for row in catalog.MODEL_CATALOG:
            self.assertIsNone(catalog.typed(row['id']))
            self.assertEqual(catalog.vendor_model(row['id']), row['id'])
        for gateway in ('meta/llama-9', 'endpoint/x', 'google/'):
            self.assertIsNone(catalog.typed(gateway), gateway)
        self.assertEqual(catalog.vendor_model('endpoint/qwen3:8b'), 'endpoint/qwen3:8b')

    def test_every_plane_reads_a_stored_id_the_same_way(self):
        for case in CASES:
            mid, provider = case['id'], case['provider']
            with self.subTest(id=mid):
                self.assertEqual(catalog.provider_for(mid), provider)
                self.assertEqual(catalog.vendor_model(mid), case['model'])
                self.assertEqual(
                    catalog.typed(mid), (provider, case['model']) if case['typed'] else None
                )
                if provider:
                    self.assertEqual(catalog.dialect_for(mid), case['dialect'])
                    self.assertTrue(catalog.supported_by_runtime(mid, case['dialect']))
                    self.assertEqual(main.runtime_for(mid).profile.id, case['dialect'])
                else:
                    with self.assertRaises(main.UnknownModel):
                        main.runtime_for(mid)

    def test_a_namespace_id_runs_on_pi_at_its_own_provider_with_its_own_key(self):
        # Held key or a box's relay: the run reaches pi, and OpenRouter is asked for its own id.
        model = 'openrouter/anthropic/claude-sonnet-4.5'
        relay = {'openrouter': 'https://app.example/llm/openrouter/v1'}
        for creds in ({'provider_keys': {'openrouter': 'sk-or-own'}},
                      {'provider_keys': {'openrouter': 'vjt_job'}, 'llm_base_urls': relay}):  # fmt: skip
            with self.subTest(creds=creds), mock.patch.object(pi_rt.HOSTED, 'run') as run:
                main.run_model(prompt='p', model=model, creds=creds)
                env = run.call_args.kwargs['env']
                self.assertEqual(env['VARIC_ENDPOINT_KEY'], creds['provider_keys']['openrouter'])
        self.assertEqual(pi_rt.bare(model), 'anthropic/claude-sonnet-4.5')


if __name__ == '__main__':
    unittest.main()
