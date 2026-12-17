"""Gemini tickets run on pi (dialect `pi`): the project's Google key reaches pi as the key
models.json names and nothing else does, pi dials Google's own API -- or Varic's relay on a
box -- and a project with no Google key is refused before anything spawns.

No network, no real CLI. Run:
    cd services && python3 -m unittest runner.tests.test_runtime_pi_hosted -v
"""

import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import main  # noqa: E402
import runtime as runtime_seam  # noqa: E402

from runner.runtime.dispatch_harness import _Spy  # noqa: E402

pi = main._rt_pi

MODEL = 'gemini-4-hydrogen'
CREDS = {'provider_keys': {'google': 'AIza-own', 'anthropic': 'sk-ant-other'}}
FIXTURES = os.path.join(HERE, 'tests', 'fixtures')


class CatalogTest(unittest.TestCase):
    def test_every_google_row_runs_on_pi(self):
        rows = [r for r in main._catalog.MODEL_CATALOG if r['provider'] == 'google']
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(main._catalog.dialect_for(row['id']), 'pi', row['id'])
            self.assertEqual(main.runtime_for(row['id']).profile.id, 'pi')

    def test_the_models_json_speaks_googles_api_with_the_key_as_an_env_reference(self):
        """`input` carries image: without it pi's read tool drops a screenshot before Gemini
        sees it."""
        server = {'base_url': pi.GOOGLE_BASE_URL, 'token': 'AIza-own', 'wire': 'google'}
        provider = pi.models_json(server, MODEL)['providers']['endpoint']
        self.assertEqual(
            provider,
            {
                'baseUrl': 'https://generativelanguage.googleapis.com/v1beta',
                'api': 'google-generative-ai',
                'apiKey': '$VARIC_ENDPOINT_KEY',
                'models': [{'id': MODEL, 'input': ['text', 'image']}],
            },
        )

    def test_a_model_on_your_own_server_declares_no_image_input(self):
        server = {'base_url': 'http://gpu.lan/v1', 'token': 't', 'wire': 'chat-completions'}
        entry = pi.models_json(server, 'endpoint/qwen3-coder')['providers']['endpoint']['models']
        self.assertEqual(entry, [{'id': 'qwen3-coder'}])
        self.assertFalse(pi.PROFILE.can('images'))


class DispatchTest(unittest.TestCase):
    def setUp(self):
        saved = dict(runtime_seam._REGISTRY)
        self.spy = runtime_seam._REGISTRY['pi'] = _Spy('pi', saved['pi'])
        self.addCleanup(runtime_seam._REGISTRY.update, saved)

    def _server(self):
        return self.spy.models[0]['providers']['endpoint']

    def test_only_the_models_own_vendor_key_reaches_the_child(self):
        """R100: pi serves Gemini and the project's own server; a Gemini run carries the
        Google key and nothing else -- no other vendor's key, no ambient Google key."""
        stray = 'AIza-stray-ambient'
        ambient = {'GEMINI_API_KEY': stray, 'GOOGLE_API_KEY': stray, 'OPENAI_API_KEY': 'x'}
        ambient['GOOGLE_GENERATIVE_AI_API_KEY'] = stray
        for full_tools in (False, True):
            with self.subTest(full_tools=full_tools), mock.patch.dict(os.environ, ambient):
                self.spy.calls.clear()
                main.run_model(prompt='p', model=MODEL, creds=CREDS, full_tools=full_tools)
                env = self.spy.calls[0]['env']
                self.assertEqual(env['VARIC_ENDPOINT_KEY'], 'AIza-own')
                self.assertNotIn(stray, json.dumps(env))
                self.assertNotIn('OPENAI_API_KEY', env)
                self.assertNotIn('sk-ant-other', json.dumps(env))
        self.assertEqual(self._server()['baseUrl'], pi.GOOGLE_BASE_URL)
        self.assertNotIn('AIza-own', json.dumps(self.spy.models))

    def test_no_google_key_is_refused_before_anything_spawns(self):
        with self.assertRaises(main.NoProjectCredential) as caught:
            main.run_model(prompt='p', model=MODEL, creds={'provider_keys': {'anthropic': 'k'}})
        self.assertIn('no google credential', str(caught.exception))
        self.assertEqual(self.spy.calls, [])

    def test_a_box_job_dials_the_relay_on_its_job_token(self):
        relay = 'https://varic.test/llm/google/v1beta'
        creds = {'provider_keys': {'google': 'vjt_job'}, 'llm_base_urls': {'google': relay}}
        main.run_model(prompt='p', model=MODEL, creds=creds)
        self.assertEqual(self._server()['baseUrl'], relay)
        self.assertEqual(self.spy.calls[0]['env']['VARIC_ENDPOINT_KEY'], 'vjt_job')

    def test_a_read_only_allowlist_cannot_write_on_this_dialect(self):
        """R262: a read-only stage on Gemini is handed pi's read tools and nothing else."""
        main.run_model(prompt='p', model=MODEL, creds=CREDS, tools='Read,Grep,Glob')
        self.assertEqual(self.spy.calls[0]['tools'], 'Read,Grep,Glob')
        cmd = pi.HOSTED.build_cmd(model=MODEL, tools=self.spy.calls[0]['tools'])
        self.assertEqual(cmd[cmd.index('--tools') + 1], 'read,grep,find,ls')
        for tool in ('bash', 'edit', 'write'):
            self.assertNotIn(tool, cmd[cmd.index('--tools') + 1].split(','))


class StreamTest(unittest.TestCase):
    def test_a_hosted_turn_is_priced_off_its_catalog_row(self):
        with open(os.path.join(FIXTURES, 'pi_1_0_2_tool_turn.jsonl'), encoding='utf-8') as f:
            lines = f.readlines()
        metrics = main._metrics_for(lines, MODEL)
        self.assertGreater(metrics['cost_usd'], 0)
        self.assertIsNone(pi.RUNTIME.metrics(lines, MODEL)['cost_usd'])

    def test_a_failure_names_the_vendor_not_your_server(self):
        with open(os.path.join(FIXTURES, 'pi_1_0_2_unreachable.jsonl'), encoding='utf-8') as f:
            lines = f.readlines()
        self.assertEqual(
            pi.HOSTED.classify_stream_failure(lines),
            ('infra', 'the model vendor: Connection error.'),
        )


if __name__ == '__main__':
    unittest.main()
