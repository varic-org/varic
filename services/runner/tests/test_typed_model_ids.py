"""A model id typed in the picker is stored as `<provider>/<id>` and runs on THAT provider's CLI,
handed the vendor's own id -- never on whichever CLI the id's shape suggests (R602).

Run:
    cd services && python3 -m pytest runner/tests/test_typed_model_ids.py -q
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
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
        for gateway in ('openrouter/anthropic/claude-x', 'meta/llama-9', 'endpoint/x', 'google/'):
            self.assertIsNone(catalog.typed(gateway), gateway)
        self.assertEqual(catalog.vendor_model('endpoint/qwen3:8b'), 'endpoint/qwen3:8b')


if __name__ == '__main__':
    unittest.main()
