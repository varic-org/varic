"""Tickets on the user's own server run on pi (D2): the server and its key reach pi and
nothing else does, the read-only stages are held to read tools, and the answer, the usage
and an unreachable server are read off pi's own events (recorded from the pinned 1.0.2).

No network, no real CLI. Run:
    cd services && python3 -m unittest runner.tests.test_runtime_pi -v
"""

import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import main  # noqa: E402
import runtime as runtime_seam  # noqa: E402

from runner.runtime.dispatch_harness import _Spy  # noqa: E402

pi = main._rt_pi

FIXTURES = os.path.join(HERE, 'tests', 'fixtures')
MODEL = 'endpoint/qwen3:8b'
SERVER = {
    'base_url': 'http://127.0.0.1:11434/v1',
    'token': 'zz-own-key',
    'wire': 'chat-completions',
    'windows': {'qwen3:8b': 16384},
}
CREDS = {'endpoint': SERVER, 'provider_keys': {'anthropic': 'sk-ant-other'}}


def _fixture(name):
    with open(os.path.join(FIXTURES, name), encoding='utf-8') as f:
        return f.readlines()


class DispatchTest(unittest.TestCase):
    def setUp(self):
        saved = dict(runtime_seam._REGISTRY)
        self.spy = runtime_seam._REGISTRY['endpoint'] = _Spy('endpoint', saved['endpoint'])
        self.addCleanup(runtime_seam._REGISTRY.update, saved)
        self.seen = {}

        def capture(**kw):
            self.seen.update(kw)
            with open(os.path.join(kw['env']['PI_CODING_AGENT_DIR'], 'models.json')) as f:
                self.seen['models'] = json.load(f)
            return 'ok'

        self.spy.run = capture

    def test_the_server_rides_models_json_and_its_key_only_the_env(self):
        extra = {'ANTHROPIC_API_KEY': 'sk-ant-other', 'OPENAI_API_KEY': 'sk-other'}
        main.run_model(prompt='p', model=MODEL, creds=CREDS, extra_env=extra, full_tools=True)
        provider = self.seen['models']['providers']['endpoint']
        self.assertEqual(provider['baseUrl'], SERVER['base_url'])
        self.assertEqual(provider['api'], 'openai-completions')
        self.assertEqual(provider['models'], [{'id': 'qwen3:8b', 'contextWindow': 16384}])
        self.assertNotIn('zz-own-key', json.dumps(self.seen['models']))
        env = self.seen['env']
        self.assertEqual(env['VARIC_ENDPOINT_KEY'], 'zz-own-key')
        self.assertNotIn('ANTHROPIC_API_KEY', env)
        self.assertNotIn('OPENAI_API_KEY', env)

    def test_the_messages_wire_is_pis_anthropic_api(self):
        creds = {'endpoint': {**SERVER, 'wire': 'messages'}}
        main.run_model(prompt='p', model=MODEL, creds=creds)
        self.assertEqual(self.seen['models']['providers']['endpoint']['api'], 'anthropic-messages')

    def test_no_server_handed_over_is_refused_never_another_vendor(self):
        with self.assertRaises(main.NoProjectCredential):
            main.run_model(prompt='p', model=MODEL, creds={'provider_keys': {'anthropic': 'k'}})
        self.assertEqual(self.seen, {})

    def test_a_box_job_dials_the_relay_on_its_job_token(self):
        relay = {**SERVER, 'base_url': 'https://varic.test/llm/endpoint/v1', 'token': 'vjt_job'}
        creds = {
            'endpoint': relay,
            'llm_base_urls': {'endpoint': 'https://varic.test/llm/endpoint'},
        }
        main.run_model(prompt='p', model=MODEL, creds=creds)
        self.assertEqual(self.seen['env']['VARIC_ENDPOINT_KEY'], 'vjt_job')
        base = self.seen['models']['providers']['endpoint']['baseUrl']
        self.assertEqual(base, relay['base_url'])


