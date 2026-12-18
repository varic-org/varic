"""Setup ends clean and honest (R439 §6): a finished or stopped run leaves no question open, a
run whose containers never started is partial however the end check went, and a granted kind
asked again in prose is not put up.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_ask_closed -v
"""

from __future__ import annotations

import unittest

from setup_engine.conversation import PAUSED
from setup_engine.tests.test_conversation import _VERIFIED, _Harness


def _ready(s):
    s.shell.call('write_file', {'path': 'ready.txt', 'content': 'up'})


class FinishClosesAsksTest(_Harness, unittest.TestCase):
    def test_a_verified_result_withdraws_the_card_left_open_and_rests(self):
        def script(s, prompt):
            # Asked, no answer inside the hold: the card stays open while it carries on.
            s.shell.call('run', {'argv': ['bash', '-c', 'echo hi']})
            _ready(s)
            return _VERIFIED

        conv = self._conv(script, hold_s=0)
        self._start(conv)
        ask = self._wait('needs_you')['ask']
        done = self._wait('done')
        closed = [e for e in self.events if e['event'] == 'ask_closed']
        self.assertEqual([c['id'] for c in closed], [ask['id']])
        self.assertLess(self.events.index(closed[0]), self.events.index(done))
        self.assertEqual(conv.inbox.pending(), [])
        self._wait('paused')
        self.assertEqual(conv.state, PAUSED)
        self.assertFalse([e for e in self.events if e['event'] == 'waiting'])

    def test_a_stop_withdraws_what_was_open(self):
        def script(s, prompt):
            s.shell.call('run', {'argv': ['bash', '-c', 'echo hi']})
            return 'Waiting on you for that one.'

        conv = self._conv(script, hold_s=0)
        self._start(conv)
        ask = self._wait('waiting')['pending'][0]
        conv.stop()
        self._wait('stopped')
        self.assertIn(ask['id'], [e['id'] for e in self.events if e['event'] == 'ask_closed'])


class PartialFromTheLogTest(_Harness, unittest.TestCase):
    def test_containers_that_never_ran_make_a_passing_check_partial(self):
        def script(s, prompt):
            s.shell.call('run', {'argv': ['docker', 'compose', 'up', '-d']})
            _ready(s)
            return _VERIFIED

        conv = self._conv(script, hold_s=0)
        self._start(conv)
        frame = self._wait('done')['outcome']
        self.assertFalse(frame['verified'])
        self.assertTrue(frame['partial'])
        self.assertIn('`docker compose up -d` never ran', frame['why_partial'])


class NoProseReAskTest(_Harness, unittest.TestCase):
    def test_a_granted_kind_asked_again_in_prose_is_not_put_up(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                return 'The frontend is ready.\n\nShall I start the containers with docker compose now?'
            return 'ok'

        conv = self._conv(script, approved=['docker compose up -d'])
        self._start(conv)
        self._wait('done', 2)
        self.assertFalse([e for e in self.events if e['event'] == 'needs_you'])
        self.assertIn('already said yes', self.sessions[0].prompts[1])


if __name__ == '__main__':
    unittest.main()
