"""Setup's limits follow progress, not a flat count: a big repo making headway keeps going,
an agent going round in circles stops, and every stop says what to do next."""

from __future__ import annotations

import tempfile
import unittest

from setup_engine.budget import CARRY_ON, RUN_BUDGET_S, STALL_S, Budget
from setup_engine.home_harness import isolate_home
from setup_engine.shell import SetupShell
from setup_engine.tests.test_budget import _Clock


def _none(_argv):
    return ''


class StallTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_the_ceiling_is_an_hour_and_a_stall_twenty_minutes(self):
        self.assertEqual((RUN_BUDGET_S, STALL_S), (60 * 60, 20 * 60))

    def test_new_steps_succeeding_keep_it_going_past_the_stall_window(self):
        clock = _Clock()
        b = Budget(run_s=600, stall_s=100, clock=clock)
        for i in range(5):
            clock.t += 90
            b.after(['pip', 'install', f'pkg{i}'], 0, '', _none)
            self.assertFalse(b.over())
        self.assertGreater(b.spent(), 100)

    def test_no_new_step_succeeding_stops_it_with_a_clear_report(self):
        clock = _Clock()
        b = Budget(run_s=600, stall_s=100, clock=clock)
        b.after(['pip', 'install', 'x'], 0, '', _none)
        clock.t = 60
        b.after(['pip', 'install', 'x'], 0, '', _none)  # the same step again: not progress
        b.after(['curl', 'localhost:8000'], 0, '', _none)  # a probe: not progress
        clock.t = 101
        self.assertTrue(b.over())
        self.assertEqual(b.stopped, 'stall')
        report = b.report()
        self.assertIn('no new step succeeded in 2 minutes', report['why'])
        self.assertEqual(report['failed'], '')
        self.assertEqual(report['you_do'], CARRY_ON)
        self.assertIn('no new step has succeeded', b.nudge())

    def test_a_step_that_was_failing_and_now_passes_is_progress(self):
        clock = _Clock()
        b = Budget(run_s=600, stall_s=100, clock=clock)
        b.after(['manage.py', 'migrate'], 0, '', _none)
        clock.t = 50
        b.after(['manage.py', 'migrate'], 1, 'boom', _none)
        clock.t = 90
        b.after(['manage.py', 'migrate'], 0, '', _none)
        clock.t = 150
        self.assertFalse(b.over())

    def test_the_ceiling_stops_it_however_well_it_is_going(self):
        clock = _Clock()
        b = Budget(run_s=300, stall_s=100, clock=clock)
        for i in range(6):
            clock.t += 60
            b.after(['npm', 'run', f'step{i}'], 0, '', _none)
        self.assertTrue(b.over())
        self.assertEqual(b.stopped, 'time')
        self.assertEqual(b.report()['you_do'], CARRY_ON)

    def test_a_stall_with_something_failing_names_it(self):
        clock = _Clock()
        b = Budget(run_s=600, stall_s=100, clock=clock)
        b.after(['npm', 'run', 'build'], 1, 'Module not found', _none)
        clock.t = 101
        self.assertTrue(b.over())
        report = b.report()
        self.assertIn('npm run build', report['failed'])
        self.assertNotEqual(report['you_do'], CARRY_ON)


class ShellCallsTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_commands_that_succeed_do_not_spend_the_messages_calls(self):
        with tempfile.TemporaryDirectory() as root:
            shell = SetupShell(root)
            shell.call_cap = 2
            for _ in range(10):
                _text, is_error = shell.call('run', {'argv': ['true']})
                self.assertFalse(is_error)
            self.assertEqual((shell._calls, shell._total), (0, 10))
            self.assertEqual(shell.capped(), '')

    def test_failed_calls_reaching_the_cap_are_a_varic_stop_with_a_next_step(self):
        with tempfile.TemporaryDirectory() as root:
            shell = SetupShell(root)
            shell.budget = Budget()
            shell.call_cap = 2
            shell.call('run', {'argv': ['false']})
            shell.call('run', {'argv': ['false']})
            text, is_error = shell.call('run', {'argv': ['true']})
            self.assertTrue(is_error)
            self.assertIn('withdrawn', text)
            self.assertEqual(shell.budget.stopped, 'calls')
            report = shell.budget.report()
            self.assertIn('2 failed shell calls', report['why'])
            self.assertTrue(report['you_do'])

    def test_the_conversations_own_limit_says_to_set_up_again(self):
        with tempfile.TemporaryDirectory() as root:
            shell = SetupShell(root)
            shell.budget = Budget()
            shell.session_cap = 2
            shell.call('run', {'argv': ['true']})
            shell.call('run', {'argv': ['true']})
            self.assertTrue(shell.capped())
            report = shell.budget.report()
            self.assertIn('this conversation has used all 2 shell calls', report['why'])
            self.assertIn('Set up again', report['you_do'])


if __name__ == '__main__':
    unittest.main()