class ArgvTest(unittest.TestCase):
    def test_a_model_on_the_projects_server_runs_on_pi(self):
        self.assertIs(main.runtime_for(MODEL), pi.RUNTIME)

    def test_read_only_stages_get_read_tools_and_nothing_else(self):
        cmd = pi.RUNTIME.build_cmd(model=MODEL, tools='Read,Grep,Glob')
        self.assertEqual(cmd[cmd.index('--tools') + 1], 'read,grep,find,ls')
        self.assertIn('--no-tools', pi.RUNTIME.build_cmd(model=MODEL, tools=''))

    def test_nothing_ambient_is_loaded_and_the_model_is_the_servers_own_name(self):
        cmd = pi.RUNTIME.build_cmd(model=MODEL)
        for flag in ('-ne', '-ns', '-np', '--no-approve', '--no-session'):
            self.assertIn(flag, cmd)
        self.assertEqual(cmd[cmd.index('--model') + 1], 'qwen3:8b')
        self.assertNotIn('--', cmd)

    def test_a_proxy_the_machine_needs_reaches_the_jailed_child(self):
        source = {'PATH': '/bin', 'HTTPS_PROXY': 'http://proxy:3128', 'NO_PROXY': 'localhost'}
        source['ANTHROPIC_API_KEY'] = 'sk-ant-other'
        with tempfile.TemporaryDirectory() as jail:
            env = pi.child_env(source, jail, SERVER, MODEL, full_tools=False)
        self.assertEqual(env['HTTPS_PROXY'], 'http://proxy:3128')
        self.assertEqual(env['NO_PROXY'], 'localhost')
        self.assertNotIn('ANTHROPIC_API_KEY', env)


class StreamTest(unittest.TestCase):
    def test_a_finished_turn_reads_its_answer_and_usage(self):
        lines = _fixture('pi_1_0_2_tool_turn.jsonl')
        self.assertEqual(pi.RUNTIME.assistant_text(lines), 'DONE')
        self.assertEqual(pi.RUNTIME.classify_stream_failure(lines), ('', ''))
        metrics = main._metrics_for(lines, MODEL)
        self.assertEqual(metrics['turns'], 2)
        self.assertIsNone(metrics['cost_usd'])
        self.assertGreater(metrics['input_tokens'], 0)

    def test_a_read_only_run_offers_the_model_no_shell_and_no_writes(self):
        """Recorded on 1.0.2 under `--tools read,grep,find,ls`: the tools pi hands the model
        are exactly those, and the turn still reads the file and answers."""
        lines = _fixture('pi_1_0_2_read_only.jsonl')
        system = next(
            e['message']
            for e in map(json.loads, lines)
            if e.get('message', {}).get('role') == 'system'
        )
        offered = {t['name'] for t in system['toolsAdded']}
        self.assertEqual(offered, {'read', 'grep', 'find', 'ls'})
        self.assertTrue({'bash', 'edit', 'write'}.isdisjoint(offered))
        self.assertTrue(any('"tool_execution_end"' in ln for ln in lines))
        self.assertEqual(pi.RUNTIME.assistant_text(lines), 'The deploy uses port 7431.')
        self.assertEqual(pi.failure(lines), '')

    def test_a_retry_that_recovered_is_a_success(self):
        retry = [
            '{"type":"auto_retry_start","attempt":1,"errorMessage":"Connection error."}\n',
            '{"type":"auto_retry_end","success":true,"attempt":1}\n',
        ]
        lines = _fixture('pi_1_0_2_unreachable.jsonl')[:8] + retry
        lines += _fixture('pi_1_0_2_tool_turn.jsonl')
        self.assertEqual(pi.failure(lines), '')
        self.assertEqual(pi.RUNTIME.assistant_text(lines), 'DONE')

    def test_a_run_that_ends_with_no_answer_is_infra(self):
        lines = [ln for ln in _fixture('pi_1_0_2_tool_turn.jsonl') if '"assistant"' not in ln]
        kind, message = pi.RUNTIME.classify_stream_failure(lines)
        self.assertEqual(kind, 'infra')
        self.assertIn('without an answer', message)

    def test_an_unreachable_server_is_infra_with_the_servers_words_though_pi_exits_0(self):
        lines = _fixture('pi_1_0_2_unreachable.jsonl')
        kind, message = main._classify_stream_failure(lines, MODEL)
        self.assertEqual(kind, 'infra')
        self.assertIn('Connection error', message)


if __name__ == '__main__':
    unittest.main()
