"""Setup never changes the project's code: a command that changes a tracked file is noticed,
told to the agent, and put back -- unless the person said yes to that very command.

Found live (2026-09-28): an install that ignored the lockfile and then `npm install
@clerk/nextjs@latest` rewrote package.json, and the run blamed the project's code for the
incompatibility it had just made.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_tracked_drift -v
"""

from __future__ import annotations

import os
import tempfile
import time
import unittest

from setup_engine import shell as setup_shell
from setup_engine import tracked_guard
from setup_engine.home_harness import isolate_home
from setup_engine.tests.test_agent import _git_repo


def _read(root, rel):
    with open(os.path.join(root, rel), encoding='utf-8') as fh:
        return fh.read()


class TrackedDriftTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.root = self._dir.name
        _git_repo(self.root, {'package.json': '{"v": 1}\n', 'bumped.json': '{"v": 2}\n'})
        self.events: list = []

    def _shell(self, consent=None):
        return setup_shell.SetupShell(self.root, on_event=self.events.append, consent=consent)

    def test_a_command_that_changes_a_tracked_file_is_put_back_and_the_agent_told(self):
        shell = self._shell()
        text, _ = shell.call('run', {'argv': ['cp', 'bumped.json', 'package.json']})
        self.assertEqual(_read(self.root, 'package.json'), '{"v": 1}\n')
        self.assertIn('package.json', text)
        self.assertIn("must not change the project's code", text)
        notes = [e for e in self.events if e['event'] == 'step_finished' and e.get('why')]
        self.assertEqual(len(notes), 1, self.events)
        self.assertIn('package.json', notes[0]['why'])
        self.assertEqual(shell.log[-1]['changed_tracked'], ['package.json'])

    def test_a_deleted_tracked_file_comes_back(self):
        shell = self._shell()
        shell.call('run', {'argv': ['mv', 'package.json', 'moved.json']})
        self.assertEqual(_read(self.root, 'package.json'), '{"v": 1}\n')

    def test_a_command_that_changes_nothing_tracked_says_nothing(self):
        shell = self._shell()
        text, _ = shell.call('run', {'argv': ['cp', 'bumped.json', 'copy.json']})
        self.assertNotIn('put back', text)
        self.assertFalse([e for e in self.events if e.get('why')])

    def test_touching_a_file_without_changing_it_is_not_a_change(self):
        shell = self._shell()
        text, _ = shell.call('run', {'argv': ['touch', 'package.json']})
        self.assertNotIn('put back', text)

    def test_a_change_the_person_said_yes_to_stays(self):
        shell = self._shell(consent=lambda argv, verdict, reason: True)
        text, _ = shell.call('run', {'argv': ['bash', '-c', 'cp bumped.json package.json']})
        self.assertEqual(_read(self.root, 'package.json'), '{"v": 2}\n')
        self.assertIn('package.json', text)
        # And a later command does not undo what the person allowed.
        shell.call('run', {'argv': ['ls']})
        self.assertEqual(_read(self.root, 'package.json'), '{"v": 2}\n')

    def test_a_folder_that_is_not_a_repository_is_left_alone(self):
        with tempfile.TemporaryDirectory() as plain:
            with open(os.path.join(plain, 'a.txt'), 'w') as fh:
                fh.write('x')
            shell = setup_shell.SetupShell(plain)
            text, is_error = shell.call('run', {'argv': ['cp', 'a.txt', 'b.txt']})
            self.assertFalse(is_error, text)


class RacyStampTest(unittest.TestCase):
    """A same-size rewrite inside the clock tick the snapshot saw leaves (size, mtime, mode)
    equal. Found on a kernel-5.15 arm64 CI box: the drift test above failed 2 runs in 6."""

    def setUp(self):
        isolate_home(self)
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.root = self._dir.name
        _git_repo(self.root, {'package.json': '{"v": 1}\n'})
        self.path = os.path.join(self.root, 'package.json')

    def _stamp_now(self) -> int:
        now = time.time_ns()
        os.utime(self.path, ns=(now, now))
        return now

    def test_a_file_written_just_before_the_snapshot_is_waited_out(self):
        written = self._stamp_now()
        tracked_guard.TrackedGuard(self.root)
        self.assertGreaterEqual(time.time_ns(), written + tracked_guard.COARSE_TICK_NS)

    def test_a_put_back_file_is_waited_out_too(self):
        guard = tracked_guard.TrackedGuard(self.root)
        with open(self.path, 'w', encoding='utf-8') as fh:
            fh.write('{"v": 2}\n')
        self.assertEqual(guard.changed(), ['package.json'])
        guard.restore(['package.json'])
        restored = os.stat(self.path).st_mtime_ns
        self.assertGreaterEqual(time.time_ns(), restored + tracked_guard.COARSE_TICK_NS)

    def test_a_future_mtime_does_not_stall_the_snapshot(self):
        now = time.time_ns() + 3600 * 10**9
        os.utime(self.path, ns=(now, now))
        started = time.monotonic()
        tracked_guard.TrackedGuard(self.root)
        self.assertLess(time.monotonic() - started, 1.0)


if __name__ == '__main__':
    unittest.main()
