"""Stopping the runner stops the work it started.

A runner stopped mid-ticket (app quit, restart, project delete, the app dying) used to leave
the model CLI -- and whatever that had started -- running in the user's folder. Real process
trees here: a stand-in runner (`runner.proctree` installed, cells on worker threads, as
`session_mode` runs them) whose children each start a grandchild that writes a heartbeat file.

Run: PYTHONPATH=services python -m unittest runner.tests.test_proctree -v
"""

from __future__ import annotations

import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

_SERVICES = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# A child the way the model CLI is one: it starts a process of its own and waits on it.
_STUB = """
import os, signal, subprocess, sys, time
out, name, ignore = sys.argv[1], sys.argv[2], sys.argv[3] == 'ignore'
if ignore:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
beat = (
    'import signal, sys, time\\n'
    + ('signal.signal(signal.SIGTERM, signal.SIG_IGN)\\n' if ignore else '')
    + 'while True:\\n    open(sys.argv[1], "a").write("x")\\n    time.sleep(0.05)\\n'
)
grandchild = subprocess.Popen([sys.executable, '-c', beat, os.path.join(out, name + '.beat')])
while not os.path.exists(os.path.join(out, name + '.beat')):
    time.sleep(0.01)
with open(os.path.join(out, name + '.pids.tmp'), 'w') as fh:
    fh.write(f'{os.getpid()} {grandchild.pid}')
os.rename(os.path.join(out, name + '.pids.tmp'), os.path.join(out, name + '.pids'))
grandchild.wait()
"""

# The runner's shape: the handler installed on the main thread, each cell on a worker thread
# that REPORTS once its child returns. `exit` leaves by itself with a child still running.
_RUNNER = """
import os, subprocess, sys, threading, time
from runner import proctree

out, stub, mode = os.environ['PT_OUT'], os.environ['PT_STUB'], os.environ['PT_MODE']
proctree.install()

def cell(name, ignore, **popen):
    subprocess.run([sys.executable, stub, out, name, ignore], **popen)
    open(os.path.join(out, 'reported'), 'w').close()

threading.Thread(target=cell, args=('plain', 'no'), daemon=True).start()
threading.Thread(target=cell, args=('session', 'no'), kwargs={'start_new_session': True}, daemon=True).start()
threading.Thread(target=cell, args=('deaf', 'ignore'), daemon=True).start()
while mode != 'exit' or not all(os.path.exists(os.path.join(out, n + '.pids')) for n in ('plain', 'session', 'deaf')):
    time.sleep(0.05)
"""

_NAMES = ('plain', 'session', 'deaf')


def _alive(pid: int) -> bool:
    """Still running. A zombie is not: where nothing reaps orphans (the CI box, whose PID 1 is
    the test gate itself) every ended descendant stays one and still answers `kill -0`."""
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        return pathlib.Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[0] != 'Z'
    except (OSError, IndexError):
        return True  # no /proc (macOS)


class StoppingTheRunnerStopsItsWorkTest(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp(prefix='varic-proctree-')
        self.addCleanup(subprocess.run, ['rm', '-rf', self.out])
        for name, body in (('stub.py', _STUB), ('pt_runner.py', _RUNNER)):
            with open(os.path.join(self.out, name), 'w') as fh:
                fh.write(textwrap.dedent(body))

    def _start(self, mode: str, *prefix: str):
        proc = subprocess.Popen(
            [sys.executable, '-m', *prefix, 'pt_runner'],
            env={
                **os.environ,
                'PYTHONPATH': os.pathsep.join((_SERVICES, self.out)),
                'PT_OUT': self.out,
                'PT_STUB': os.path.join(self.out, 'stub.py'),
                'PT_MODE': mode,
            },
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        self.addCleanup(proc.stdin.close)
        return proc

    def _descendants(self) -> list[int]:
        deadline = time.monotonic() + 15
        # The heartbeats too: "nothing is writing" proves nothing about a writer never seen.
        paths = [os.path.join(self.out, f'{n}{ext}') for n in _NAMES for ext in ('.pids', '.beat')]
        while not all(os.path.exists(p) for p in paths):
            self.assertLess(time.monotonic(), deadline, 'the children never started')
            time.sleep(0.05)
        pids = [
            int(v) for n in _NAMES for v in pathlib.Path(self.out, f'{n}.pids').read_text().split()
        ]
        for pid in pids:
            self.addCleanup(lambda pid=pid: _alive(pid) and os.kill(pid, signal.SIGKILL))
        self.assertTrue(all(_alive(p) for p in pids))
        return pids

    def _beats(self) -> int:
        return sum(os.path.getsize(os.path.join(self.out, f'{n}.beat')) for n in _NAMES)

    def _assert_all_ended(self, pids: list[int]) -> None:
        deadline = time.monotonic() + 6
        while any(_alive(p) for p in pids) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual([p for p in pids if _alive(p)], [], 'descendants outlived the runner')
        before = self._beats()
        time.sleep(0.5)
        self.assertEqual(self._beats(), before, 'something is still writing')

    def test_sigterm_ends_every_descendant_and_the_runner_ends_as_it_always_did(self):
        proc = self._start('serve')
        pids = self._descendants()
        proc.send_signal(signal.SIGTERM)
        # By the signal, at once: what a supervisor (systemd, the desktop app) has always seen.
        self.assertEqual(proc.wait(timeout=2), -signal.SIGTERM)
        self._assert_all_ended(pids)
        # The cell's thread never ran on: a stop must not report the ticket it interrupted.
        self.assertFalse(os.path.exists(os.path.join(self.out, 'reported')))

    def test_the_app_dying_ends_every_descendant(self):
        # The desktop app's children run under the tether: its death closes this pipe.
        proc = self._start('serve', 'runner.tether')
        pids = self._descendants()
        proc.stdin.close()
        self.assertEqual(proc.wait(timeout=2), -signal.SIGTERM)
        self._assert_all_ended(pids)
        self.assertFalse(os.path.exists(os.path.join(self.out, 'reported')))

    def test_a_runner_that_exits_by_itself_takes_its_children_too(self):
        proc = self._start('exit')
        pids = self._descendants()
        self.assertEqual(proc.wait(timeout=5), 0)
        self._assert_all_ended(pids)


class TheRunnerInstallsItTest(unittest.TestCase):
    def test_the_cli_installs_the_handler_before_it_serves_anything(self):
        from runner import main, proctree

        with (
            mock.patch.object(proctree, 'install') as install,
            mock.patch.object(sys, 'argv', ['varic-runner']),
            mock.patch('builtins.print'),
            mock.patch('argparse.ArgumentParser.print_help'),
            self.assertRaises(SystemExit),
        ):
            main.cli()
        install.assert_called_once_with()


class OnWindowsTest(unittest.TestCase):
    def test_nothing_is_installed_where_the_tree_is_ended_from_outside(self):
        # No SIGHUP to name, no `ps`, no process groups: the tether and the desktop supervisor
        # end the runner's whole tree there. The runner must still start.
        from runner import proctree

        with (
            mock.patch.object(proctree.os, 'name', 'nt'),
            mock.patch.object(proctree.signal, 'signal') as handle,
            mock.patch.object(proctree.atexit, 'register') as at_exit,
        ):
            proctree.install()
        handle.assert_not_called()
        at_exit.assert_not_called()


if __name__ == '__main__':
    unittest.main()
