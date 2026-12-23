"""A finished ticket whose work never reached GitHub says so.

The runner moves a ticket to `done` when the work is committed, BEFORE it pushes. A push
that was then refused failed the job (`error_kind=delivery`) and left the ticket `done`
with nothing on it: the board counted it shipped.

Also here: what a ticket's dollar figure means (`cost_basis`).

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
        rows = self.client.get(
            '/api/devtools/runner/tickets/', HTTP_AUTHORIZATION='Bearer tok-dt'
        ).json()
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
