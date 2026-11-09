import sys
import tempfile
import unittest
from pathlib import Path

from agents_core.harnesses import BRIEF_NOW, Claude, Codex, Pi
from agents_core.login import Login

AGENT = {'model': '', 'instructions': 'Be brief.', 'tools': ['read', 'grep']}


class ClaudeTests(unittest.TestCase):
    def test_stream_json_maps_to_steps(self):
        h = Claude()
        stream = [
            {'type': 'system', 'subtype': 'init'},
            {'type': 'assistant', 'message': {'content': [
                {'type': 'text', 'text': 'Reading.'},
                {'type': 'tool_use', 'id': 't1', 'name': 'Read', 'input': {'file_path': 'a.md'}},
            ]}},
            {'type': 'user', 'message': {'content': [
                {'type': 'tool_result', 'tool_use_id': 't1', 'content': 'hello'},
            ]}},
            {'type': 'result', 'subtype': 'success', 'is_error': False, 'result': 'hello'},
        ]  # fmt: skip
        steps = [s for e in stream for s in h.steps(e)]
        self.assertEqual(
            [(k, n) for k, n, _ in steps],
            [('model_text', 'assistant'), ('tool_call', 'Read'), ('tool_result', 'Read')],
        )
        self.assertTrue(h.done(stream[-1]))

    def test_argv_env(self):
        args, env = Claude(['claude']).spawn_args(
            AGENT, Login('claude', 'anthropic', {'X': 'k'}), 'H'
        )
        self.assertEqual(args[args.index('--tools') + 1], 'Grep,Read,Skill')
        self.assertEqual((env['X'], env['CLAUDE_CONFIG_DIR']), ('k', 'H'))

    def test_skill_is_a_tool_even_for_an_agent_with_none(self):
        args, _ = Claude(['claude']).spawn_args(
            {**AGENT, 'tools': []}, Login('claude', 'anthropic', {}), 'H'
        )
        self.assertEqual(args[args.index('--tools') + 1], 'Skill')


class ClaudeSessionTests(unittest.TestCase):
    def test_new_chat_names_its_session_and_the_next_message_resumes_it(self):
        with tempfile.TemporaryDirectory() as home:
            login = Login('claude', 'anthropic', {'ANTHROPIC_API_KEY': 'k'})
            h = Claude(['claude'])
            args, env = h.spawn_args(AGENT, login, home)
            sid = args[args.index('--session-id') + 1]
            self.assertIsNone(h.session_id)
            h.steps({'type': 'system', 'subtype': 'init', 'session_id': sid})
            self.assertEqual(h.session_id, sid)
            self.assertEqual(env['CLAUDE_CONFIG_DIR'], home)
            again, _ = Claude(['claude']).spawn_args(AGENT, login, home, sid)
            self.assertEqual(again[again.index('--resume') + 1], sid)


class UsageTests(unittest.TestCase):
    def test_each_harness_reports_input_with_cached_tokens(self):
        pi = {
            'type': 'message_end',
            'message': {
                'role': 'assistant',
                'usage': {
                    'input': 100,
                    'cacheRead': 900,
                    'cacheWrite': 0,
                    'output': 20,
                    'cost': {'total': 0.01},
                },
            },
        }
        claude = {
            'type': 'result',
            'total_cost_usd': 0.02,
            'usage': {
                'input_tokens': 10,
                'cache_read_input_tokens': 900,
                'cache_creation_input_tokens': 90,
                'output_tokens': 20,
            },
        }
        codex = {
            'type': 'turn.completed',
            'usage': {'input_tokens': 1000, 'cached_input_tokens': 900, 'output_tokens': 20},
        }
        self.assertEqual(Pi().usage(pi), {'input': 1000, 'cached': 900, 'output': 20, 'cost': 0.01})
        self.assertEqual(
            Claude().usage(claude), {'input': 1000, 'cached': 900, 'output': 20, 'cost': 0.02}
        )
        self.assertEqual(Codex().usage(codex), {'input': 1000, 'cached': 900, 'output': 20})
        self.assertIsNone(Codex().usage({'type': 'item.completed'}))

    def test_each_harness_names_the_model_that_ran(self):
        pi = {'type': 'message_end', 'message': {'role': 'assistant', 'model': 'glm-5'}}
        self.assertEqual(Pi().model(pi), 'glm-5')
        self.assertIsNone(Pi().model({'type': 'message_end', 'message': {'role': 'user'}}))
        init = {'type': 'system', 'subtype': 'init', 'model': 'claude-sonnet-5'}
        reply = {'type': 'assistant', 'message': {'model': 'claude-haiku-5', 'content': []}}
        self.assertEqual([Claude().model(init), Claude().model(reply)],
                         ['claude-sonnet-5', 'claude-haiku-5'])  # fmt: skip
        self.assertIsNone(Codex().model({'type': 'thread.started', 'thread_id': 't'}))
        synthetic = {'type': 'assistant', 'message': {'model': '<synthetic>', 'content': []}}
        self.assertIsNone(Claude().model(synthetic))

    def test_codex_turn_usage_is_its_share_of_the_thread_totals(self):
        with tempfile.TemporaryDirectory() as home:
            login = Login('codex', 'openai', {'OPENAI_API_KEY': 'k'})
            done = lambda n, c: {
                'type': 'turn.completed',
                'usage': {  # noqa: E731
                    'input_tokens': n,
                    'cached_input_tokens': c,
                    'output_tokens': 5,
                },
            }
            first = Codex(['codex'])
            first.spawn_args(AGENT, login, home)
            self.assertEqual(first.usage(done(20000, 9000))['input'], 20000)
            first.cleanup(home)
            second = Codex(['codex'])
            second.spawn_args(AGENT, login, home, 'thread-1')
            self.assertEqual(
                second.usage(done(31000, 19000)), {'input': 11000, 'cached': 10000, 'output': 0}
            )


