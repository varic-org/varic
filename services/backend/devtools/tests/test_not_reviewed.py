"""A finished ticket whose review could not run says it was not reviewed.

The runner delivers such a ticket (a review is advisory) and reports why no reviewer
reached a verdict on the same PATCH that moves it to `done`. Until this the fact stayed in
the runner's log: the ticket read plain Done, with a cost and a summary, exactly like a
reviewed one. It is still done and still counted done; the row and its workstream say the
rest.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_not_reviewed
"""

import json

from django.contrib.auth.models import User
from django.test import TestCase, tag

from .. import ticket_stop
from ..factories import mkproject
from ..models import DevToolsTicket, RunnerToken, RunSession

WHY = (
    'Google says this key has no quota for this (429) — its plan does not include this '
    'model (limit 0). Retrying will not help. In Google’s words: “Quota exceeded for metric: '
    'generativelanguage.googleapis.com/generate_content_free_tier_input_token_count, '
    'limit: 0, model: gemini-3.1-pro. Quota exceeded for metric: generativelanguage.'
    'googleapis.com/generate_content_free_tier_requests, limit: 0, model: gemini-3.1-pro”'
)


@tag('desktop')
class NotReviewedTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('nr-user', 'nr@t.com', 'pw')
        self.project = mkproject(owner=self.user, name='nr', default_branch='main')
        RunnerToken.objects.create(project=self.project, token='tok-nr')
        self.client.force_login(self.user)
        self.stream = RunSession.objects.create(
            project=self.project, owner=self.user, auto_close=False, name='Checkout'
        )

    def ticket(self, tid, status='in_progress'):
        return DevToolsTicket.objects.create(
            id=tid,
            type='feature',
            status=status,
            prerequisites=[],
            what_to_do='Add subtract to calc',
            acceptance_criteria=[],
            owner=self.user,
            project=self.project,
            stream=self.stream,
        )

    def report(self, tid, **body):
        return self.client.patch(
            f'/api/devtools/runner/tickets/{tid}/',
            data=json.dumps(body),
            content_type='application/json',
            HTTP_AUTHORIZATION='Bearer tok-nr',
        )

    def done(self, tid, **body):
        body = {'current_status': 'in_progress', 'new_status': 'done', **body}
        return self.report(tid, **body)

    def row(self, tid):
        rows = self.client.get(f'/api/devtools/tickets/?project_id={self.project.id}').json()
        return next(r for r in rows if r['id'] == tid)

    def streams(self):
        return self.client.get(f'/api/devtools/streams/?project_id={self.project.id}').json()

    def test_the_runners_reason_is_kept_whole_and_served_on_a_done_ticket(self):
        self.ticket('S1-001')
        resp = self.done('S1-001', last_run_note='did the thing', review_note=WHY)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['review_note'], WHY)
        row = self.row('S1-001')
        self.assertEqual(row['status'], 'done')
        self.assertEqual(row['review_note'], WHY)
        self.assertEqual(row['last_run_note'], 'did the thing')
        self.assertEqual(DevToolsTicket.objects.get(id='S1-001').review_note, WHY)

    def test_a_reviewed_ticket_and_an_older_runner_say_nothing(self):
        self.ticket('S1-001')
        self.ticket('S1-002')
        self.done('S1-001', review_note='')
        self.done('S1-002')  # a runner that predates the field
        self.assertEqual(self.row('S1-001')['review_note'], '')
        self.assertEqual(self.row('S1-002')['review_note'], '')

    def test_the_workstream_still_counts_it_done_and_counts_it_not_reviewed(self):
        self.ticket('S1-001')
        self.ticket('S1-002')
        self.ticket('S1-003', status='ready')
        self.done('S1-001', review_note='reviewer persona not available')
        self.done('S1-002', review_note='')
        (stream,) = self.streams()
        self.assertEqual(stream['done_count'], 2)
        self.assertEqual(stream['ticket_count'], 3)
        self.assertEqual(stream['unreviewed_count'], 1)

    def test_only_a_done_ticket_reads_as_not_reviewed(self):
        ticket = self.ticket('S1-001', status='blocked')
        DevToolsTicket.objects.filter(id=ticket.id).update(review_note='stale')
        self.assertEqual(self.row('S1-001')['review_note'], '')
        self.assertEqual(self.streams()[0]['unreviewed_count'], 0)

    def test_reset_clears_it_with_the_block_reason(self):
        ticket = self.ticket('S1-001', status='blocked')
        DevToolsTicket.objects.filter(id=ticket.id).update(review_note='stale', last_run_note='⚠')
        resp = self.client.patch(
            f'/api/devtools/tickets/S1-001/?project_id={self.project.id}',
            data=json.dumps({'current_status': 'blocked', 'new_status': 'ready'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        ticket.refresh_from_db()
        self.assertEqual((ticket.review_note, ticket.last_run_note), ('', ''))

    def test_a_note_longer_than_the_column_is_cut_not_refused(self):
        self.ticket('S1-001')
        resp = self.done('S1-001', review_note='x' * 900, last_run_note='y' * 900)
        self.assertEqual(resp.status_code, 200)
        ticket = DevToolsTicket.objects.get(id='S1-001')
        self.assertEqual((len(ticket.review_note), len(ticket.last_run_note)), (600, 600))


@tag('desktop')
class WhatToPressTests(TestCase):
    """The blocked panel offers Reset, then Run. A stop's reason says so."""

    def test_a_stop_settled_here_says_reset_then_run(self):
        self.assertEqual(
            ticket_stop.note(ticket_stop.STOPPED_MESSAGE),
            '⚠ Stopped by you. Reset, then Run, to try again.',
        )
        self.assertTrue(
            ticket_stop.note(ticket_stop.OLD_RUNNER_MESSAGE).endswith(
                'is recorded. Reset, then Run, to try again.'
            )
        )
