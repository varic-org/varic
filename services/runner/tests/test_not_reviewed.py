"""A ticket whose review could not run is delivered, and says it was not reviewed.

A real run (2026-10-06): the "Claude + Gemini" crew, the Gemini review model out of quota.
The runner logged "Bughunter review: failed (...) — proceeding UNVERIFIED." and the ticket
reached Done reading exactly like a reviewed one. A review stays advisory — the ticket is
still delivered — and the fact now travels with it: on the ticket's done report, in the
pull request, and in the log, for a review that errored and for one that never started
because the reviewer's persona is not on this runner.

A run a vendor or a person ended teaches nothing about the code, so it leaves no lesson.

Run: python3 -m unittest runner.tests.test_not_reviewed
"""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner import main  # noqa: E402
from runner.tests.test_chain import MODEL_CONFIG, TICKET, _batch, _Drive, _ok_result  # noqa: E402

review_gate = main._seam_module('review_gate')
stop = main._stop_mod
supervise = stop.supervise

QUOTA = (
    'Google says this key has no quota for this (429) — its plan does not include this '
    'model (limit 0). Retrying will not help. In Google’s words: “Quota exceeded for metric: '
    'generativelanguage.googleapis.com/generate_content_free_tier_requests, limit: 0, '
    'model: gemini-3.1-pro”'
)


def _unavailable(stage='bughunter'):
    """What `review._bughunter_review` raises when its CLI was ended by the vendor."""
    cause = supervise.RunInterrupted(supervise.PROVIDER, QUOTA)
    exc = review_gate.ReviewUnavailable(f'{stage} review errored: {cause!r}')
    exc.__cause__ = cause
    return exc


