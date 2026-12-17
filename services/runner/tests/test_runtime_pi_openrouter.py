"""A ticket on an OpenRouter model (`openrouter/<vendor>/<model>`) runs on pi: the project's
OpenRouter key reaches pi as the key models.json names and nothing else does, pi dials
OpenRouter's chat-completions API -- or Varic's relay on a box, on a job token -- with
OpenRouter's own id, and a project with no OpenRouter key is refused before anything spawns.
pi states no price for it, so pi dials a local pass-through (`llm_core.passthrough`) that
forwards each call unchanged to OpenRouter or the relay and adds up the `usage.cost` each answer
states: the run costs that sum, or is unpriced when any answer had no price.

No network, no real CLI. Run:
    cd services && python3 -m unittest runner.tests.test_runtime_pi_openrouter -v
"""

import http.server
import json
import os
import sys
import tempfile
import threading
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
        """OpenRouter has one route on the runner: pi. The owned HTTP loop does not take it,
        so `review.py` falls to `run_model`."""
        review_vendor = main._seam_module('review_vendor')
        self.assertIsNone(review_vendor.lit_provider_for(MODEL, CREDS))
        self.assertEqual(review_vendor.lit_provider_for('gemini-4-hydrogen', CREDS), 'google')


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


FAKE_PI = """import json, os, sys, urllib.request
sys.stdin.read()
home = os.environ['PI_CODING_AGENT_DIR']
with open(os.path.join(home, 'models.json')) as f:
    base = json.load(f)['providers']['endpoint']['baseUrl']
for _ in range(2):
    asked = urllib.request.Request(base + '/chat/completions', data=b'{}', method='POST',
        headers={'Authorization': 'Bearer ' + os.environ['VARIC_ENDPOINT_KEY'],
                 'Content-Type': 'application/json'})
    urllib.request.urlopen(asked, timeout=10).read()
with open(%r, encoding='utf-8') as f:
    sys.stdout.write(f.read())
"""


class _OpenRouter(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    seen, costs = [], []

    def do_POST(self):
        self.rfile.read(int(self.headers.get('Content-Length') or 0))
        self.seen.append((self.path, self.headers.get('Authorization')))
        cost = self.costs.pop(0)
        usage = {
            'prompt_tokens': 7,
            'completion_tokens': 1,
            **({} if cost is None else {'cost': cost}),
        }
        body = f'data: {json.dumps({"choices": [], "usage": usage})}\n\ndata: [DONE]\n\n'.encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class TallyTest(unittest.TestCase):
    """The recorded run's stream, printed by a stand-in pi that first makes two calls the way
    pi does: models.json's base, the key in VARIC_ENDPOINT_KEY."""

    def setUp(self):
        _OpenRouter.seen = []
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _OpenRouter)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.gateway = f'http://127.0.0.1:{server.server_address[1]}'
        self.dir = tempfile.mkdtemp()
        fake = os.path.join(self.dir, 'pi')
        fixture = os.path.join(FIXTURES, 'pi_1_0_2_openrouter_tool_turn.jsonl')
        with open(fake, 'w', encoding='utf-8') as f:
            f.write(f'#!{sys.executable}\n' + FAKE_PI % fixture)
        os.chmod(fake, 0o755)

    def run_pi(self, costs, creds=CREDS):
        _OpenRouter.costs = list(costs)
        jail = tempfile.mkdtemp(dir=self.dir)
        env = pi.child_env({}, jail, pi.hosted_server(creds, 'openrouter'), MODEL, full_tools=False)
        with mock.patch.dict(os.environ, {'VARIC_PI_BIN': os.path.join(self.dir, 'pi')}):
            res = pi.HOSTED.run(prompt='p', model=MODEL, env=env, timeout=60)
        self.assertEqual(res.status, 'ok', res.error_message)
        return res, main._metrics_for(res.lines, MODEL)

    def test_on_its_own_key_the_run_costs_what_openrouters_answers_say(self):
        own = (f'{self.gateway}/api/v1', 'chat-completions', True)
        with mock.patch.dict(pi.HOSTED_SERVERS, {'openrouter': own}):
            res, metrics = self.run_pi([0.0004, 0.0001])
        self.assertAlmostEqual(res.cost_usd, 0.0005)
        self.assertAlmostEqual(metrics['cost_usd'], 0.0005)
        self.assertEqual(metrics['turns'], 2)
        self.assertEqual(_OpenRouter.seen, [('/api/v1/chat/completions', 'Bearer sk-or-own')] * 2)

    def test_on_a_box_it_goes_through_the_relay_on_the_job_token(self):
        relay = f'{self.gateway}/llm/openrouter/v1'
        creds = {'provider_keys': {'openrouter': 'vjt_job'}, 'llm_base_urls': {'openrouter': relay}}
        _, metrics = self.run_pi([0.002, 0.003], creds)
        self.assertAlmostEqual(metrics['cost_usd'], 0.005)
        self.assertEqual(
            _OpenRouter.seen, [('/llm/openrouter/v1/chat/completions', 'Bearer vjt_job')] * 2
        )

    def test_an_answer_with_no_price_leaves_the_run_unpriced(self):
        relay = f'{self.gateway}/llm/openrouter/v1'
        creds = {'provider_keys': {'openrouter': 'vjt_job'}, 'llm_base_urls': {'openrouter': relay}}
        res, metrics = self.run_pi([0.002, None], creds)
        self.assertIsNone(res.cost_usd)
        self.assertIsNone(metrics['cost_usd'])

    def test_pi_never_holds_the_real_key_and_the_tap_is_revoked(self):
        before = set(pi_passthrough().TOKENS)
        relay = f'{self.gateway}/llm/openrouter/v1'
        creds = {'provider_keys': {'openrouter': 'vjt_job'}, 'llm_base_urls': {'openrouter': relay}}
        jail = tempfile.mkdtemp(dir=self.dir)
        env = pi.child_env({}, jail, pi.hosted_server(creds, 'openrouter'), MODEL, full_tools=False)
        seen = {}

        def spy(cmd, **kw):
            seen['env'] = kw['env']
            with open(os.path.join(kw['env']['PI_CODING_AGENT_DIR'], 'models.json')) as f:
                seen['base'] = json.load(f)['providers']['endpoint']['baseUrl']
            return [], mock.Mock(returncode=0)

        with mock.patch.object(pi.supervise, 'stream', spy), \
                mock.patch.object(pi.PiRuntime, 'available', return_value=True), \
                mock.patch.object(pi, 'link_helpers'):  # fmt: skip
            pi.HOSTED.run(prompt='p', model=MODEL, env=env)
        self.assertNotEqual(seen['env']['VARIC_ENDPOINT_KEY'], 'vjt_job')
        self.assertTrue(seen['base'].startswith('http://127.0.0.1:'))
        self.assertEqual(set(pi_passthrough().TOKENS), before)

    def test_a_vendor_whose_answers_state_no_price_is_never_tapped(self):
        server = pi.hosted_server({'provider_keys': {'google': 'AIza'}}, 'google')
        with tempfile.TemporaryDirectory() as jail:
            env = pi.child_env({}, jail, server, 'gemini-4-hydrogen', full_tools=False)
        self.assertNotIn(pi.TALLY, env)


def pi_passthrough():
    from llm_core import passthrough

    return passthrough


if __name__ == '__main__':
    unittest.main()
