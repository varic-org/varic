"""What a person's Stop and a person's "no" actually hold against.

Three rules the real box broke (2026-09-27, e2e h3b/h5):

- A command the agent was refused must not run by another road. Refused `node -e`, it wrote
  `seed.js` and ran that; a script THIS run wrote is a program varic never read, so it asks
  exactly as `-e` does -- and the person's yes to that command lets it run.
- Stop ends the model turn at once, instead of waiting out a runbook nobody asked for.
- A yes re-runs setup, and the new run is TOLD which commands the person allowed.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_stop_and_consent -v
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import threading
import time
import unittest

from setup_engine import container
from setup_engine import shell as setup_shell
from setup_engine.agent_prompt import task_prompt
from setup_engine.home_harness import isolate_home
from setup_engine.inbox import Inbox


def _repo(root: str, tracked: dict) -> None:
    subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
    for rel, body in tracked.items():
        with open(os.path.join(root, rel), 'w', encoding='utf-8') as fh:
            fh.write(body)
    subprocess.run(['git', 'add', '-A'], cwd=root, check=True)
    subprocess.run(
        ['git', '-c', 'user.email=o@x.test', '-c', 'user.name=o', 'commit', '-q', '-m', 's'],
        cwd=root,
        check=True,
    )


def _seed(root):
    """A script this run made -- by a command: `write_file` refuses new code (R743)."""
    with open(os.path.join(root, 'seed.py'), 'w', encoding='utf-8') as fh:
        fh.write('open("seeded.txt","w")')


class AFreshlyWrittenScriptAsksLikeDashE(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_running_a_script_this_run_wrote_is_asked_and_refused_without_a_yes(self):
        asked = []
        with tempfile.TemporaryDirectory() as root:
            shell = setup_shell.SetupShell(root, consent=lambda a, v, r: asked.append(a) or False)
            _seed(root)
            text, is_error = shell.call('run', {'argv': ['python3', 'seed.py']})
            self.assertTrue(is_error)
            self.assertIn('there is none', text)
            self.assertEqual(asked, [['python3', 'seed.py']])
            self.assertFalse(os.path.exists(os.path.join(root, 'seeded.txt')))
            self.assertEqual(shell.log[-1]['verdict'], 'ask')

    def test_the_persons_yes_to_that_exact_command_runs_it(self):
        with tempfile.TemporaryDirectory() as root:
            inbox = Inbox(approved=['python3 ./seed.py'])
            shell = setup_shell.SetupShell(root, consent=inbox.consent)
            _seed(root)
            _text, is_error = shell.call('run', {'argv': ['python3', './seed.py']})
            self.assertFalse(is_error)
            self.assertTrue(os.path.exists(os.path.join(root, 'seeded.txt')))

    def test_the_projects_own_script_runs_without_asking(self):
        with tempfile.TemporaryDirectory() as root:
            _repo(root, {'tool.py': 'print("ok")'})
            shell = setup_shell.SetupShell(root, consent=lambda *a: self.fail('asked'))
            text, is_error = shell.call('run', {'argv': ['python3', 'tool.py']})
            self.assertFalse(is_error, text)

    def test_a_refusal_is_its_own_row_not_merged_into_one(self):
        events = []
        with tempfile.TemporaryDirectory() as root:
            shell = setup_shell.SetupShell(root, on_event=events.append)
            shell.call('run', {'argv': ['sudo', 'ls']})
            shell.call('run', {'argv': ['sudo', 'id']})
        ids = [e['id'] for e in events if e['event'] == 'step_refused']
        self.assertEqual(ids, ['sudo ls', 'sudo id'])


class InADisposableSandboxTheScriptRuns(unittest.TestCase):
    """A guarded cage is thrown away, so a script the run wrote is just another command there."""

    def setUp(self):
        isolate_home(self)

    def test_a_script_this_run_wrote_runs_without_asking(self):
        from setup_engine.local import LocalMachine

        class _Throwaway(LocalMachine):
            disposable = True
            guarded = True

        with tempfile.TemporaryDirectory() as root:
            shell = setup_shell.SetupShell(
                machine=_Throwaway(root), consent=lambda *a: self.fail('asked')
            )
            _seed(root)
            text, is_error = shell.call('run', {'argv': ['python3', 'seed.py']})
            self.assertFalse(is_error, text)
            self.assertTrue(os.path.exists(os.path.join(root, 'seeded.txt')))
            text, is_error = shell.call('run', {'argv': ['sudo', 'id']})
            self.assertIn('will not ask', text)


class StopLetsGoOfTheModelTurn(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_a_stop_returns_at_once_and_says_nothing(self):
        cancel = threading.Event()
        release = threading.Event()
        threading.Timer(0.1, cancel.set).start()
        started = time.monotonic()
        out = setup_shell.until_cancelled(cancel, lambda: release.wait(30) or 'late')
        release.set()
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(out.text, '')

    def test_without_a_stop_the_turn_is_the_answer(self):
        self.assertEqual(setup_shell.until_cancelled(threading.Event(), lambda: 'done'), 'done')
        with self.assertRaises(ValueError):
            setup_shell.until_cancelled(
                threading.Event(), lambda: (_ for _ in ()).throw(ValueError())
            )


class AYesIsNamedToTheAgent(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_the_approved_commands_and_the_note_are_both_in_the_prompt(self):
        prompt = task_prompt(
            '/work/app', contained=True, note='use port 5174', approved=['node -e x', ' ']
        )
        self.assertIn('use port 5174', prompt)
        self.assertIn('- `node -e x`', prompt)
        self.assertIn('the answer was', prompt)

    def test_no_yes_no_paragraph(self):
        self.assertNotIn('said yes', task_prompt('/r', contained=False))


class StopEndsTheCommandInTheCage(unittest.TestCase):
    """Structural here; `scratchpad/a3proof`-style real proof runs it against docker."""

    def setUp(self):
        isolate_home(self)

    def test_the_kill_targets_one_marked_command_and_carries_no_mark_itself(self):
        argv = container.kill_argv('docker', 'varic-setup-1-2', 'abc123')
        self.assertEqual(argv[:4], ['docker', 'exec', 'varic-setup-1-2', 'sh'])
        self.assertEqual(argv[-1], 'abc123')
        self.assertNotIn('--env', argv)
        self.assertIn('VARIC_FG=$1', container.KILL_SH)


if __name__ == '__main__':
    unittest.main()
