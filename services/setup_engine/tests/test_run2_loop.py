"""The laptop setup loop, as the second real local run (2026-09-28, "Run 2") broke it.

- The words that introduce a step come BEFORE the step, even though the model's message reaches
  Varic only after the tool it asked for has run (R4).
- A command the person said no to stays refused: asked again, it is not put to them again (R2).
- The same command asked twice while the first card is open is one card, not two (R5).
- "finish" / "use X as the check" is binding: the shell is withdrawn and the next reply is the
  result block (R2).
- Stop lets go of a command that is still running within seconds (R7).

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_run2_loop -v
"""

from __future__ import annotations

import tempfile
import threading
import time
import unittest

from setup_core import proc
from setup_engine import shell as setup_shell
from setup_engine.home_harness import isolate_home
from setup_engine.inbox import Inbox
from setup_engine.prose import wants_finish
from setup_engine.tests.test_conversation import _VERIFIED, _Harness


class WordsComeBeforeTheirStep(_Harness, unittest.TestCase):
    def test_a_message_that_arrives_after_its_tool_ran_is_still_said_first(self):
        def script(s, prompt):
            if len(s.prompts) > 1:
                return 'ok'
            s.on_tool('toolu_1')
            s.shell.call('run', {'argv': ['ls']})
            # The CLI hands the message over only once the tool has run.
            s.on_round('Let me list the files first:', ['toolu_1'])
            return 'listed'

        conv = self._conv(script)
        self._start(conv)
        self._wait('done')
        order = [e['event'] for e in self.events if e['event'] in ('said', 'step_finished')]
        self.assertEqual(order[:2], ['said', 'step_finished'], self.events)
        self.assertEqual(
            self.events[[e['event'] for e in self.events].index('said')]['text'],
            'Let me list the files first:',
        )

    def test_a_message_that_arrives_first_needs_no_holding(self):
        def script(s, prompt):
            if len(s.prompts) > 1:
                return 'ok'
            s.on_round('Checking the files:', ['toolu_1'])
            s.on_tool('toolu_1')
            s.shell.call('run', {'argv': ['ls']})
            return 'listed'

        conv = self._conv(script)
        self._start(conv)
        self._wait('done')
        order = [e['event'] for e in self.events if e['event'] in ('said', 'step_finished')]
        self.assertEqual(order[:2], ['said', 'step_finished'])


class ARefusalStands(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_a_command_the_person_refused_is_not_asked_again(self):
        asks = []
        inbox = Inbox(lambda ev: asks.append(ev) if ev['event'] == 'needs_you' else None, hold_s=5)
        done = []
        t = threading.Thread(
            target=lambda: done.append(inbox.consent(['bash', '-c', 'curl x'], 'ask', 'why'))
        )
        t.start()
        for _ in range(50):
            if asks:
                break
            time.sleep(0.05)
        inbox.answer(asks[0]['ask']['id'], 'no')
        t.join(5)
        self.assertEqual(done, [False])
        started = time.monotonic()
        self.assertFalse(inbox.consent(['bash', '-c', 'curl x'], 'ask', 'why'))
        self.assertLess(time.monotonic() - started, 1)
        self.assertEqual(len(asks), 1, 'the refused command was put to the person again')

    def test_the_same_command_asked_while_its_card_is_open_is_one_card(self):
        asks = []
        inbox = Inbox(
            lambda ev: asks.append(ev) if ev['event'] == 'needs_you' else None, hold_s=0.2
        )
        self.assertIsNone(inbox.consent(['python3', '-c', 'print(1)'], 'ask', 'why'))
        self.assertIsNone(inbox.consent(['python3', '-c', 'print(1)'], 'ask', 'why'))
        self.assertEqual(len(asks), 1)
        self.assertEqual(len(inbox.pending()), 1)


class FinishIsBinding(_Harness, unittest.TestCase):
    def test_the_words_that_mean_finish(self):
        for text in (
            'use title "Remix Notes" and finish',
            'Stop checking, that is enough',
            'wrap it up',
            'use the title as the check',
        ):
            self.assertTrue(wants_finish(text), text)
        for text in (
            'the build did not start',
            'run it on port 3123',
            'Please continue: finish the setup until the app runs, then sign in.',
            'finish installing the frontend',
        ):
            self.assertFalse(wants_finish(text), text)

    def test_finish_mid_run_withdraws_the_shell_and_the_turn_ends_on_the_result(self):
        seen = {}

        def script(s, prompt):
            if len(s.prompts) == 1:
                conv.say('use the title check and finish')
                s.shell.call('run', {'argv': ['ls']})  # delivers the message
                text, is_error = s.shell.call('run', {'argv': ['ls']})
                seen['withdrawn'] = (text, is_error)
                return 'still looking'  # no result block: Varic nudges once
            seen['nudge'] = prompt
            return _VERIFIED

        conv = self._conv(script)
        self._start(conv)
        self._wait('done')
        text, is_error = seen['withdrawn']
        self.assertTrue(is_error)
        self.assertIn('finish', text.lower())
        self.assertIn('setup-result', seen['nudge'])
        self.assertIsNotNone(conv.outcome)


class StopIsPrompt(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_a_running_command_is_let_go_within_seconds_of_stop(self):
        cancel = threading.Event()
        threading.Timer(0.5, cancel.set).start()
        started = time.monotonic()
        out = proc.run_once(['sleep', '30'], timeout_s=60, cancel=cancel)
        self.assertLess(time.monotonic() - started, 5)
        self.assertNotEqual(out['exit_code'], 0)

    def test_the_shell_passes_its_stop_to_the_command(self):
        cancel = threading.Event()
        with tempfile.TemporaryDirectory() as root:
            shell = setup_shell.SetupShell(root, cancel=cancel)
            threading.Timer(0.5, cancel.set).start()
            started = time.monotonic()
            shell.call('run', {'argv': ['sleep', '30']})
            self.assertLess(time.monotonic() - started, 5)


if __name__ == '__main__':
    unittest.main()