class CodexTests(unittest.TestCase):
    def test_json_events_map_to_steps(self):
        h = Codex()
        stream = [
            {'type': 'item.started', 'item': {'id': 'i1', 'type': 'command_execution', 'command': 'ls'}},
            {'type': 'item.completed', 'item': {'id': 'i1', 'type': 'command_execution',
                                                'aggregated_output': 'a.md', 'exit_code': 0}},
            {'type': 'item.completed', 'item': {'id': 'i2', 'type': 'agent_message', 'text': 'Done.'}},
            {'type': 'turn.completed', 'usage': {}},
        ]  # fmt: skip
        steps = [s for e in stream for s in h.steps(e)]
        self.assertEqual([k for k, _, _ in steps], ['tool_call', 'tool_result', 'model_text'])
        self.assertTrue(h.done(stream[-1]))
        self.assertEqual(h.steps({'type': 'turn.failed', 'error': {'message': 'x'}})[0][0], 'error')

    def test_an_empty_message_is_no_step(self):
        item = {'id': 'i1', 'type': 'agent_message', 'text': ' \n'}
        self.assertEqual(Codex().steps({'type': 'item.completed', 'item': item}), [])

    def test_a_failed_turn_is_one_error_and_retries_are_none(self):
        h, gone = Codex(), 'unexpected status 404 Not Found'
        stream = [
            {'type': 'error', 'message': f'Reconnecting... 1/5 ({gone})'},
            {'type': 'error', 'message': f'Reconnecting... 5/5 ({gone})'},
            {'type': 'error', 'message': gone},
            {'type': 'turn.failed', 'error': {'message': gone}},
        ]
        steps = [s for e in stream for s in h.steps(e)]
        self.assertEqual(steps, [('error', 'codex', {'message': gone})])

    def test_a_failed_file_change_is_an_error(self):
        item = {'id': 'i1', 'type': 'file_change', 'changes': [{'path': 'a.txt', 'kind': 'add'}]}
        for status, error in (('completed', False), ('failed', True)):
            steps = Codex().steps({'type': 'item.completed', 'item': {**item, 'status': status}})
            self.assertEqual(steps[-1][2]['error'], error)

    def test_a_varic_tool_call_is_a_call_named_after_the_tool_and_a_failed_one_an_error(self):
        item = {
            'id': 'm1',
            'type': 'mcp_tool_call',
            'tool': 'slack_react',
            'arguments': {'emoji': 'x'},
        }
        h = Codex()
        self.assertEqual(h.steps({'type': 'item.started', 'item': item}),
                         [('tool_call', 'slack_react', {'id': 'm1', 'args': {'emoji': 'x'}})])  # fmt: skip
        for status, error in (('completed', False), ('failed', True)):
            steps = h.steps({'type': 'item.completed', 'item': {**item, 'status': status}})
            self.assertEqual((steps[0][0], steps[0][2]['id'], steps[0][2]['error']),
                             ('tool_result', 'm1', error))  # fmt: skip

    def test_key_goes_to_auth_json_not_env(self):
        with tempfile.TemporaryDirectory() as home:
            h = Codex(['codex'])
            args, env = h.spawn_args(AGENT, Login('codex', 'openai', {'OPENAI_API_KEY': 'k'}), home)
            self.assertNotIn('OPENAI_API_KEY', env)
            self.assertIn('"k"', (Path(home) / 'codex-home' / 'auth.json').read_text())
            self.assertIn('sandbox_mode="read-only"', args)
            self.assertIn('developer_instructions="Be brief."', args)
            self.assertEqual(h.first_input('hi'), 'hi')
            h.cleanup(home)
            self.assertFalse((Path(home) / 'codex-home' / 'auth.json').exists())

    def test_resume_opens_the_session_and_sends_a_changed_brief_once(self):
        login = Login('codex', 'openai', {'OPENAI_API_KEY': 'k'})
        with tempfile.TemporaryDirectory() as home:
            h = Codex(['codex'])
            args, _ = h.spawn_args(AGENT, login, home, 'th-1')
            self.assertEqual(args[:4], ['codex', 'exec', '--strict-config', 'resume'])
            self.assertEqual(args[-2:], ['th-1', '-'])
            self.assertFalse(any('developer_instructions' in a for a in args))
            self.assertTrue(h.first_input('hi').startswith(f'{BRIEF_NOW}\nBe brief.'))
            h.totals = {'input_tokens': 1}
            h.cleanup(home)
            h.spawn_args(AGENT, login, home, 'th-1')
            self.assertEqual(h.first_input('hi'), 'hi')
            h.spawn_args({**AGENT, 'instructions': 'Be kind.'}, login, home, 'th-1')
            self.assertTrue(h.first_input('hi').endswith('Be kind.\n\n---\n\nhi'))
        fresh = Codex(['codex'])
        fresh.steps({'type': 'thread.started', 'thread_id': 'th-2'})
        self.assertEqual(fresh.session_id, 'th-2')

    def test_a_failed_turn_keeps_no_brief_so_the_retry_sends_it_again(self):
        login = Login('codex', 'openai', {'OPENAI_API_KEY': 'k'})
        with tempfile.TemporaryDirectory() as home:
            h = Codex(['codex'])
            h.spawn_args(AGENT, login, home, 'th-1')
            h.cleanup(home)
            self.assertFalse((Path(home) / 'brief.txt').exists())
            h = Codex(['codex'])
            h.spawn_args(AGENT, login, home, 'th-1')
            self.assertTrue(h.first_input('hi').startswith(BRIEF_NOW))


