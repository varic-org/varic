import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agents_core import login as login_mod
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

    def test_off_is_pi_s_level_so_claude_and_codex_are_sent_none(self):
        with tempfile.TemporaryDirectory() as home:
            for effort, flag in (('off', None), ('high', 'high')):
                claude, _ = Claude(['claude']).spawn_args(
                    {**AGENT, 'effort': effort}, Login('claude', 'anthropic', {}), home
                )
                codex, _ = Codex(['codex']).spawn_args(
                    {**AGENT, 'effort': effort}, Login('codex', 'openai', {}), home
                )
                said = ' '.join(claude + codex)
                self.assertEqual('--effort' in said, flag is not None, effort)
                self.assertEqual('model_reasoning_effort' in said, flag is not None, effort)

    def test_an_error_result_reads_as_its_sentence_like_codex_s(self):
        raw = '{"detail":"The model is not available."}'
        result = {'type': 'result', 'is_error': True, 'result': raw}
        self.assertEqual(Claude().steps(result)[0][2]['message'], 'The model is not available.')

    def test_skill_is_a_tool_even_for_an_agent_with_none(self):
        args, _ = Claude(['claude']).spawn_args(
            {**AGENT, 'tools': []}, Login('claude', 'anthropic', {}), 'H'
        )
        self.assertEqual(args[args.index('--tools') + 1], 'Skill')

    def test_a_chat_whose_steps_are_saved_gets_no_git_status(self):
        login = Login('claude', 'anthropic', {})
        _, env = Claude(['claude']).spawn_args({**AGENT, 'steps': True}, login, 'H')
        self.assertEqual(env['CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS'], '1')
        _, plain = Claude(['claude']).spawn_args(AGENT, login, 'H')
        self.assertNotIn('CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS', plain)

    def test_a_chat_whose_steps_are_saved_carries_less_and_trims_early(self):
        login = Login('claude', 'anthropic', {})
        agent = {**AGENT, 'instructions': 'Build it.'}
        args, env = Claude(['claude']).spawn_args({**agent, 'steps': True}, login, 'H')
        self.assertEqual(args[args.index('--system-prompt') + 1], 'Build it.')
        self.assertNotIn('--append-system-prompt', args)
        self.assertNotIn('Skill', args[args.index('--tools') + 1].split(','))
        self.assertEqual(env['CLAUDE_CODE_AUTO_COMPACT_WINDOW'], '100000')
        self.assertEqual(env['BASH_MAX_OUTPUT_LENGTH'], '10000')
        args, env = Claude(['claude']).spawn_args(agent, login, 'H')
        self.assertIn('--append-system-prompt', args)
        self.assertIn('Skill', args[args.index('--tools') + 1].split(','))
        self.assertNotIn('CLAUDE_CODE_AUTO_COMPACT_WINDOW', env)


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

    def test_each_harness_says_how_full_its_context_was_at_its_last_call(self):
        pi = {'type': 'message_end', 'message': {'role': 'assistant', 'usage': {
            'input': 100, 'cacheRead': 900, 'cacheWrite': 0, 'output': 20}}}  # fmt: skip
        self.assertEqual(Pi().context(pi), {'context': 1020})
        reply = {'type': 'assistant', 'message': {'model': 'm', 'content': [], 'usage': {
            'input_tokens': 10, 'cache_read_input_tokens': 900,
            'cache_creation_input_tokens': 90, 'output_tokens': 20}}}  # fmt: skip
        result = {'type': 'result', 'modelUsage': {'m': {'contextWindow': 200000}}}
        self.assertEqual((Claude().context(reply), Claude().context(result)),
                         ({'context': 1020}, {'window': 200000}))  # fmt: skip
        with tempfile.TemporaryDirectory() as home:
            codex = Codex(['codex'])
            codex.spawn_args(AGENT, Login('codex', 'openai', {'OPENAI_API_KEY': 'k'}), home, 't1')
            day = Path(home, 'codex-home', 'sessions', '2026', '11', '15')
            day.mkdir(parents=True)
            count = lambda total: {'type': 'event_msg', 'payload': {'type': 'token_count', 'info': {  # noqa: E731
                'last_token_usage': {'total_tokens': total}, 'model_context_window': 258400}}}  # fmt: skip
            lines = [
                count(900),  # an earlier turn's last call
                {'type': 'event_msg', 'payload': {'type': 'task_started'}},
                count(14784),
                {'type': 'event_msg', 'payload': {'type': 'agent_message'}},
                count(15241),
            ]
            rollout = Path(day, 'rollout-2026-11-15T10-00-00-t1.jsonl')
            rollout.write_text(
                '\n'.join(map(json.dumps, lines)) + '\n{"type": "event_m', encoding='utf-8'
            )
            done = {'type': 'turn.completed', 'usage': {}}
            self.assertEqual(
                codex.context(done), {'context': 15241, 'window': 258400, 'first': 14784}
            )
            self.assertIsNone(codex.context({'type': 'item.completed'}))
            rollout.write_bytes(
                rollout.read_bytes() + '\n{"text": "€'.encode()[:-1]
            )  # mid-character
            self.assertEqual(codex.context(done)['context'], 15241)
            with mock.patch.object(Path, 'read_text', side_effect=PermissionError('locked')):
                self.assertIsNone(codex.context(done))

    def test_a_claude_model_with_no_window_named_does_not_break_the_turn(self):
        result = {'type': 'result', 'modelUsage': {'haiku': {}, 'm': {'contextWindow': 200000}}}
        self.assertEqual(Claude().context(result), {'window': 200000})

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


