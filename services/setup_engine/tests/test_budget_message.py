"""The budget is the PERSON's message's (R439 §4): Varic's own notes to the agent -- a guard's
nudge, an autonomy flip, a late answer -- never start it again; questions count against it; a
Stop lets go of the wait for Docker at once.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_budget_message -v
"""

from __future__ import annotations

import threading
import unittest

from setup_engine.budget import ASKS_PER_MESSAGE, Budget
from setup_engine.home_harness import isolate_home
from setup_engine.tests.test_conversation import _Harness


class OnlyThePersonResetsItTest(_Harness, unittest.TestCase):
    def test_a_note_from_varic_continues_the_same_budget_and_a_person_starts_a_new_one(self):
        budgets = []

        def script(s, prompt):
            budgets.append(s.shell.budget)
            if len(s.prompts) == 1:
                conv.inbox.tell('They switched setup to Auto.')
            elif len(s.prompts) == 2:
                conv.say('now use port 5174')
            return 'ok'

        conv = self._conv(script)
        self._start(conv)
        self._wait('done', 3)
        self.assertIs(budgets[0], budgets[1], 'a note from Varic started the budget again')
        self.assertIsNot(budgets[1], budgets[2], 'a message from the person did not')


class AsksCountTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_questions_are_capped_per_message(self):
        b = Budget()
        for _ in range(ASKS_PER_MESSAGE):
            self.assertEqual(b.ask(), '')
        self.assertIn(f'{ASKS_PER_MESSAGE} questions', b.ask())


class AsksInTheShellTest(_Harness, unittest.TestCase):
    def test_the_shell_refuses_the_question_past_the_cap(self):
        replies = []

        def script(s, prompt):
            for i in range(ASKS_PER_MESSAGE + 1):
                replies.append(s.shell.call('ask_user', {'question': f'Q{i}?'}))
            return 'ok'

        conv = self._conv(script, hold_s=0)
        self._start(conv)
        self._wait('waiting')
        text, is_error = replies[-1]
        self.assertTrue(is_error)
        self.assertIn('this message', text)
        self.assertEqual(len(conv.inbox.pending()), ASKS_PER_MESSAGE)


class TriedLinesTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_each_try_carries_a_one_line_excerpt_of_its_error(self):
        b = Budget()
        out = 'Traceback (most recent call last):\n  ...\ndjango.db.utils.OperationalError: could not connect\n\n'
        for _ in range(3):
            b.after(['python', 'manage.py', 'migrate'], 1, out, lambda argv: '')
        tried = b.report()['tried']
        self.assertEqual(len(tried), 3)
        self.assertTrue(
            all(t.endswith('django.db.utils.OperationalError: could not connect') for t in tried)
        )

    def test_pips_notice_and_progress_never_stand_for_the_error(self):
        b = Budget()
        out = ('Collecting pandas==1.2.3\n  Downloading pandas-1.2.3.tar.gz (5.5 MB)\n'
               '     ━━━━━━━━━━━━━━━━━━━━ 5.5/5.5 MB 10.2 MB/s eta 0:00:00\n'
               '  error: subprocess-exited-with-error\n'
               '  ModuleNotFoundError: No module named numpy\n'
               'note: This error originates from a subprocess.\n\n'
               '[notice] A new release of pip is available: 23.0 -> 24.0\n'
               '[notice] To update, run: pip install --upgrade pip\n')  # fmt: skip
        b.after(['pip', 'install', '-r', 'requirements.txt'], 1, out, lambda argv: '')
        tried = b.report() or {'tried': [line for t in b.failures.values() for _c, line, _d in t]}
        self.assertTrue(
            tried['tried'][0].endswith('ModuleNotFoundError: No module named numpy'), tried
        )


class ComposeNameTest(_Harness, unittest.TestCase):
    def test_every_command_sees_one_stable_compose_project_name(self):
        from setup_core.container_argv import compose_project_name

        seen = []

        def script(s, prompt):
            seen.append(s.shell.machine.env.get('COMPOSE_PROJECT_NAME'))
            return 'ok'

        for _ in range(2):
            conv = self._conv(script)
            self._start(conv)
            self._wait('done', len(seen) + 1)
        self.assertEqual(seen, [compose_project_name(self.repo)] * 2)


class PerMessageWordsTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_the_stop_says_the_limit_is_per_message(self):
        clock = [0.0]
        b = Budget(run_s=60, clock=lambda: clock[0])
        clock[0] = 61
        self.assertTrue(b.over())
        self.assertIn('this message', b.nudge())
        self.assertIn('this message', b.report()['why'])


class StopLetsGoOfDockerTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_a_stop_ends_the_wait_for_docker(self):
        cancel = threading.Event()
        cancel.set()
        b = Budget(cancel=cancel, docker_wait_s=600)
        text, _ = b.after(['open', '-a', 'Docker'], 0, '', lambda argv: '')
        self.assertIn('Stop', text)


if __name__ == '__main__':
    unittest.main()
