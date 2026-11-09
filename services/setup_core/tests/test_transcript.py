"""The conversation as a page rebuilds it: one function, both planes.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_transcript -v
"""

from __future__ import annotations

import unittest

from setup_core import transcript as tx

ASK = {'id': 'ask-1', 'kind': 'question', 'question': 'Port?', 'recommended': '3000'}


def build(*events):
    out: list = []
    for ev in events:
        tx.add(out, tx.wire(ev))
    return out


class TranscriptTest(unittest.TestCase):
    def test_a_judged_outcome_goes_on_the_wire_as_the_terminal_frame_not_the_raw_answer(self):
        wired = tx.wire({'event': 'done', 'outcome': {'verified': True, 'raw': 'secret prose'}})
        self.assertNotIn('outcome', wired)
        self.assertTrue(wired['frame']['verified'])
        self.assertEqual(wired['frame']['kind'], 'done')

    def test_an_open_question_stays_pending_until_answered_and_a_stop_clears_it(self):
        t = build({'event': 'needs_you', 'ask': ASK})
        self.assertEqual(tx.pending(t), [ASK])
        self.assertEqual(
            tx.pending(
                build(
                    {'event': 'needs_you', 'ask': ASK},
                    {'event': 'answered', 'id': 'ask-1', 'value': '5174'},
                )
            ),
            [],
        )
        self.assertEqual(
            tx.pending(build({'event': 'needs_you', 'ask': ASK}, {'event': 'stopped'})), []
        )

    def test_the_state_follows_the_last_thing_that_happened(self):
        waiting = build(
            {'event': 'you_said', 'text': 'go'},
            {'event': 'needs_you', 'ask': ASK},
            {'event': 'waiting', 'outcome': None},
        )
        self.assertEqual(tx.state(waiting, running=True), tx.WAITING)
        # An older box says `waiting` after a turn that asked nothing: that is done, or the
        # page says "Waiting for your answer" over no question.
        asked_nothing = build({'event': 'you_said', 'text': 'go'}, {'event': 'waiting'})
        self.assertEqual(tx.state(asked_nothing, running=True), tx.DONE)
        self.assertEqual(
            tx.state(waiting + build({'event': 'you_said', 'text': 'more'}), True), tx.WORKING
        )
        self.assertEqual(tx.state(build({'event': 'paused', 'digest': 'd'}), False), tx.PAUSED)
        self.assertEqual(tx.state([], False), tx.IDLE)

    def test_a_retry_is_kept_where_it_happened_between_the_steps(self):
        """A reload draws "Adjusted the plan and tried again" in its place, not lost."""
        t = build(
            {'event': 'step_finished', 'id': 'pnpm i', 'state': 'failed'},
            {'event': 'fix_applied', 'action': 'correct_end_check', 'attempt': 1},
            {'event': 'step_finished', 'id': 'pnpm i', 'state': 'ok'},
        )
        self.assertEqual([e['kind'] for e in t], ['step', 'retry', 'step'])
        self.assertEqual(t[1]['attempt'], 1)
        self.assertEqual(tx.state(t[:2], running=True), tx.WORKING)

    def test_a_failed_step_keeps_its_exit_code_and_a_retry_its_kind(self):
        # Run 3: `curl` exit 7 read "didn't finish", and Varic's own retry "adjusted the plan".
        t: list = []
        tx.add(t, {'event': 'step_finished', 'id': 'curl x', 'state': 'failed', 'exit_code': 7})
        tx.add(t, {'event': 'fix_applied', 'action': 'correct_end_check', 'attempt': 1})
        self.assertEqual(t[0]['exit_code'], 7)
        self.assertEqual(t[1]['action'], 'correct_end_check')

    def test_it_is_bounded_in_entries(self):
        t = build(*({'event': 'said', 'text': str(n)} for n in range(tx.MAX_ENTRIES + 20)))
        self.assertEqual(len(t), tx.MAX_ENTRIES)
        self.assertEqual(t[-1]['text'], str(tx.MAX_ENTRIES + 19))

    def test_an_answer_to_a_gone_run_is_worded_from_its_question(self):
        t = build({'event': 'needs_you', 'ask': ASK})
        self.assertEqual(
            tx.answer_message(t, 'ask-1', '5174'), 'Your question "Port?" was answered: 5174'
        )

    def test_a_saved_secret_is_an_entry_by_name_only(self):
        t = build({'event': 'secret_saved', 'name': 'DATABASE_URL'})
        self.assertEqual(t, [{'kind': 'secret', 'name': 'DATABASE_URL'}])

    def test_a_secret_ask_answered_from_a_gone_run_never_quotes_a_value(self):
        ask = {'id': 'ask-2', 'kind': 'secret', 'question': 'Stripe key?', 'name': 'STRIPE_KEY'}
        t = build({'event': 'needs_you', 'ask': ask})
        self.assertEqual(tx.ask_of(t, 'ask-2'), ask)
        msg = tx.answer_message(t, 'ask-2', 'saved')
        self.assertIn('STRIPE_KEY', msg)
        self.assertIn('environment', msg)


if __name__ == '__main__':
    unittest.main()


class DigestTest(unittest.TestCase):
    """What a new run of the same conversation is told happened before -- built from the
    transcript, so a Stop, a crash or a lost frame never leaves it empty."""

    def test_it_carries_the_words_answers_secrets_and_verdict(self):
        history = build(
            {'event': 'you_said', 'text': 'fake the backend'},
            {'event': 'needs_you', 'ask': {**ASK, 'question': 'Which port for the fake backend?'}},
            {'event': 'answered', 'id': 'ask-1', 'value': '4001'},
            {'event': 'secret_saved', 'name': 'DATABASE_URL'},
            {'event': 'said', 'text': 'Started the fake backend on 4001.'},
            {'event': 'done', 'outcome': {'verified': True, 'app_url': 'http://localhost:4000'}},
            {'event': 'stopped'},
        )
        d = tx.digest(history)
        self.assertIn('fake the backend', d)
        self.assertIn('Which port for the fake backend? -> 4001', d)
        self.assertIn('DATABASE_URL', d)
        self.assertIn('Started the fake backend on 4001.', d)
        self.assertIn('verified', d)

    def test_an_empty_transcript_has_no_digest(self):
        self.assertEqual(tx.digest([]), '')
