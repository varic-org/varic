"""A finished ticket whose work never reached GitHub says so, and can be delivered again.

The runner moves a ticket to `done` when the work is committed, BEFORE it pushes. A push
that was then refused failed the job (`error_kind=delivery`) and left the ticket `done`
with nothing on it: the board counted it shipped and nothing offered a retry.

Also here: what a ticket's dollar figure means (`cost_basis`), and what a ship that only
moved a branch in the person's own folder says about itself (`ship_note`).

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_delivery_truth
"""

import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, tag
from django.utils import timezone

from ..factories import mkproject
from ..models import DevToolsTicket, Run, RunJob, RunnerToken, RunSession

PUSH_REFUSED = (
    'git push of runner/feat/s1 failed: remote: Invalid username or token.\nfatal: denied'
)
PR = 'https://github.com/o/r/pull/7'


class _Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('dt-user', 'dt@t.com', 'pw')
        self.project = mkproject(owner=self.user, name='dt', default_branch='main')
        RunnerToken.objects.create(project=self.project, token='tok-dt')
        self.client.force_login(self.user)
        self.stream = RunSession.objects.create(
            project=self.project,
            owner=self.user,
            auto_close=False,
            name='Checkout',
            base_branch='runner/feat/s1',
        )

    def ticket(self, tid, status='done', stream=True, what='Add subtract to calc'):
        return DevToolsTicket.objects.create(
            id=tid,
            agent='',
            type='feature',
            status=status,
            prerequisites=[],
            what_to_do=what,
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
            stream=self.stream if stream else None,
        )

    def job(self, ticket, status, kind='', message='', pr_url='', model='claude-sonnet-5-5'):
        run = Run.objects.create(
            owner=self.user,
            project=self.project,
            session=ticket.stream,
            status=status,
            error_kind=kind,
            error_message=message,
            harness_config={'worker_model': model},
        )
        return RunJob.objects.create(
            run=run,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=status,
            error_kind=kind,
            error_message=message,
            pr_url=pr_url,
            completed_at=timezone.now(),
        )

    def row(self, tid):
        rows = self.client.get(f'/api/devtools/tickets/?project_id={self.project.id}').json()
        return next(r for r in rows if r['id'] == tid)

    def runner(self, method, path, body=None, **params):
        call = getattr(self.client, method)
        kwargs = {'HTTP_AUTHORIZATION': 'Bearer tok-dt'}
        if method == 'post':
            return call(path, data=json.dumps(body), content_type='application/json', **kwargs)
        return call(path, params, **kwargs)


@tag('desktop')
class TheTicketRowTellsTheTruthTests(_Base):
    def test_a_done_ticket_whose_push_was_refused_says_so(self):
        self.job(self.ticket('S1-001'), 'failed', 'delivery', PUSH_REFUSED)
        row = self.row('S1-001')
        self.assertEqual(row['status'], 'done')
        self.assertEqual(row['delivery_state'], 'failed')
        self.assertIn('Invalid username or token', row['delivery_note'])
        self.assertNotIn('\n', row['delivery_note'])

    def test_a_delivered_ticket_and_one_never_run_say_theirs(self):
        self.job(self.ticket('S1-001'), 'done', pr_url=PR)
        self.ticket('S1-002', status='todo')
        self.assertEqual(self.row('S1-001')['delivery_state'], 'delivered')
        self.assertEqual(self.row('S1-002')['delivery_state'], '')

    def test_a_done_ticket_whose_run_is_still_going_is_waiting_to_be_delivered(self):
        ticket = self.ticket('S1-001')
        self.job(ticket, 'failed', 'delivery', PUSH_REFUSED)
        self.job(ticket, 'running')
        row = self.row('S1-001')
        self.assertEqual((row['delivery_state'], row['delivery_note']), ('pending', ''))
        self.job(self.ticket('S1-002', status='in_progress'), 'running')
        self.assertEqual(self.row('S1-002')['delivery_state'], '')

    def test_a_later_run_on_the_same_workstream_delivered_the_branch_for_both(self):
        """One workstream, one branch: the next ticket's push carried the first one's commits."""
        self.job(self.ticket('S1-001'), 'failed', 'delivery', PUSH_REFUSED)
        self.job(self.ticket('S1-002'), 'done', pr_url=PR)
        self.assertEqual(self.row('S1-001')['delivery_state'], 'delivered')

    def test_a_run_that_failed_for_another_reason_is_not_a_delivery_failure(self):
        self.job(self.ticket('S1-001', status='blocked'), 'failed', 'agent', 'worker crashed')
        self.assertEqual(self.row('S1-001')['delivery_state'], '')

    def test_the_stream_counts_what_was_not_delivered(self):
        self.job(self.ticket('S1-001'), 'failed', 'delivery', PUSH_REFUSED)
        streams = self.client.get(f'/api/devtools/streams/?project_id={self.project.id}').json()
        self.assertEqual(streams[0]['undelivered_count'], 1)


