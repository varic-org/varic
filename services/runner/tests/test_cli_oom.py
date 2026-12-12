"""An agent CLI the kernel killed for memory ends its ticket, says so, and is not retried.

The runner survives a child's OOM kill now (OOMPolicy=continue on its unit). A CLI that came
back killed used to be read as "no changes produced": re-rolled, forced through a one-shot,
then blocked with a note that named nothing. Its children here really are SIGKILLed.

Run: python3 -m unittest runner.tests.test_cli_oom -v
"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from runner import oomcheck
from runner.runtime import supervise

KILL_SELF = (
    'import os, signal\nprint("working", flush=True)\nos.kill(os.getpid(), signal.SIGKILL)\n'
)


class KilledCliTest(unittest.TestCase):
    def test_a_cli_killed_from_outside_ends_the_run_as_out_of_memory(self):
        with mock.patch.object(oomcheck, 'memory_limit', return_value='10G'):
            with self.assertRaises(supervise.RunInterrupted) as ended:
                supervise.stream([sys.executable, '-c', KILL_SELF], what='claude')
        exc = ended.exception
        self.assertEqual(exc.kind, supervise.OOM)
        self.assertEqual(
            exc.message,
            'The worker ran out of memory while running this ticket (limit 10G), so the system '
            'stopped claude. Give the worker more memory.',
        )
        self.assertEqual(exc.lines, ['working\n'])

    def test_no_limit_known_names_none(self):
        with mock.patch.object(oomcheck, 'memory_limit', return_value=''):
            with self.assertRaises(supervise.RunInterrupted) as ended:
                supervise.stream([sys.executable, '-c', KILL_SELF])
        self.assertNotIn('limit', ended.exception.message)

    def test_a_cli_that_fails_on_its_own_is_left_to_its_adapter(self):
        lines, proc = supervise.stream([sys.executable, '-c', 'print("no"); raise SystemExit(1)'])
        self.assertEqual((lines, proc.returncode), (['no\n'], 1))

    def test_a_run_the_runner_ended_keeps_its_own_reason(self):
        # A stop kills the tree with SIGKILL too: that is the person's stop, not memory.
        # Set once the CLI is running, so the monitor's kill_tree really SIGKILLs it.
        stop = supervise.threading.Event()
        supervise.enter(stop)
        self.addCleanup(supervise.leave)
        supervise.threading.Timer(0.5, stop.set).start()
        with self.assertRaises(supervise.RunInterrupted) as ended:
            supervise.stream([sys.executable, '-c', 'import time; time.sleep(30)'])
        self.assertEqual(ended.exception.kind, supervise.STOPPED)


class MemoryLimitTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.proc = os.path.join(self.root, 'cgroup')
        with open(self.proc, 'w') as fh:
            fh.write('0::/varic.slice/varic-box.slice/varic-box-runner@7.service\n')

    def _max(self, rel, value):
        os.makedirs(os.path.join(self.root, rel), exist_ok=True)
        with open(os.path.join(self.root, rel, 'memory.max'), 'w') as fh:
            fh.write(value + '\n')

    def test_the_tightest_cap_over_the_runner_and_its_slices(self):
        self._max('varic.slice/varic-box.slice/varic-box-runner@7.service', str(12 * 1024**3))
        self._max('varic.slice/varic-box.slice', str(10 * 1024**3))
        self._max('varic.slice', 'max')
        self.assertEqual(oomcheck.memory_limit(self.proc, self.root), '10G')

    def test_unlimited_or_unreadable_is_empty(self):
        self._max('varic.slice/varic-box.slice/varic-box-runner@7.service', 'max')
        self.assertEqual(oomcheck.memory_limit(self.proc, self.root), '')
        self.assertEqual(oomcheck.memory_limit(os.path.join(self.root, 'none'), self.root), '')


if __name__ == '__main__':
    unittest.main()
