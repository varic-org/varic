"""A dev server setup started does not outlive the process that started it.

Real e2e (2026-09-28): the orchestrator was stopped mid-setup and the dev server it had started
kept its port. `start_service` puts each service in its own session (so a timeout can kill the
tree), which is exactly why nothing takes it down with its parent.

Run: PYTHONPATH=services python3 -m unittest setup_core.tests.test_proc_reap -v
"""

import contextlib
import os
import signal
import subprocess
import sys
import time
import unittest

SERVICES = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _zombie(pid: int) -> bool:
    # Dead but unreaped. Its parent died too, so it belongs to pid 1 -- and in CI's container
    # pid 1 is not an init that reaps, so `kill(pid, 0)` keeps answering for a finished process.
    try:
        with open(f'/proc/{pid}/stat') as f:
            return f.read().rsplit(')', 1)[1].split()[0] == 'Z'
    except (OSError, IndexError):
        return False


def _gone(pid: int, within: float = 8.0) -> bool:
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        if _zombie(pid):
            return True
        time.sleep(0.1)
    return False


def _kill_group(pid: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal.SIGKILL)


class ServicesDieWithTheirParentTest(unittest.TestCase):
    def _parent(self, setup: str, child: str = 'import time; time.sleep(120)', loop=True):
        # The pid is printed only once `setup` has run: a signal sent before the handler is
        # installed kills the parent the default way and proves nothing (flaked in CI).
        code = '\n'.join(
            [
                'import signal, sys, time',
                f'sys.path.insert(0, {SERVICES!r})',
                'from setup_core import proc',
                f's = proc.start_service([sys.executable, "-c", {child!r}])',
                setup,
                'print(s.pid, flush=True)',
                'while True: time.sleep(0.1)' if loop else '',
            ]
        )
        parent = subprocess.Popen([sys.executable, '-c', code], stdout=subprocess.PIPE)
        self.addCleanup(parent.stdout.close)
        pid = int(parent.stdout.readline())
        self.addCleanup(_kill_group, pid)
        return parent, pid

    def test_a_normal_exit_stops_the_service(self):
        parent, pid = self._parent('', loop=False)
        parent.wait(10)
        self.assertTrue(_gone(pid), 'the service outlived a clean exit')

    def test_sigterm_stops_the_service(self):
        parent, pid = self._parent('proc.reap_on_signals()')
        parent.send_signal(signal.SIGTERM)
        parent.wait(10)
        self.assertTrue(_gone(pid), 'the service outlived SIGTERM to its parent')

    def test_a_service_that_ignores_sigterm_is_killed_while_the_parent_shuts_down(self):
        # uvicorn's handler keeps the process alive (it waits for open streams) until the
        # desktop's SIGKILL 5 s later, which orphans what is still up: Run 3's `serve` kept its
        # port for ~30 s after quit.
        stubborn = (
            'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(120)'
        )
        parent, pid = self._parent(
            'signal.signal(signal.SIGTERM, lambda *a: None)\nproc.reap_on_signals()',
            child=stubborn,
        )
        self.addCleanup(parent.kill)
        time.sleep(0.3)
        parent.send_signal(signal.SIGTERM)
        self.assertTrue(_gone(pid, within=4.5), 'the service outlived the shutdown grace')
        self.assertIsNone(parent.poll(), 'the parent was meant to still be shutting down')

    def test_sigterm_also_lets_go_of_what_the_caller_names(self):
        parent, _ = self._parent(
            'signal.signal(signal.SIGTERM, lambda *a: None)\n'
            'proc.reap_on_signals(also=lambda: print("let go", flush=True))'
        )
        self.addCleanup(parent.kill)
        parent.send_signal(signal.SIGTERM)
        self.assertEqual(parent.stdout.readline().strip(), b'let go')

    def test_a_stopped_service_is_forgotten(self):
        from setup_core import proc

        s = proc.start_service([sys.executable, '-c', 'import time; time.sleep(120)'])
        s.stop()
        self.assertNotIn(s, proc._LIVE)


if __name__ == '__main__':
    unittest.main()