@tag('desktop')
class RetryDeliveryTests(_Base):
    def retry(self, tid):
        return self.client.post(
            f'/api/devtools/tickets/{tid}/retry-delivery/?project_id={self.project.id}'
        )

    def claim(self, caps='user-branch,deliver'):
        return self.runner('get', '/api/devtools/runner/next-merge-op/', caps=caps)

    def result(self, **body):
        return self.runner(
            'post',
            '/api/devtools/runner/merge-op-result/',
            {'stream_id': self.stream.id, 'op': 'deliver', **body},
        )

    def test_retry_queues_a_delivery_and_never_a_new_run(self):
        self.job(self.ticket('S1-001'), 'failed', 'delivery', PUSH_REFUSED)
        resp = self.retry('S1-001')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['id'], 'S1-001')
        self.stream.refresh_from_db()
        self.assertEqual(self.stream.merge_state, 'delivering')
        self.assertEqual(RunJob.objects.count(), 1)
        self.assertEqual(DevToolsTicket.objects.get(id='S1-001').status, 'done')

    def test_the_runner_is_handed_what_it_needs_to_push_and_open_the_pr(self):
        self.job(self.ticket('S1-001'), 'failed', 'delivery', PUSH_REFUSED)
        self.job(self.ticket('S1-002', what='Say so in the README'), 'failed', 'delivery', 'x')
        self.retry('S1-001')
        op = self.claim().json()
        self.assertEqual(op['op'], 'deliver')
        self.assertEqual(op['base_branch'], 'runner/feat/s1')
        self.assertEqual(op['default_branch'], 'main')
        self.assertEqual(op['delivery_mode'], 'pr')
        self.assertEqual(op['ticket_ids'], ['S1-001', 'S1-002'])
        self.assertEqual(op['ticket_titles'], ['Add subtract to calc', 'Say so in the README'])

    def test_a_runner_that_cannot_deliver_is_not_handed_the_op(self):
        self.job(self.ticket('S1-001'), 'failed', 'delivery', PUSH_REFUSED)
        self.retry('S1-001')
        self.assertEqual(self.claim(caps='user-branch').status_code, 204)

    def test_a_delivered_retry_settles_the_job_the_run_and_the_ticket(self):
        job = self.job(self.ticket('S1-001'), 'failed', 'delivery', PUSH_REFUSED)
        self.retry('S1-001')
        self.claim()
        self.assertEqual(self.result(outcome='delivered', pr_url=PR).status_code, 200)
        job.refresh_from_db()
        self.assertEqual((job.status, job.error_kind, job.pr_url), ('done', '', PR))
        self.assertEqual((job.run.status, job.run.error_kind, job.run.pr_url), ('done', '', PR))
        row = self.row('S1-001')
        self.assertEqual((row['delivery_state'], row['pr_url']), ('delivered', PR))
        self.stream.refresh_from_db()
        self.assertEqual(self.stream.merge_state, 'idle')

    def test_a_retry_that_fails_again_keeps_the_ticket_failed_with_the_new_reason(self):
        self.job(self.ticket('S1-001'), 'failed', 'delivery', PUSH_REFUSED)
        self.retry('S1-001')
        self.claim()
        self.result(outcome='failed', note='git push of runner/feat/s1 failed: 403 forbidden')
        row = self.row('S1-001')
        self.assertEqual(row['delivery_state'], 'failed')
        self.assertIn('403 forbidden', row['delivery_note'])
        self.stream.refresh_from_db()
        self.assertEqual(self.stream.merge_state, 'idle')

    def test_what_cannot_be_retried_is_refused_in_words(self):
        self.job(self.ticket('S1-001'), 'done', pr_url=PR)
        self.assertEqual(self.retry('S1-001').status_code, 409)
        self.job(self.ticket('G1-001', stream=False), 'failed', 'delivery', PUSH_REFUSED)
        resp = self.retry('G1-001')
        self.assertEqual(resp.status_code, 409)
        self.assertIn('workstream', resp.json()['detail'])
        self.assertEqual(self.retry('NOPE-1').status_code, 404)

    def test_a_second_retry_while_one_is_running_is_refused(self):
        self.job(self.ticket('S1-001'), 'failed', 'delivery', PUSH_REFUSED)
        self.retry('S1-001')
        self.assertEqual(self.retry('S1-001').status_code, 409)


