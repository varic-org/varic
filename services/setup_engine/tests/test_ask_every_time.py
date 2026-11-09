"""R624: a command that always asks is asked about every time -- a yes covers one run of it.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_ask_every_time -v
"""

from __future__ import annotations

import threading
import unittest

from setup_engine.inbox import Inbox

KILL = ['pkill', '-f', 'http.server']


class AskEveryTimeTest(unittest.TestCase):
    def _inbox(self):
        cards = []
        box = Inbox(hold_s=5)
        box.root = '/work/app'

        def emit(ev):
            if ev.get('event') == 'needs_you':
                cards.append(ev)
                threading.Thread(target=box.answer, args=(ev['ask']['id'], 'yes')).start()

        box._emit = emit
        return box, cards

    def test_a_second_identical_stop_asks_again(self):
        box, cards = self._inbox()
        self.assertTrue(box.consent(KILL, 'ask', 'r'))
        self.assertTrue(box.consent(KILL, 'ask', 'r'))
        self.assertEqual(len(cards), 2)

    def test_a_late_yes_covers_exactly_one_retry(self):
        box = Inbox(approved=[' '.join(KILL)])
        box.root = '/work/app'
        box._emit = lambda ev: self.assertNotEqual(ev.get('event'), 'needs_you')
        self.assertTrue(box.consent(KILL, 'ask', 'r'))
        box._emit = lambda ev: None
        box.hold_s = 0.05
        self.assertIsNone(box.consent(KILL, 'ask', 'r'))

    def test_a_kind_yes_still_covers_every_spelling(self):
        box, cards = self._inbox()
        up = ['docker', 'compose', 'up']
        self.assertTrue(box.consent(up, 'ask', 'r'))
        self.assertTrue(box.consent(up, 'ask', 'r'))
        self.assertEqual(len(cards), 1)


if __name__ == '__main__':
    unittest.main()
