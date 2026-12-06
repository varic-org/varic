"""A ticket on an OpenRouter model (`openrouter/<vendor>/<model>`) runs on pi: the project's
OpenRouter key reaches pi as the key models.json names and nothing else does, pi dials
OpenRouter's chat-completions API -- or Varic's relay on a box, on a job token -- with
OpenRouter's own id, and a project with no OpenRouter key is refused before anything spawns.

No network, no real CLI. Run:
    cd services && python3 -m unittest runner.tests.test_runtime_pi_openrouter -v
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

MODEL = 'openrouter/anthropic/claude-sonnet-4.5'
CREDS = {'provider_keys': {'openrouter': 'sk-or-own', 'anthropic': 'sk-ant-other', 'google': 'AI'}}
RELAY = 'https://varic.test/llm/openrouter/v1'
FIXTURES = os.path.join(HERE, 'tests', 'fixtures')


class DispatchTest(unittest.TestCase):
    def setUp(self):
        saved = dict(runtime_seam._REGISTRY)
        self.spy = runtime_seam._REGISTRY['pi'] = _Spy('pi', saved['pi'])
        self.addCleanup(runtime_seam._REGISTRY.update, saved)

    def test_pi_dials_openrouter_with_its_own_id_and_the_key_as_an_env_reference(self):
        main.run_model(prompt='p', model=MODEL, creds=CREDS)
        self.assertEqual(
            self.spy.models[0]['providers']['endpoint'],
            {
                'baseUrl': 'https://openrouter.ai/api/v1',
                'api': 'openai-completions',
                'apiKey': '$VARIC_ENDPOINT_KEY',
                # One `openrouter/` off, never two: `anthropic/…` is OpenRouter's id.
                'models': [{'id': 'anthropic/claude-sonnet-4.5'}],
            },
        )
        cmd = pi.HOSTED.build_cmd(model=MODEL)
        self.assertEqual(cmd[cmd.index('--model') + 1], 'anthropic/claude-sonnet-4.5')
        self.assertEqual(cmd[cmd.index('--provider') + 1], 'endpoint')

    def test_only_the_openrouter_key_reaches_the_child(self):
        stray = 'sk-or-stray-ambient'
        ambient = {'OPENROUTER_API_KEY': stray, 'OPENAI_API_KEY': 'x', 'GEMINI_API_KEY': 'y'}
        ambient['ANTHROPIC_API_KEY'] = 'z-ambient'
        for full_tools in (False, True):
            with self.subTest(full_tools=full_tools), mock.patch.dict(os.environ, ambient):
                self.spy.calls.clear()
                main.run_model(prompt='p', model=MODEL, creds=CREDS, full_tools=full_tools)
                env = self.spy.calls[0]['env']
                self.assertEqual(env['VARIC_ENDPOINT_KEY'], 'sk-or-own')
                for name in pi._FOREIGN:
                    self.assertNotIn(name, env)
                self.assertNotIn(stray, json.dumps(env))
                self.assertNotIn('sk-ant-other', json.dumps(env))
        self.assertNotIn('sk-or-own', json.dumps(self.spy.models))

    def test_a_box_job_dials_the_relay_on_its_job_token(self):
        creds = {'provider_keys': {'openrouter': 'vjt_job'}, 'llm_base_urls': {'openrouter': RELAY}}
        main.run_model(prompt='p', model=MODEL, creds=creds)
        server = self.spy.models[0]['providers']['endpoint']
        self.assertEqual(server['baseUrl'], RELAY)
        self.assertEqual(server['api'], 'openai-completions')
        self.assertEqual(server['models'], [{'id': 'anthropic/claude-sonnet-4.5'}])
        self.assertEqual(self.spy.calls[0]['env']['VARIC_ENDPOINT_KEY'], 'vjt_job')

    def test_no_openrouter_key_is_refused_by_name_before_anything_spawns(self):
        for creds in ({'provider_keys': {'anthropic': 'k', 'google': 'g'}},
                      {'provider_keys': {'anthropic': 'k'}, 'llm_base_urls': {'openrouter': RELAY}}):  # fmt: skip
            with self.subTest(creds=creds), self.assertRaises(main.NoProjectCredential) as caught:
                main.run_model(prompt='p', model=MODEL, creds=creds)
            self.assertIn('no openrouter credential', str(caught.exception))
        self.assertEqual(self.spy.calls, [])

    def test_a_read_only_stage_is_handed_read_tools_only(self):
        main.run_model(prompt='p', model=MODEL, creds=CREDS, tools='Read,Grep,Glob')
        cmd = pi.HOSTED.build_cmd(model=MODEL, tools=self.spy.calls[0]['tools'])
        self.assertEqual(cmd[cmd.index('--tools') + 1], 'read,grep,find,ls')

    def test_a_review_stage_runs_on_the_same_route_never_another_vendors_loop(self):
        """Lit or dark, OpenRouter has one route on the runner: pi. With every provider lit
        the owned HTTP loop still does not take it, so `review.py` falls to `run_model`."""
        review_vendor = main._seam_module('review_vendor')
        lit = mock.Mock(
            enabled_providers=lambda: {'openai', 'google', 'endpoint', 'openrouter'},
            http_surfaces=lambda: {'premap'},
        )
        with mock.patch.object(review_vendor, '_vendor_complete', return_value=lit):
            self.assertIsNone(review_vendor.lit_provider_for(MODEL, CREDS))
            self.assertEqual(review_vendor.lit_provider_for('gemini-3.6-flash', CREDS), 'google')


class RouteTableTest(unittest.TestCase):
    def test_google_is_served_exactly_as_before(self):
        self.assertEqual(
            pi.hosted_server({'provider_keys': {'google': 'AIza-own'}}, 'google'),
            {
                'base_url': 'https://generativelanguage.googleapis.com/v1beta',
                'token': 'AIza-own',
                'wire': 'google',
            },
        )
        self.assertEqual(pi.PI_API['google'], 'google-generative-ai')

    def test_a_provider_with_no_row_is_refused_by_name_with_its_key_sent_nowhere(self):
        # No hosted vendor lacks a row today; the refusal stays for the next namespace.
        self.assertIsNone(pi.hosted_server({'provider_keys': {'acme': 'k'}}, 'acme'))
        with (
            mock.patch.dict(pi.HOSTED_SERVERS, clear=True),
            mock.patch.object(pi.HOSTED, 'run') as run,
            self.assertRaises(main.UnknownModel) as caught,
        ):
            main.run_model(prompt='p', model=MODEL, creds=CREDS)
        self.assertIn('ticket runs cannot reach yet', str(caught.exception))
        self.assertIn('openrouter', str(caught.exception))
        run.assert_not_called()

    def test_an_openrouter_turn_is_unpriced_never_free(self):
        usage = {'input_tokens': 1000, 'output_tokens': 100, 'cache_read': 0, 'cache_write': 0}
        with mock.patch.object(pi, 'extract_pi_usage', return_value={'usage': usage, 'turns': 1}):
            self.assertIsNone(pi.HOSTED.metrics([], MODEL)['cost_usd'])


class RecordedStreamTest(unittest.TestCase):
    """A real run through `run_model` on pi 1.0.2 against OpenRouter (qwen/qwen3.7-flash,
    2026-12-05): one `write` tool call, then the answer. Paths and response ids scrubbed."""

    def setUp(self):
        name = 'pi_1_0_2_openrouter_tool_turn.jsonl'
        with open(os.path.join(FIXTURES, name), encoding='utf-8') as f:
            self.lines = f.readlines()

    def test_the_run_reads_as_an_answer_with_its_tokens_and_no_failure(self):
        self.assertEqual(pi.extract_pi_text(self.lines), 'done')
        self.assertEqual(pi.failure(self.lines, pi.HOSTED.who), '')
        self.assertEqual(pi.HOSTED.classify_stream_failure(self.lines), ('', ''))
        metrics = main._metrics_for(self.lines, 'openrouter/qwen/qwen3.7-flash')
        self.assertEqual(metrics['turns'], 2)
        self.assertEqual((metrics['input_tokens'], metrics['output_tokens']), (3342, 98))
        self.assertEqual(metrics['cache_read'], 1536)
        self.assertIsNone(metrics['cost_usd'])

    def test_pi_called_openrouters_own_id_on_chat_completions_and_used_a_tool(self):
        ends = list(pi._assistant_ends(self.lines))
        self.assertEqual({m['model'] for m in ends}, {'qwen/qwen3.7-flash'})
        self.assertEqual({m['api'] for m in ends}, {'openai-completions'})
        calls = [c for m in ends for c in m['content'] if c['type'] == 'toolCall']
        self.assertEqual([c['name'] for c in calls], ['write'])
        self.assertEqual(ends[-1]['stopReason'], 'stop')


if __name__ == '__main__':
    unittest.main()