@tag('desktop')
class CostBasisTests(_Base):
    """`model_access` is how the project pays for CLAUDE. A ticket that ran on another
    vendor's key was billed per use whatever that field says."""

    def basis(self, model, subscription):
        self.job(self.ticket('S1-001'), 'done', model=model)
        with patch('devtools.api._spends_subscription', return_value=subscription):
            return self.row('S1-001')['cost_basis']

    def test_a_claude_run_on_the_subscription_is_plan_usage(self):
        self.assertEqual(self.basis('claude-sonnet-5-5', True), 'plan')

    def test_an_openai_run_is_spend_even_where_the_project_says_subscription(self):
        self.assertEqual(self.basis('gpt-6.1-terra', True), 'spend')

    def test_a_claude_run_on_an_api_key_is_spend(self):
        self.assertEqual(self.basis('claude-sonnet-5-5', False), 'spend')

    def test_a_ticket_that_never_ran_has_none(self):
        self.ticket('S1-009', status='todo')
        self.assertEqual(self.row('S1-009')['cost_basis'], '')


@tag('desktop')
class ShipNoteTests(_Base):
    def ship(self, note):
        self.stream.merge_state = RunSession.MergeState.SHIPPING
        self.stream.save(update_fields=['merge_state'])
        self.runner(
            'post',
            '/api/devtools/runner/merge-op-result/',
            {'stream_id': self.stream.id, 'op': 'ship', 'outcome': 'shipped', 'note': note},
        )
        streams = self.client.get(
            f'/api/devtools/streams/?project_id={self.project.id}&include_closed=true'
        ).json()
        return next(s for s in streams if s['id'] == self.stream.id)

    def test_a_ship_that_stayed_on_this_computer_says_so_and_names_the_open_pr(self):
        self.job(self.ticket('S1-001'), 'done', pr_url=PR)
        out = self.ship(
            'Shipped on this computer only: main is 1 commit ahead of origin/main and was '
            'not pushed.'
        )
        self.assertEqual(out['merge_state'], 'shipped')
        self.assertIn('1 commit ahead of origin/main', out['ship_note'])
        self.assertIn(PR, out['ship_note'])
        self.assertIn('was not merged by this ship', out['ship_note'])

    def test_a_ship_that_reached_the_remote_has_no_note(self):
        self.job(self.ticket('S1-001'), 'done', pr_url=PR)
        self.assertEqual(self.ship('')['ship_note'], '')
