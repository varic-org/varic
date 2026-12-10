"""Inline code re-written by the agent is one ask, not five (run 4, 2026-12-10): a re-spelling
waits on the open card, a no covers every re-spelling, a yes is the exact text only.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_spellings -v
"""

from __future__ import annotations

import unittest

from setup_engine import spellings
from setup_engine.inbox import Inbox

BASE = ['docker', 'compose', 'exec', 'django', 'python', 'manage.py', 'shell', '-c']
ONE = [*BASE, 'from u import U; U.objects.create(email="a@b.c")']
TWO = [*BASE, 'from u.models import U\nU.objects.create_user("a@b.c")']


def _box(hold=0.05):
    box = Inbox(hold_s=hold)
    box.root = '/work/app'
    cards = []
    box._emit = lambda ev: cards.append(ev) if ev.get('event') == 'needs_you' else None
    return box, cards


class ShapeTest(unittest.TestCase):
    def test_code_is_masked_and_the_command_kept(self):
        self.assertEqual(spellings.shape(ONE), spellings.shape(TWO))
        self.assertTrue(spellings.shape(ONE).endswith('shell -c <code>'))
        self.assertFalse(spellings.masked(['npm', 'ci']))

    def test_two_shell_scripts_are_two_actions(self):
        self.assertFalse(spellings.masked(['bash', '-lc', 'docker volume rm x; echo y']))

    def test_another_program_is_another_shape(self):
        other = ['docker', 'compose', 'exec', 'worker', 'python', '-c', 'print(1); print(2)']
        self.assertNotEqual(spellings.shape(ONE), spellings.shape(other))


class RespellTest(unittest.TestCase):
    def test_a_rewrite_while_the_card_is_open_puts_up_no_second_card(self):
        box, cards = _box()
        self.assertIsNone(box.consent(ONE, 'ask', 'inline code'))
        self.assertIsNone(box.consent(TWO, 'ask', 'inline code'))
        self.assertEqual(len(cards), 1)
        said = spellings.on_hold(box, TWO, 'inline code')
        self.assertIn('still open', said)
        self.assertIn(' '.join(ONE), said)

    def test_the_first_spelling_is_told_its_card_is_exact(self):
        box, _ = _box()
        box.consent(ONE, 'ask', 'inline code')
        said = spellings.on_hold(box, ONE, 'inline code')
        self.assertIn('exact command', said)
        self.assertNotIn('every spelling', said)

    def test_a_no_covers_every_rewrite(self):
        box, cards = _box()
        box.consent(ONE, 'ask', 'inline code')
        box.answer(cards[0]['ask']['id'], 'no')
        self.assertFalse(box.consent(TWO, 'ask', 'inline code'))
        self.assertEqual(len(cards), 1)

    def test_a_late_yes_is_the_exact_text_and_runs_once(self):
        box, cards = _box()
        box.consent(ONE, 'ask', 'inline code')
        box.answer(cards[0]['ask']['id'], 'yes')
        told = box.take()
        self.assertIn('EXACT command only', told)
        self.assertNotIn('every spelling', told)
        self.assertTrue(box.consent(ONE, 'ask', 'inline code'))
        # A rewrite after the yes is a new question, never covered by it.
        self.assertIsNone(box.consent(TWO, 'ask', 'inline code'))
        self.assertEqual(len(cards), 2)

    def test_a_kind_still_covers_every_spelling(self):
        box, cards = _box()
        box.consent(['docker', 'compose', 'up', '-d'], 'ask', 'r')
        box.answer(cards[0]['ask']['id'], 'yes')
        self.assertIn('every spelling', box.take())


if __name__ == '__main__':
    unittest.main()