class PiRulesTests(unittest.TestCase):
    def args(self, instructions):
        agent = {'model': '', 'instructions': instructions, 'effort': '', 'tools': ['read']}
        login = Login('pi', 'openrouter', {'OPENROUTER_API_KEY': 'k'})
        with tempfile.TemporaryDirectory() as home:
            args, _ = Pi(['pi']).spawn_args(agent, login, home)
        return args

    def test_pi_is_told_to_batch_calls_match_the_code_and_leave_the_persons_changes(self):
        for given in ('Be brief.', ''):
            args = self.args(given)
            text = args[args.index('--append-system-prompt') + 1]
            self.assertIn('in parallel', text)
            self.assertIn('style of the surrounding code', text)
            self.assertIn("another person's work", text)

    def test_the_agents_job_opens_the_system_text_not_pis_coding_assistant_line(self):
        # A small model read "You are an expert coding assistant" and asked a quote bot for code.
        args = self.args('## Your job\nWrite a nice quote')
        opening = args[args.index('--system-prompt') + 1]
        self.assertTrue(opening.endswith('## Your job\nWrite a nice quote'), opening)
        self.assertNotIn('coding assistant', opening)
        self.assertNotIn('Write a nice quote', args[args.index('--append-system-prompt') + 1])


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


@unittest.skipUnless(sys.platform == 'win32', 'npm makes .cmd shims on Windows only')
class NpmShimTests(unittest.TestCase):
    def test_an_npm_installed_cli_runs_its_entry_so_cmd_cannot_cut_an_argument_at_a_newline(self):
        from unittest import mock

        from agents_core.harnesses import command

        for name, pkg, bin_ in (('claude', '@anthropic-ai/claude-code', 'cli.js'),
                                ('codex', '@openai/codex', 'bin/codex.js')):  # fmt: skip
            with tempfile.TemporaryDirectory() as npm:
                shim = Path(npm, f'{name}.cmd')
                shim.write_text('@echo off\n')
                Path(npm, 'node_modules', pkg).mkdir(parents=True)
                Path(npm, 'node_modules', pkg, 'package.json').write_text(
                    f'{{"bin": {{"{name}": "{bin_}"}}}}'
                )
                with mock.patch.dict('os.environ', {f'VARIC_{name.upper()}_BIN': str(shim)}):
                    argv = command(name)
            self.assertEqual(Path(argv[-1]), Path(npm, 'node_modules', pkg, bin_), name)
            self.assertIn('node', Path(argv[0]).name.lower(), name)


class RepoInstructionsTests(unittest.TestCase):
    def test_pi_and_codex_read_the_repos_agents_md_and_claude_md_as_claude_does(self):
        with tempfile.TemporaryDirectory() as home:
            pi, _ = Pi(['pi']).spawn_args(AGENT, Login('pi', 'openrouter', {}), home)
            codex, _ = Codex(['codex']).spawn_args(AGENT, Login('codex', 'openai', {}), home)
        self.assertNotIn('-nc', pi)
        self.assertNotIn('project_doc_max_bytes=0', codex)
        self.assertIn('project_doc_fallback_filenames=["CLAUDE.md"]', codex)


class ThinkingTests(unittest.TestCase):
    """A model on the user's own server: Pi sends `--thinking` only to a model it was told thinks."""

    def _models(self, effort):
        login = login_mod.endpoint('http://localhost:11434', '', 'qwen3.5-9b', 'messages')
        with tempfile.TemporaryDirectory() as home:
            args, _ = Pi(['pi']).spawn_args(
                {**AGENT, 'model': 'qwen3.5-9b', 'effort': effort}, login, home
            )
            written = json.loads(Path(home, 'models.json').read_text())
        return args, written['providers']['endpoint']['models']

    def test_a_level_marks_the_model_as_thinking_and_is_sent(self):
        args, models = self._models('off')
        self.assertEqual(models, [{'id': 'qwen3.5-9b', 'reasoning': True}])
        self.assertEqual(args[args.index('--thinking') + 1], 'off')

    def test_no_level_leaves_the_server_to_decide(self):
        args, models = self._models('')
        self.assertEqual(models, [{'id': 'qwen3.5-9b'}])
        self.assertNotIn('--thinking', args)

    def test_pi_and_claude_show_the_thinking_as_a_step(self):
        pi = {
            'type': 'message_end',
            'message': {
                'role': 'assistant',
                'content': [
                    {'type': 'thinking', 'thinking': 'Compare 9.11 and 9.9.'},
                    {'type': 'text', 'text': '9.9'},
                ],
            },
        }
        claude = {
            'type': 'assistant',
            'message': {'content': [{'type': 'thinking', 'thinking': 'Compare.'}]},
        }
        self.assertEqual(
            Pi(['pi']).steps(pi)[0], ('thinking', 'assistant', {'text': 'Compare 9.11 and 9.9.'})
        )
        self.assertEqual(Pi(['pi']).steps(pi)[1][0], 'model_text')
        self.assertEqual(
            Claude(['claude']).steps(claude), [('thinking', 'assistant', {'text': 'Compare.'})]
        )
