"""Setup on a runner that answers one turn per call (codex, Gemini, a server): the conversation is
kept here and handed back each turn, the shell rides every turn as the runtime that owns its
tools, and the session is chosen by the model's own runner.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_runner_session -v
"""

from __future__ import annotations

import types
import unittest
from unittest import mock

from llm_core.catalog import ladder
from llm_core.sources import stdio_proxy
from setup_engine import conversation
from setup_engine.llm import PlannerUnavailable
from setup_engine.runner_session import RunnerSession, commands_so_far
from setup_engine.shell import SetupShell


class _Runner:
    def __init__(self, answers):
        self.answers = list(answers)
        self.turns = []

    def run_turn(self, prompt, system, model, root, cap, cap_message, on_status, on_delta, **kw):
        self.turns.append({'prompt': prompt, 'model': model, 'cap': cap, **kw})
        if on_delta is not None:
            on_delta('thinking aloud')
        return types.SimpleNamespace(text=self.answers.pop(0))


def _session(runner, shell=None, rounds=None):
    return RunnerSession(
        runner_for=lambda model: runner,
        system='SYSTEM',
        model='zz-mid',
        tool_call_cap=60,
        cap_message='stop',
        project_root='/zz/project',
        shell=shell if shell is not None else types.SimpleNamespace(log=[]),
        on_round=rounds.append if rounds is not None else None,
    )


class RunnerSessionTest(unittest.TestCase):
    def test_the_first_turn_is_the_task_as_given_with_the_shell_riding_it(self):
        runner, shell = _Runner(['done']), types.SimpleNamespace(log=[])
        result = _session(runner, shell).say('Set up the project.')
        self.assertEqual(result.text, 'done')
        turn = runner.turns[0]
        self.assertEqual(turn['prompt'], 'Set up the project.')
        self.assertIs(turn['sources'], shell)
        self.assertEqual((turn['model'], turn['cap']), ('zz-mid', 60))

    def test_a_later_turn_is_handed_the_conversation_and_what_was_run(self):
        runner = _Runner(['I built it.', 'It is fixed.', 'ok'])
        shell = types.SimpleNamespace(log=[])
        session = _session(runner, shell)
        session.say('Set up the project.')
        shell.log += [
            {'argv': ['docker', 'compose', 'up', '-d'], 'exit_code': 1},
            {'argv': ['npm', 'run', 'dev'], 'background': 'web'},
            {'argv': ['rm', '-rf', 'zz-data'], 'refused': 'it deletes data'},
        ]
        session.say('The port is taken.')
        session.say('Carry on.', cap=5)
        prompt = runner.turns[2]['prompt']
        for part in (
            'Set up the project.',
            'I built it.',
            'The port is taken.',
            'It is fixed.',
            '`docker compose up -d` -> exit 1',
            "started as service 'web'",
            'refused: it deletes data',
        ):
            self.assertIn(part, prompt)
        self.assertTrue(prompt.rstrip().endswith('Carry on.'))
        self.assertEqual(runner.turns[2]['cap'], 5)

    def test_a_step_up_keeps_the_conversation_and_changes_only_the_model(self):
        runner = _Runner(['a', 'b'])
        session = _session(runner)
        session.say('Set up the project.')
        session.set_model('zz-best')
        session.say('Carry on.')
        self.assertEqual([t['model'] for t in runner.turns], ['zz-mid', 'zz-best'])
        self.assertIn('Set up the project.', runner.turns[1]['prompt'])

    def test_what_the_model_says_between_commands_reaches_the_page(self):
        rounds = []
        _session(_Runner(['done']), rounds=rounds).say('go')
        self.assertEqual(rounds, ['thinking aloud'])

    def test_a_closed_or_killed_session_says_no_more(self):
        for end in ('close', 'kill'):
            session = _session(_Runner(['x']))
            getattr(session, end)()
            session.interrupt()  # never raises, whatever state it is in
            with self.subTest(end=end), self.assertRaises(RuntimeError):
                session.say('go')

    def test_a_small_window_is_handed_only_the_history_it_can_hold(self):
        def handed(window):
            runner = _Runner(['first'] + ['x' * 5_000] * 12 + ['last'])
            session = RunnerSession(
                runner_for=lambda model: runner,
                system='SYSTEM',
                model='endpoint/zz',
                tool_call_cap=60,
                cap_message='stop',
                project_root='/zz/project',
                shell=types.SimpleNamespace(log=[]),
                window=window,
            )
            for i in range(14):
                session.say(f'message {i}')
            return runner.turns[-1]['prompt'].split('## Since then')[-1]

        small, unknown = handed(8_192), handed(None)
        self.assertLessEqual(len(small), 8_192 // 2 * 4)
        self.assertGreater(len(unknown), 30_000)
        self.assertLessEqual(len(unknown), 40_000 + 1_000)

    def test_the_record_of_commands_is_bounded(self):
        log = [{'argv': ['echo', str(i)], 'exit_code': 0} for i in range(500)]
        self.assertEqual(len(commands_so_far(log).splitlines()), 60)


class WhichSessionTest(unittest.TestCase):
    """The session is the one the model's own runner needs, for every provider."""

    def _open(self, model, **kw):
        return conversation.open_session(
            model=model,
            project_root='/zz/project',
            oauth_token='',
            shell=types.SimpleNamespace(log=[]),
            on_status=None,
            on_round=None,
            on_tool=None,
            **kw,
        )

    def test_openai_gets_a_runner_session_on_the_projects_own_key(self):
        model = ladder.ladder('setup', ['openai'])[0]
        with mock.patch('llm_core.harnesses.claude.select.get_runner') as get_runner:
            session = self._open(model, provider_keys={'openai': 'zz-key'})
            self.assertIsInstance(session, RunnerSession)
            session._runner_for(model)
        self.assertEqual(get_runner.call_args.kwargs['project'].provider_keys, {'openai': 'zz-key'})

    def test_gemini_gets_varics_own_loop_on_the_projects_own_key(self):
        model = ladder.ladder('setup', ['google'])[0]
        session = self._open(model, provider_keys={'google': 'zz-key', 'openai': 'zz-other'})
        self.assertIsInstance(session, RunnerSession)
        runner = session._runner_for(model)
        self.assertEqual((runner.provider, runner.key), ('google', 'zz-key'))

    def test_a_model_on_the_projects_own_server_gets_varics_own_loop(self):
        server = {'base_url': 'http://127.0.0.1:11434', 'token': 'zz-own'}
        session = self._open('endpoint/zz-local-model', endpoint={**server, 'window': 8192})
        self.assertIsInstance(session, RunnerSession)
        runner = session._runner_for('endpoint/zz-local-model')
        self.assertEqual(runner.endpoint['base_url'], server['base_url'])
        self.assertEqual(session._history, 8192 // 2 * 4)

    def test_no_model_is_said_plainly_never_claude(self):
        with self.assertRaises(PlannerUnavailable) as caught:
            self._open('')
        self.assertIn('No AI chosen for this project', str(caught.exception))

    def test_setups_shell_says_it_owns_its_tools(self):
        self.assertTrue(stdio_proxy.owns_its_tools(SetupShell))


if __name__ == '__main__':
    unittest.main()
