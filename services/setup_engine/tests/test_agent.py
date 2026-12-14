"""The setup agent's shell is gated by Varic, and its answer is judged by Varic.

Nothing here calls a model. The runtime under test is the wall the agent runs behind: what it
refuses, what it writes, and how it reads the agent's final answer. The model itself is
exercised in `e2e_setup_capture.py --agent` (R1), whose result is never quoted from here.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_agent -v
"""

from __future__ import annotations

import os
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

from setup_core import predicates
from setup_engine import agent as setup_agent
from setup_engine import cage as setup_cage
from setup_engine import conversation
from setup_engine import shell as setup_shell
from setup_engine.home_harness import isolate_home


def _git_repo(root: str, tracked: dict) -> None:
    subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
    subprocess.run(['git', 'config', 'user.email', 'octocat@example.test'], cwd=root, check=True)
    subprocess.run(['git', 'config', 'user.name', 'octocat'], cwd=root, check=True)
    for rel, body in tracked.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(body)
    subprocess.run(['git', 'add', '-A'], cwd=root, check=True)
    subprocess.run(['git', 'commit', '-q', '-m', 'seed'], cwd=root, check=True)


class ShellIsGatedTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_a_read_only_command_runs(self):
        with tempfile.TemporaryDirectory() as root:
            shell = setup_shell.SetupShell(root)
            text, is_error = shell.call('run', {'argv': ['ls']})
            self.assertFalse(is_error)
            self.assertTrue(text.startswith('exit 0'))

    def test_a_failed_command_says_its_exit_code(self):
        with tempfile.TemporaryDirectory() as root:
            events = []
            shell = setup_shell.SetupShell(root, on_event=events.append)
            shell.call('run', {'argv': ['ls', 'no-such-file']})
            done = [e for e in events if e['event'] == 'step_finished']
            self.assertEqual(done[-1]['state'], 'failed')
            self.assertIsInstance(done[-1]['exit_code'], int)
            self.assertNotEqual(done[-1]['exit_code'], 0)

    def test_a_command_the_stop_cut_short_is_stopped_not_failed(self):
        with tempfile.TemporaryDirectory() as root:
            events = []
            cancel = threading.Event()
            shell = setup_shell.SetupShell(root, on_event=events.append, cancel=cancel)
            threading.Timer(0.5, cancel.set).start()
            shell.call('run', {'argv': ['sleep', '20']})
            done = [e for e in events if e['event'] == 'step_finished']
            self.assertEqual(done[-1]['state'], 'stopped')
            self.assertNotIn('exit_code', done[-1])

    def test_privilege_escalation_is_refused_and_never_asked(self):
        with tempfile.TemporaryDirectory() as root:
            asked = []
            shell = setup_shell.SetupShell(root, consent=lambda *a: asked.append(a) or True)
            text, is_error = shell.call('run', {'argv': ['sudo', 'ls']})
            self.assertTrue(is_error)
            self.assertIn('will not ask', text)
            self.assertEqual(asked, [])

    def test_an_ask_verdict_is_refused_when_nobody_answers(self):
        with tempfile.TemporaryDirectory() as root:
            shell = setup_shell.SetupShell(root, consent=None)
            text, is_error = shell.call('run', {'argv': ['bash', '-c', 'echo hi']})
            self.assertTrue(is_error)
            self.assertIn('there is none', text)
            self.assertEqual(shell.log[-1]['verdict'], 'ask')

    def test_an_ask_verdict_runs_when_the_person_says_yes(self):
        with tempfile.TemporaryDirectory() as root:
            shell = setup_shell.SetupShell(root, consent=lambda argv, v, r: True)
            text, is_error = shell.call('run', {'argv': ['bash', '-c', 'echo hi']})
            self.assertFalse(is_error)
            self.assertIn('hi', text)

    def test_cwd_cannot_leave_the_project_folder(self):
        with tempfile.TemporaryDirectory() as root:
            shell = setup_shell.SetupShell(root)
            text, is_error = shell.call('run', {'argv': ['ls'], 'cwd': '../..'})
            self.assertTrue(is_error)
            self.assertIn('outside the project folder', text)

    def test_the_call_cap_withdraws_every_tool(self):
        with tempfile.TemporaryDirectory() as root:
            shell = setup_shell.SetupShell(root)
            shell.call_cap = 1
            shell.call('run', {'argv': ['false']})
            text, is_error = shell.call('run', {'argv': ['ls']})
            self.assertTrue(is_error)
            self.assertIn('withdrawn', text)
            self.assertEqual(shell.tools(), [])

    def test_waiting_and_looking_do_not_use_up_the_messages_calls(self):
        with tempfile.TemporaryDirectory() as root:
            shell = setup_shell.SetupShell(root)
            shell.call_cap = 1
            for _ in range(3):
                _text, is_error = shell.call('run', {'argv': ['sleep', '0']})
                self.assertFalse(is_error)
            # The conversation's own limit still counts every one of them.
            self.assertEqual((shell._calls, shell._total), (0, 3))
            shell.call('run', {'argv': ['false']})
            text, is_error = shell.call('run', {'argv': ['ls']})
            self.assertTrue(is_error)
            self.assertIn('withdrawn', text)

    def test_a_background_service_is_stopped_on_close(self):
        with tempfile.TemporaryDirectory() as root:
            shell = setup_shell.SetupShell(root)
            text, is_error = shell.call(
                'run', {'argv': ['sleep', '30'], 'background': True, 'name': 'slow'}
            )
            self.assertFalse(is_error)
            self.assertIn("service 'slow'", text)
            started = shell._services['slow']
            self.assertTrue(started.alive())
            shell.close()
            started.proc.wait(timeout=5)
            self.assertFalse(started.alive())


