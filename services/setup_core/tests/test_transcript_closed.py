"""Nothing is left "waiting for your answer" once setup finished or stopped (R439 §6): an ask
the run withdrew, a pause, and a finished verdict all close what was open.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_transcript_closed -v
"""

from __future__ import annotations

import unittest

from setup_core import transcript as tx

ASK = {'id': 'ask-1', 'kind': 'permission', 'name': 'docker compose up', 'question': 'Start?'}


def build(*events):
    out: list = []
    for ev in events:
        tx.add(out, tx.wire(ev))
    return out


class ClosedAskTest(unittest.TestCase):
    def test_a_withdrawn_ask_is_no_longer_pending_and_is_not_an_answer(self):
        t = build(
            {'event': 'needs_you', 'ask': ASK},
            {'event': 'ask_closed', 'id': 'ask-1', 'why': 'finished'},
        )
        self.assertEqual(tx.pending(t), [])
        self.assertEqual(t[-1], {'kind': 'ask_closed', 'id': 'ask-1', 'why': 'finished'})
        self.assertNotIn('Answers you got', tx.digest(t))

    def test_a_command_auto_ran_is_kept_for_a_reload(self):
        t = build({'event': 'auto_allowed', 'name': 'docker compose up', 'key': 'containers'})
        self.assertEqual(t, [{'kind': 'auto', 'name': 'docker compose up', 'key': 'containers'}])

    def test_a_pause_keeps_the_question_answerable_and_a_stop_closes_it(self):
        t = build({'event': 'needs_you', 'ask': ASK}, {'event': 'paused', 'digest': ''})
        self.assertEqual(tx.pending(t), [ASK])
        self.assertEqual(tx.pending(t + build({'event': 'stopped', 'digest': ''})), [])

    def test_an_older_box_waiting_over_a_verified_result_is_done_with_nothing_open(self):
        t = build(
            {'event': 'you_said', 'text': 'go'},
            {'event': 'needs_you', 'ask': ASK},
            {'event': 'waiting', 'pending': [ASK], 'outcome': {'verified': True}},
        )
        self.assertEqual(tx.pending(t), [])
        self.assertEqual(tx.state(t, running=True), tx.DONE)

    def test_a_question_asked_after_the_result_stays_open(self):
        later = {**ASK, 'id': 'ask-2'}
        t = build(
            {'event': 'needs_you', 'ask': ASK},
            {'event': 'done', 'outcome': {'verified': True}},
            {'event': 'needs_you', 'ask': later},
        )
        self.assertEqual(tx.pending(t), [later])


if __name__ == '__main__':
    unittest.main()
