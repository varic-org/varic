"""The desktop app's children die with it.

Run 4: killing `npm run dev`, its node wrapper and Electron together left the orchestrator and
five runners reparented to launchd, still listening 25 s later. Every child the desktop starts
runs under a tether (`runner.tether`; the orchestrator keeps its own copy), which ends it
when the pipe to its parent closes.

Run: PYTHONPATH=services python -m unittest runner.tests.test_tether -v
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import unittest
from unittest import mock

from runner import tether

_SERVICES = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _child(*module):
    return subprocess.Popen(
        [
            sys.executable,
            '-m',
            *(module or ('runner.tether', 'http.server', '0', '-b', '127.0.0.1')),
        ],
        cwd=_SERVICES,
        env={**os.environ, 'PYTHONPATH': _SERVICES},
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


class TetherTest(unittest.TestCase):
    def test_the_child_runs_while_its_parent_holds_the_pipe(self):
        proc = _child()
        self.addCleanup(proc.kill)
        time.sleep(1.5)
        self.assertIsNone(proc.poll())

    def test_the_child_ends_when_its_parent_is_gone(self):
        proc = _child()
        self.addCleanup(proc.kill)
        time.sleep(1.0)
        proc.stdin.close()  # what the parent's death does to the pipe
        self.assertIsNotNone(proc.wait(timeout=5))

    def test_a_child_that_ends_by_itself_leaves_with_its_own_exit_status(self):
        # The parent still holds the pipe. gunicorn's master reads a worker's status to tell
        # "failed to boot" from "exited"; an abort at interpreter shutdown is neither.
        for module in (('timeit', '-n', '1', 'pass'), ('json.tool', '/no/such/file')):
            with self.subTest(module=module):
                bare = _child(*module)
                self.addCleanup(bare.kill)
                tethered = _child('runner.tether', *module)
                self.addCleanup(tethered.kill)
                self.assertEqual(tethered.wait(timeout=10), bare.wait(timeout=10))
        self.assertNotEqual(bare.returncode, 0)


class OnWindowsTest(unittest.TestCase):
    def test_the_parent_gone_ends_the_whole_tree_not_this_process_alone(self):
        # A kill on Windows ends one process and runs no handler; its children live on.
        with (
            mock.patch.object(tether, 'WINDOWS', True),
            mock.patch.object(tether.subprocess, 'run') as run,
            mock.patch.object(tether.os, 'kill') as kill,
            mock.patch.object(tether.os, '_exit', side_effect=SystemExit) as leave,
        ):
            with self.assertRaises(SystemExit):
                tether._end()
        self.assertEqual(run.call_args.args[0], ['taskkill', '/F', '/T', '/PID', str(os.getpid())])
        kill.assert_not_called()
        leave.assert_called_once_with(1)


if __name__ == '__main__':
    unittest.main()