class ShellStopsWhenCancelledTest(unittest.TestCase):
    """The cooperative checkpoint: a command is the unit of work, so between two of them is
    where a cancelled run stops. Nothing already running is killed mid-flight."""

    def setUp(self):
        isolate_home(self)

    def _shell(self, root, cancel):
        return setup_shell.SetupShell(root, cancel=cancel, consent=lambda *a: True)

    def test_a_command_is_refused_once_stop_has_been_pressed(self):
        with tempfile.TemporaryDirectory() as root:
            cancel = threading.Event()
            shell = self._shell(root, cancel)
            cancel.set()
            text, is_error = shell.call('run', {'argv': ['ls']})
            self.assertTrue(is_error)
            # NOT "closed the page": leaving the page leaves the run going now, and this
            # flag is set by one thing only. The model is told the truth about why its
            # tools went away, or it winds up for the wrong reason.
            self.assertIn('Stop was pressed', text)
            self.assertEqual(shell.log, [], 'a refused-for-cancel command never ran')

    def test_the_runner_is_told_before_it_dispatches_anything(self):
        # `withdrawn` is the hook agent_sdk consults in its permission callback, so the
        # denial happens before the tool call rather than inside it.
        with tempfile.TemporaryDirectory() as root:
            cancel = threading.Event()
            shell = self._shell(root, cancel)
            self.assertEqual(shell.withdrawn('run'), '')
            cancel.set()
            self.assertIn('Stop was pressed', shell.withdrawn('run'))

    def test_work_before_the_cancel_is_untouched(self):
        with tempfile.TemporaryDirectory() as root:
            cancel = threading.Event()
            shell = self._shell(root, cancel)
            shell.call('run', {'argv': ['ls']})
            cancel.set()
            shell.call('run', {'argv': ['ls']})
            self.assertEqual(len(shell.log), 1)


def _closed_port() -> int:
    """A port nothing is listening on, so `http_ok` fails and the judge wants to wait."""
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class StoppedRunSpendsNothingTest(unittest.TestCase):
    """Stop is checked where the SPEND is, not only between shell commands.

    Two holes, one shape. The entry to the capture had no checkpoint at all, so a run that
    was already stopped still made a worktree and still took the first model turn -- the
    biggest single spend in the whole run. And the judge's wait sat BEFORE the `stopping`
    guard, so a stopped run entered a full sixty-second "waiting for the app to come up"
    for an app whose shell has been refusing every command since the flag was set.
    """

    def setUp(self):
        isolate_home(self)

    def test_a_run_stopped_before_it_started_makes_no_worktree_and_takes_no_turn(self):
        cancel = threading.Event()
        cancel.set()
        with (
            mock.patch.object(
                setup_agent, '_Workspace', side_effect=AssertionError('a worktree was made')
            ),
            mock.patch.object(setup_agent, 'setup_model', return_value='model-x'),
        ):
            conv = conversation.Conversation('/tmp', cancel=cancel)
            out = conv.run()
        # Nothing judged, and it ended as the stop it is: `run_capture` says the stop sentence.
        self.assertIsNone(out)
        self.assertEqual(conv.state, conversation.STOPPED)

    def test_a_stopped_run_asks_whether_the_app_is_up_it_does_not_wait_for_it(self):
        repo = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(repo, ignore_errors=True))
        with open(os.path.join(repo, 'package.json'), 'w', encoding='utf-8') as fh:
            fh.write('{}')
        cancel = threading.Event()
        answer = (
            '# How to run\n\n```setup-result\n'
            '{"end_check": [{"kind": "http_ok", "url": "http://127.0.0.1:%d/", "contains": "it works"}]}\n```'
            % _closed_port()
        )

        class _Session:
            def say(self, prompt, cap=None):  # noqa: ARG002
                # The press lands while the model turn is in flight -- which is the ONLY way
                # it can land, since the shell refuses every command after it.
                cancel.set()
                return mock.Mock(text=answer)

            def interrupt(self):
                pass

            def close(self):
                pass

        # Shortened from sixty so the unfixed failure costs three seconds instead of a
        # minute. The point is the same either way: a stopped run entered the wait at all.
        with (
            mock.patch.object(predicates, 'WAIT_FOR_SERVICE_S', 3.0),
            mock.patch.object(setup_agent, 'setup_model', return_value='model-x'),
            mock.patch.object(conversation, 'open_session', return_value=_Session()),
        ):
            started = time.monotonic()
            out = conversation.Conversation(repo, cancel=cancel).run()
            elapsed = time.monotonic() - started

        self.assertFalse(out['verified'])
        self.assertLess(
            elapsed,
            1.5,
            f'a stopped run waited {elapsed:.1f}s for an app nothing is left to start',
        )


class WriteFileTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_an_untracked_file_can_be_written(self):
        with tempfile.TemporaryDirectory() as root:
            _git_repo(root, {'README.md': 'hi'})
            shell = setup_shell.SetupShell(root)
            text, is_error = shell.call('write_file', {'path': '.env', 'content': 'A=1\n'})
            self.assertFalse(is_error)
            with open(os.path.join(root, '.env')) as fh:
                self.assertEqual(fh.read(), 'A=1\n')

    def test_a_tracked_file_is_refused(self):
        # Setup never edits source to get past an error -- and this is enforced by the
        # runtime, not by asking the model nicely.
        with tempfile.TemporaryDirectory() as root:
            _git_repo(root, {'package.json': '{}'})
            seen = []
            shell = setup_shell.SetupShell(root, on_event=seen.append)
            text, is_error = shell.call('write_file', {'path': 'package.json', 'content': 'x'})
            self.assertTrue(is_error)
            self.assertIn('tracks it', text)
            with open(os.path.join(root, 'package.json')) as fh:
                self.assertEqual(fh.read(), '{}')
            # F8: the person sees the refusal as a row, not only the agent.
            self.assertEqual([e['id'] for e in seen if e['event'] == 'step_refused'],
                             ['write package.json'])  # fmt: skip

    def test_a_path_outside_the_folder_is_refused(self):
        with tempfile.TemporaryDirectory() as root:
            shell = setup_shell.SetupShell(root)
            text, is_error = shell.call('write_file', {'path': '../escape', 'content': 'x'})
            self.assertTrue(is_error)
            self.assertFalse(os.path.exists(os.path.join(root, '..', 'escape')))


class ParseResultTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    _GOOD = (
        'Perfect! Now I will write the runbook.\n\n# Runbook\n\nsteps\n\n'
        '```setup-result\n{"app_url": "http://localhost:3000", "end_check": '
        '[{"kind": "http_ok", "url": "http://localhost:3000/", "status": 200, '
        '"contains": "<title>"}]}\n```\n'
    )

    def test_narration_before_the_heading_is_cut(self):
        runbook, result, problems = setup_agent.parse_result(self._GOOD)
        self.assertEqual(problems, [])
        self.assertTrue(runbook.startswith('# Runbook'))
        self.assertNotIn('Perfect!', runbook)
        self.assertEqual(result['app_url'], 'http://localhost:3000')

    def test_a_missing_result_block_is_a_problem_not_a_crash(self):
        runbook, result, problems = setup_agent.parse_result('# Runbook\nno block')
        self.assertEqual(result, {})
        self.assertTrue(any('setup-result' in p for p in problems))

    def test_an_exit_zero_end_check_is_refused(self):
        text = self._GOOD.replace(
            '{"kind": "http_ok", "url": "http://localhost:3000/", "status": 200, '
            '"contains": "<title>"}',
            '{"kind": "exit_zero", "argv": ["true"]}',
        )
        _, _, problems = setup_agent.parse_result(text)
        self.assertTrue(any('exit_zero' in p for p in problems), problems)

    def test_invented_must_be_a_list(self):
        text = self._GOOD.replace('"end_check"', '"invented": "API_URL", "end_check"')
        _, _, problems = setup_agent.parse_result(text)
        self.assertTrue(any('invented' in p for p in problems))


class WeakCheckTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_a_liveness_only_check_is_named_as_such(self):
        note = setup_agent.weak_check(
            [{'kind': 'http_ok', 'url': 'http://localhost:3000/healthcheck'}]
        )
        self.assertIn('liveness', note)

    def test_a_real_route_is_not_weak(self):
        note = setup_agent.weak_check(
            [
                {'kind': 'http_ok', 'url': 'http://localhost:3000/healthcheck'},
                {'kind': 'http_ok', 'url': 'http://localhost:3000/login'},
            ]
        )
        self.assertEqual(note, '')

    def test_no_check_at_all_is_not_a_weak_check(self):
        # Run 3: a blocked verdict (no end check) was captioned "nothing in this check asks
        # the app for anything" -- about a check that did not exist.
        self.assertEqual(setup_agent.weak_check([]), '')

    def test_a_file_only_check_is_still_named(self):
        self.assertIn('nothing in this check', setup_agent.weak_check([{'kind': 'file_exists'}]))


if __name__ == '__main__':
    unittest.main()


class JudgeTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_a_blocked_answer_is_never_indexed_for_an_end_check(self):
        # This crashed a live run: the first repo to legitimately say "you need Node 22 first"
        # took the whole capture down with a KeyError.
        passed, details = setup_agent._judge(
            {'blocked_by': 'needs Node 22'}, [], '/tmp', lambda _ev: None
        )
        self.assertFalse(passed)
        self.assertEqual(details, [])

    def test_problems_short_circuit_the_judge(self):
        passed, details = setup_agent._judge({}, ['bad'], '/tmp', lambda _ev: None)
        self.assertFalse(passed)
        self.assertEqual(details, [])


class InventedShapeTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_a_plain_string_still_counts_as_invented(self):
        # Discarding these silently turned a PARTIAL run into a verified one — the exact
        # inversion R384 exists to prevent.
        text = (
            '# Runbook\n\n```setup-result\n'
            '{"invented": ["API_URL"], "end_check": '
            '[{"kind": "http_ok", "url": "http://localhost:3000/", "contains": "x"}]}\n```\n'
        )
        _runbook, result, problems = setup_agent.parse_result(text)
        self.assertEqual(problems, [])
        self.assertEqual(result['invented'], ['API_URL'])


class CageVerdictTest(unittest.TestCase):
    """On the cage plane a file or a port answers about the WRONG machine."""

    def setUp(self):
        isolate_home(self)

    def _res(self, kind):
        return {'end_check': [{'kind': kind, 'path': 'x', 'argv': ['true'], 'port': 3000}]}

    def test_a_machine_bound_check_is_refused_rather_than_measured_on_the_host(self):
        with mock.patch.dict(os.environ, {setup_cage.ENABLED_ENV: '1'}):
            machine = setup_cage.CageMachine('/tmp/checkout', image='node:22', name='t')
        # `cmd_exit_zero` is asked inside the container instead (test_cage_end_check).
        for kind in ('file_exists', 'port_listening', 'port_free'):
            passed, details = setup_agent._judge(
                self._res(kind), [], '/tmp', lambda _ev: None, machine
            )
            self.assertFalse(passed, kind)
            # Assert on what the refusal ACTUALLY says. This line previously appended the
            # phrase it then searched for, so it could never fail -- a test that is not a
            # guard, which is the failure this whole module exists to avoid.
            self.assertIn(kind, details[0]['detail'])
            self.assertIn('will not answer it from the host', details[0]['detail'])

    def test_the_same_check_is_fine_on_a_laptop(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, 'x'), 'w').close()
            passed, _ = setup_agent._judge(
                {'end_check': [{'kind': 'file_exists', 'path': 'x'}]}, [], d, lambda _ev: None
            )
            self.assertTrue(passed)


class InventedNormalisingTest(unittest.TestCase):
    """The surface a person reads to decide whether to trust a run. It must not invent rows."""

    def setUp(self):
        isolate_home(self)

    def test_a_bare_string_is_one_value_not_seven_characters(self):
        self.assertEqual(
            setup_agent._normalise_invented('API_KEY'),
            [{'name': 'API_KEY', 'why': ''}],
        )

    def test_a_list_of_strings_is_kept(self):
        self.assertEqual(
            setup_agent._normalise_invented(['API_URL', 'DB_URL']),
            [{'name': 'API_URL', 'why': ''}, {'name': 'DB_URL', 'why': ''}],
        )

    def test_dicts_pass_through_untouched(self):
        rows = [{'name': 'API_KEY', 'why': 'the repo never declared one'}]
        self.assertEqual(setup_agent._normalise_invented(rows), rows)

    def test_nothing_invented_is_an_empty_list_not_a_crash(self):
        for empty in (None, [], '', '   ', 0, {'name': 'x'}):
            self.assertEqual(setup_agent._normalise_invented(empty), [], repr(empty))
