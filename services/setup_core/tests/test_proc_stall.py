"""A command is stopped for waiting on a typed answer, or for silence -- never for being slow.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_proc_stall -v
"""

from __future__ import annotations

import unittest
from unittest import mock

from setup_core import proc


class StallTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(proc, 'PROMPT_S', 0.5)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_password_prompt_is_stopped_and_said(self):
        out = proc.run_once(['sh', '-c', 'printf "Password: "; sleep 30'], timeout_s=20, idle_s=10)
        self.assertTrue(out['timed_out'])
        self.assertEqual(out['stalled'], 'input')
        self.assertLess(out['duration_s'], 8)
        self.assertIn('Password:', out['output'])

    def test_silence_past_the_idle_limit_is_stopped(self):
        out = proc.run_once(['sh', '-c', 'echo start; sleep 30'], timeout_s=20, idle_s=1)
        self.assertEqual(out['stalled'], 'idle')
        self.assertLess(out['duration_s'], 8)

    def test_a_slow_command_still_printing_runs_past_the_idle_limit(self):
        script = 'for i in 1 2 3 4 5 6; do echo "downloading $i"; sleep 0.4; done'
        out = proc.run_once(['sh', '-c', script], timeout_s=20, idle_s=1)
        self.assertEqual(out['exit_code'], 0)
        self.assertFalse(out['timed_out'])
        self.assertIn('downloading 6', out['output'])

    def test_a_progress_line_without_a_newline_is_not_a_prompt(self):
        out = proc.run_once(['sh', '-c', 'printf "50%% done"; sleep 1.5'], timeout_s=20)
        self.assertEqual(out['exit_code'], 0)
        self.assertEqual(out['stalled'], '')

    def test_no_idle_limit_by_default(self):
        out = proc.run_once(['sh', '-c', 'sleep 1; echo done'], timeout_s=20)
        self.assertEqual(out['exit_code'], 0)
        self.assertEqual(out['output'], 'done\n')

    def test_the_hard_cap_still_holds(self):
        out = proc.run_once(['sh', '-c', 'while true; do echo x; sleep 0.1; done'], timeout_s=1)
        self.assertTrue(out['timed_out'])
        self.assertEqual(out['stalled'], '')


if __name__ == '__main__':
    unittest.main()