class PiToolsTests(unittest.TestCase):
    def test_an_agent_with_tools_gets_codemode_and_tool_search_and_nothing_else_loads(self):
        agent = {
            'model': '',
            'instructions': '',
            'effort': '',
            'tools': ['read', 'bash'],
            'workdir': '.',
        }
        login = Login('pi', 'openrouter', {'OPENROUTER_API_KEY': 'k'})
        with tempfile.TemporaryDirectory() as home:
            args, _ = Pi(['pi']).spawn_args(agent, login, home)
            self.assertEqual(args[args.index('--tools') + 1], 'read,bash,codemode,tool_search')
            self.assertIn('-ne', args)
            self.assertEqual([args[i + 1] for i, a in enumerate(args) if a == '-e'],
                             ['builtin:codemode', 'builtin:tool-search'])  # fmt: skip
            bare, _ = Pi(['pi']).spawn_args({**agent, 'tools': []}, login, home)
            self.assertIn('--no-tools', bare)
            self.assertNotIn('builtin:codemode', bare)


class DeadCliTests(unittest.TestCase):
    def test_a_cli_that_dies_says_why(self):
        from agents_core.proc import Proc

        argv = [
            sys.executable,
            '-c',
            'import sys; print("Error: Node 22 or newer", file=sys.stderr); sys.exit(1)',
        ]
        proc = Proc(argv, None, cwd='.')
        self.assertIsNone(proc.events.get(timeout=10))
        self.assertEqual(proc.last_error(), 'Error: Node 22 or newer')
        proc.close()


class ChatGptRenewalTests(unittest.TestCase):
    def test_codex_hands_back_the_sign_in_it_left(self):
        with tempfile.TemporaryDirectory() as home:
            Path(home, 'codex-home').mkdir()
            Path(home, 'codex-home', 'auth.json').write_text('{"tokens": {"refresh_token": "r2"}}')
            h = Codex()
            h.cleanup(home)
            self.assertEqual(h.auth_after, '{"tokens": {"refresh_token": "r2"}}')
            self.assertFalse(Path(home, 'codex-home', 'auth.json').exists())


class ChatGptModelsTests(unittest.TestCase):
    def test_a_chatgpt_sign_in_lists_what_the_plan_offers_codex(self):
        from unittest import mock

        from agents_core import models

        auth = '{"tokens": {"access_token": "at", "account_id": "acct"}}'
        rows = {'models': [{'slug': 'gpt-5.5', 'display_name': 'GPT-5.5'},
                           {'slug': 'codex-auto-review', 'visibility': 'hide'}]}  # fmt: skip
        with mock.patch.object(models, '_get', return_value=rows) as get:
            found = models.fetch(Login('codex', 'openai', files={'auth.json': auth}))
        self.assertEqual(found, [{'id': 'gpt-5.5', 'name': 'GPT-5.5'}])
        self.assertIn('client_version=', get.call_args.args[0])
        self.assertEqual(get.call_args.kwargs['headers']['chatgpt-account-id'], 'acct')


class CodexErrorTests(unittest.TestCase):
    def test_a_server_error_reads_as_its_sentence(self):
        raw = '{"detail":"The \'gpt-5.4-nano\' model is not supported when using Codex with a ChatGPT account."}'
        step = Codex().steps({'type': 'turn.failed', 'error': {'message': raw}})[0]
        self.assertTrue(step[2]['message'].startswith("The 'gpt-5.4-nano' model is not supported"))
        self.assertIn('Pick a model your ChatGPT plan offers', step[2]['message'])
