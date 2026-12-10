"""What setup is doing right now, read with no model (R733): the state, the command in flight
and for how long, what ran and failed, the questions open and the time left.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_live_status -v
"""

from __future__ import annotations

import threading
import time
import unittest

from setup_engine import live
from setup_engine.inbox import Inbox
from setup_engine.tests.test_conversation import _Harness


class TheSnapshotSaysWhatIsHappening(_Harness, unittest.TestCase):
    def test_the_command_in_flight_then_what_ran_and_failed(self):
        seen = []

        def script(s, prompt):
            if len(s.prompts) > 1:
                return 'ok'
            t = threading.Thread(target=lambda: s.shell.call('run', {'argv': ['sleep', '1']}))
            t.start()
            time.sleep(0.5)
            seen.append(live.snapshot(conv))
            t.join()
            s.shell.call('run', {'argv': ['false']})
            seen.append(live.snapshot(conv))
            return 'tried'

        conv = self._conv(script)
        self._start(conv)
        self._wait('done')
        during, after = seen
        self.assertEqual(during['state'], 'working')
        self.assertEqual(during['command'], 'sleep 1')
        self.assertGreaterEqual(during['command_s'], 0)
        self.assertEqual((during['done'], during['failed']), (0, 0))
        self.assertGreater(during['left_s'], 0)
        self.assertEqual(after['command'], '', 'nothing is in flight between commands')
        self.assertEqual((after['done'], after['failed']), (1, 1))
        self.assertEqual(after['last_failed'], 'false')
        self.assertEqual(after['questions'], 0)
        self.assertGreaterEqual(after['elapsed_s'], 0)

    def test_nothing_opened_yet_is_no_snapshot(self):
        conv = self._conv(lambda s, p: 'ok')
        conv.shell = None
        self.assertIsNone(live.snapshot(conv), 'nothing opened yet: no snapshot')

    def test_a_runtime_install_before_the_shell_is_the_status(self):
        # F8: a 5-minute Ruby compile showed "Reading the repo…" with no snapshot at all.
        conv = self._conv(lambda s, p: 'ok')
        conv.shell = None
        conv.installing = 'Installing Ruby 3.1.4 (compiling, can take ~5 min)'
        conv.installing_at = __import__('time').monotonic() - 3
        snap = live.snapshot(conv)
        self.assertEqual(snap['state'], 'working')
        self.assertEqual(snap['command'], conv.installing)
        self.assertGreaterEqual(snap['command_s'], 3)

    def test_a_question_waiting_is_counted(self):
        def script(s, prompt):
            if len(s.prompts) > 1:
                return 'ok'
            conv.inbox.pose('Which port?', options=['3000'])
            return 'Which port?'

        conv = self._conv(script)
        self._start(conv)
        self._wait('waiting')
        snap = live.snapshot(conv)
        self.assertEqual(snap['state'], 'waiting_for_you')
        self.assertEqual(snap['questions'], 1)


class AMessageMidTaskIsAnsweredThenWorkGoesOn(unittest.TestCase):
    def test_the_relay_asks_for_a_short_answer_then_carry_on(self):
        inbox = Inbox(hold_s=0.05)
        inbox.say("what's the status?")
        text = inbox.drain()
        self.assertIn('NEW MESSAGE', text)
        self.assertIn('question', text)
        self.assertIn('one or two lines', text)
        self.assertIn('carry on', text)
        self.assertIn('instruction', text)
        self.assertTrue(text.endswith("what's the status?"))

    def test_the_prompt_names_the_relay_as_the_relay_reads(self):
        from setup_engine.agent_prompt import SYSTEM

        self.assertIn('NEW MESSAGE', SYSTEM)
        self.assertNotIn('THE PERSON SAYS', SYSTEM)


if __name__ == '__main__':
    unittest.main()