class _Chain(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.patched = []

    def _run(self, config=None, batch=None, **over):
        shared = main.SharedState()

        def patch_status(tid, status, *a, **kw):
            self.patched.append((tid, status, kw))

        over.setdefault('_patch_ticket_status', patch_status)
        out = io.StringIO()
        cfg = {**MODEL_CONFIG, **(config or {})}
        with _Drive(**over), contextlib.redirect_stdout(out):
            main.run_chain(
                ['T-1'], _batch(self.tmp.name, model_config=cfg, **(batch or {})), shared
            )
        return shared, out.getvalue()

    def _done(self):
        (report,) = [kw for _tid, status, kw in self.patched if status == 'done']
        return report


class ReviewThatCouldNotRunTest(_Chain):
    def test_the_ticket_is_still_delivered_and_carries_the_vendors_reason(self):
        shared, log = self._run(_bughunter_review=mock.Mock(side_effect=_unavailable()))
        self.assertEqual(shared.done_ids, ['T-1'])
        self.assertEqual(shared.blocked_ids, [])
        self.assertEqual(self._done()['review_note'], QUOTA)
        self.assertEqual(shared.review_notes, {'T-1': QUOTA})
        self.assertIn('proceeding UNVERIFIED', log)

    def test_a_reviewed_ticket_says_so_by_sending_an_empty_note(self):
        shared, _ = self._run()
        self.assertEqual(self._done()['review_note'], '')
        self.assertEqual(shared.review_notes, {})

    def test_a_review_that_went_silent_says_that(self):
        said = 'No progress for 15 minutes: the pi CLI printed nothing in that time.'
        exc = review_gate.ReviewUnavailable('bughunter review errored')
        exc.__cause__ = supervise.RunInterrupted(supervise.STALLED, said)
        shared, _ = self._run(_bughunter_review=mock.Mock(side_effect=exc))
        self.assertEqual(shared.done_ids, ['T-1'])
        self.assertEqual(self._done()['review_note'], said)

    def test_a_review_that_timed_out_says_that(self):
        exc = review_gate.ReviewUnavailable('bughunter review timed out on T-1')
        exc.__cause__ = main.subprocess.TimeoutExpired('claude', 180)
        self._run(_bughunter_review=mock.Mock(side_effect=exc))
        self.assertEqual(self._done()['review_note'], 'the reviewer did not answer in time')

    def test_a_dead_review_sign_in_says_that_without_the_reply(self):
        exc = review_gate.ReviewCredentialFailure(
            'the review model answered with a credential failure instead of a review — '
            "this project's sign-in for m is dead. Reply: 401 sk-ant-oat01-LEAK"
        )
        self._run(_bughunter_review=mock.Mock(side_effect=exc))
        note = self._done()['review_note']
        self.assertIn("this project's sign-in for m is dead", note)
        self.assertNotIn('LEAK', note)

    def test_a_missing_reviewer_persona_is_loud_and_is_on_the_ticket(self):
        shared, log = self._run(_BUGHUNTER_PERSONA=None)
        self.assertEqual(shared.done_ids, ['T-1'])
        self.assertEqual(self._done()['review_note'], 'reviewer persona not available')
        self.assertIn(
            'Bughunter review: SKIPPED on T-1 (reviewer persona not available) — '
            'proceeding UNVERIFIED.',
            log,
        )

    def test_reviews_switched_off_on_the_runner_say_that(self):
        with mock.patch.dict(os.environ, {'VARIC_PERSONAS': '0'}):
            self._run(_BUGHUNTER_PERSONA=None)
        self.assertIn('VARIC_PERSONAS=0', self._done()['review_note'])

    def test_an_architecture_review_that_failed_is_named_as_that_stage(self):
        over = dict(
            _ARCHITECT_PERSONA='persona',
            _is_cross_cutting=lambda files: True,
            _architect_review=mock.Mock(side_effect=_unavailable('architect')),
        )
        shared, log = self._run(config={'arch_review': 'architect'}, **over)
        self.assertEqual(shared.done_ids, ['T-1'])
        self.assertEqual(self._done()['review_note'], f'Architecture review: {QUOTA}')
        self.assertIn('Architect review: failed', log)

    def test_a_missing_architect_persona_is_loud_too(self):
        over = dict(_ARCHITECT_PERSONA=None, _is_cross_cutting=lambda files: True)
        _, log = self._run(config={'arch_review': 'architect'}, **over)
        self.assertEqual(
            self._done()['review_note'], 'Architecture review: reviewer persona not available'
        )
        self.assertIn('Architect review: SKIPPED on T-1', log)

    def test_two_stages_failing_for_two_reasons_read_as_two_sentences(self):
        over = dict(
            _BUGHUNTER_PERSONA=None,
            _ARCHITECT_PERSONA='persona',
            _is_cross_cutting=lambda files: True,
            _architect_review=mock.Mock(side_effect=_unavailable('architect')),
        )
        self._run(config={'arch_review': 'architect'}, **over)
        self.assertEqual(
            self._done()['review_note'],
            f'reviewer persona not available. Architecture review: {QUOTA}',
        )

    def test_both_stages_failing_for_one_reason_say_it_once(self):
        over = dict(
            _ARCHITECT_PERSONA=None,
            _BUGHUNTER_PERSONA=None,
            _is_cross_cutting=lambda files: True,
        )
        self._run(config={'arch_review': 'architect'}, **over)
        self.assertEqual(self._done()['review_note'], 'reviewer persona not available')

    def test_the_note_fits_the_column_without_cutting_a_word(self):
        long = QUOTA.replace('limit: 0, ', 'limit: 0, ' + 'and another clause, ' * 40)
        exc = review_gate.ReviewUnavailable('x')
        exc.__cause__ = supervise.RunInterrupted(supervise.PROVIDER, long)
        self._run(_bughunter_review=mock.Mock(side_effect=exc))
        note = self._done()['review_note']
        self.assertLessEqual(len(note), 600)
        self.assertTrue(note.startswith('Google says this key has no quota'))
        self.assertTrue(note.endswith('…”'), note[-40:])


class PremapThatDidNotRunTest(_Chain):
    CFG = {'premap': 'sherlock'}

    def test_a_missing_sherlock_persona_is_loud_and_rides_the_run_note(self):
        _, log = self._run(config=self.CFG, _SHERLOCK_PERSONA=None)
        self.assertIn(
            'Sherlock pre-map: SKIPPED on T-1 (reviewer persona not available) — proceeding.', log
        )
        self.assertIn('pre-map: skipped (reviewer persona not available)', self._done()['note'])
        self.assertEqual(self._done()['review_note'], '', 'a pre-map is not a review')

    def test_a_pre_map_that_failed_rides_the_run_note(self):
        boom = mock.Mock(side_effect=supervise.RunInterrupted(supervise.PROVIDER, QUOTA))
        _, log = self._run(config=self.CFG, _SHERLOCK_PERSONA='p', _sherlock_premap=boom)
        self.assertIn('Sherlock pre-map failed', log)
        self.assertIn('pre-map: failed (Google says this key has no quota', self._done()['note'])

    def test_a_pre_map_that_ran_adds_nothing(self):
        self._run(config=self.CFG, _SHERLOCK_PERSONA='p', _sherlock_premap=lambda *a, **k: 'map')
        self.assertNotIn('pre-map', self._done()['note'])


class ReportTest(unittest.TestCase):
    def test_the_done_report_carries_the_review_note_and_a_long_run_note(self):
        with mock.patch.object(main.requests, 'patch') as patch:
            main._patch_ticket_status(
                'T-1', 'done', 'http://x', {}, note='n' * 700, review_note='not looked at'
            )
        sent = patch.call_args[1]['json']
        self.assertEqual(sent['review_note'], 'not looked at')
        self.assertEqual(len(sent['last_run_note']), 600)

    def test_a_report_that_is_not_about_a_review_does_not_name_one(self):
        with mock.patch.object(main.requests, 'patch') as patch:
            main._patch_ticket_status('T-1', 'blocked', 'http://x', {}, note='x')
        self.assertNotIn('review_note', patch.call_args[1]['json'])

    def test_the_batch_result_carries_the_notes_to_delivery(self):
        result = main.BatchResult(done=['T-1'], blocked=[], review_notes={'T-1': 'why'})
        self.assertEqual(result.review_notes, {'T-1': 'why'})
        self.assertEqual(main.BatchResult(done=[], blocked=[]).review_notes, {})


class PullRequestBodyTest(unittest.TestCase):
    def test_a_ticket_that_was_not_reviewed_says_so_under_its_bullet(self):
        _, body = main._pr_naming(
            ['T-1', 'T-2'],
            ['Add a thing', 'Fix a thing'],
            'feat/x-j1',
            review_notes={'T-2': 'reviewer persona not available'},
        )
        self.assertIn('- Add a thing\n', body)
        self.assertIn('- Fix a thing\n  - ⚠ Not reviewed: reviewer persona not available', body)

    def test_reviewed_tickets_leave_the_body_as_it_always_was(self):
        plain = main._pr_naming(['T-1'], ['Add a thing'], 'feat/x-j1')
        again = main._pr_naming(['T-1'], ['Add a thing'], 'feat/x-j1', review_notes={})
        self.assertEqual(again, plain)
        self.assertNotIn('Not reviewed', plain[1])


class NoLessonFromAnEndedRunTest(_Chain):
    """`capture_lessons` turns every blocked ticket into an "avoid" lesson. A quota wall,
    a stop and a stall say nothing about the code."""

    RB = dict(rb_capture=True, reasoningbank_mode='on')

    def _captured(self, **over):
        capture = mock.Mock()
        self._run(batch=self.RB, capture_lessons_for=capture, **over)
        return capture

    def test_a_vendor_refusal_leaves_no_lesson(self):
        def worker(*a, **kw):
            raise supervise.RunInterrupted(supervise.PROVIDER, QUOTA)

        with mock.patch.object(main.requests, 'patch'):
            self._captured(_run_worker=worker).assert_not_called()

    def test_a_stop_and_a_stall_leave_no_lesson(self):
        for kind in (supervise.STOPPED, supervise.STALLED):
            with self.subTest(kind=kind):

                def worker(*a, kind=kind, **kw):
                    raise supervise.RunInterrupted(kind, 'ended')

                with mock.patch.object(main.requests, 'patch'):
                    self._captured(_run_worker=worker).assert_not_called()

    def test_a_worker_that_could_not_start_leaves_no_lesson(self):
        infra = main.WorkerResult(
            ticket=dict(TICKET),
            status='BLOCKED',
            files=[],
            notes='no credential',
            metrics={},
            error_kind='infra',
            error_message='no credential',
        )
        self._captured(
            _run_worker=lambda *a, **kw: infra,
            _retry_blocked_ticket=lambda result, *a, **kw: result,
        ).assert_not_called()

    def test_a_ticket_the_agent_could_not_do_still_teaches(self):
        agent = main.WorkerResult(
            ticket=dict(TICKET),
            status='BLOCKED',
            files=[],
            notes='no changes produced',
            metrics={},
            error_kind='agent',
            error_message='no changes produced',
        )
        capture = self._captured(
            _run_worker=lambda *a, **kw: agent,
            _retry_blocked_ticket=lambda result, *a, **kw: result,
        )
        capture.assert_called_once()
        self.assertEqual(capture.call_args[0][4], 'blocked')

    def test_a_finished_ticket_still_teaches(self):
        capture = self._captured(_run_worker=lambda *a, **kw: _ok_result())
        capture.assert_called_once()
        self.assertEqual(capture.call_args[0][4], 'done')


class WhatToPressTest(unittest.TestCase):
    """The blocked panel offers Reset, then Run. The reason says so."""

    def test_a_stop_and_a_stall_say_reset_then_run(self):
        for kind in (supervise.STOPPED, supervise.STALLED):
            self.assertEqual(stop.press(kind), ' Reset, then Run, to try again.')

    def test_a_vendor_refusal_says_to_sort_it_out_first(self):
        self.assertEqual(
            stop.press(supervise.PROVIDER), ' After that: Reset, then Run, to try again.'
        )

    def test_the_note_keeps_the_advice_the_whole_quote_and_what_to_press(self):
        note = stop.note_for(QUOTA, stop.press(supervise.PROVIDER))
        self.assertEqual(note, f'⚠ {QUOTA} After that: Reset, then Run, to try again.')
        self.assertLessEqual(len(note), 600)


if __name__ == '__main__':
    unittest.main()
