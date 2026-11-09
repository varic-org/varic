"""FIX 2, cloud half: a blocked ticket must carry its reason where a human actually looks.

S19-001 went `blocked` with `last_run_note` empty. The real cause ("Could not create
worktree … already exists") existed only on the RunJob row, so from the board it was a
ticket that stopped for no stated reason and diagnosing it took a database dig.

The wording is mirrored in orchestrator/queue/__init__.py::blocked_note — the local twin's tests
live in orchestrator.tests.test_blocked_reason.
"""

import json

from django.contrib.auth.models import User
from django.test import TestCase

from devtools.api import _blocked_note
from devtools.models import DevToolsTicket, Run, RunJob, RunnerToken

from ..factories import mkproject


class BlockedNoteWordingTests(TestCase):
    """The string itself: short, human, never a traceback, never a secret."""

    def test_it_leads_with_the_kind_and_the_reason(self):
        self.assertEqual(
            _blocked_note('infra', "Could not create worktree: fatal: '/tmp/x' already exists"),
            "⚠ Run failed (infra): Could not create worktree: fatal: '/tmp/x' already exists",
        )

    def test_a_traceback_is_collapsed_to_one_readable_line(self):
        note = _blocked_note(
            'infra',
            'Traceback (most recent call last):\n  File "a.py"\n    boom()\nRuntimeError: it broke',
        )
        self.assertNotIn('\n', note)
        self.assertIn('RuntimeError: it broke', note)

    def test_it_is_never_empty_even_when_the_runner_says_nothing(self):
        self.assertEqual(_blocked_note('', ''), '⚠ Run failed — the runner reported no reason.')
        self.assertEqual(
            _blocked_note('infra', ''), '⚠ Run failed — the runner reported no reason (infra).'
        )

    def test_credentials_never_reach_the_board(self):
        note = _blocked_note('infra', 'fatal: https://x:ghp_' + 'a' * 30 + '@github.com/o/r denied')
        self.assertNotIn('ghp_', note)
        self.assertIn('***@', note)

    def test_it_fits_the_column_300_chars(self):
        note = _blocked_note('infra', 'x' * 5000)
        self.assertLessEqual(len(note), 300)
        self.assertTrue(note.endswith('…'))


class BlockedTicketCarriesTheReasonTests(TestCase):
    """The end-to-end shape: a failing job leaves a non-empty, readable reason on the ticket."""

    def setUp(self):
        self.user = User.objects.create(username='u1')
        self.project = mkproject(harness=None, owner=self.user, name='p', github_repo='octo/hello')
        self.token = RunnerToken.objects.create(project=self.project)
        self.run = Run.objects.create(
            owner=self.user, project=self.project, status=Run.Status.RUNNING
        )

    def _job(self, tid='T-1', ticket_status='in_progress', note=''):
        ticket = DevToolsTicket.objects.create(
            id=tid,
            project=self.project,
            owner=self.user,
            status=ticket_status,
            what_to_do='do',
            acceptance_criteria='ac',
            last_run_note=note,
        )
        return RunJob.objects.create(
            run=self.run,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.RUNNING,
        )

    def _complete(self, job, payload):
        return self.client.post(
            f'/api/devtools/runner/jobs/{job.id}/complete/',
            data=json.dumps(payload),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token.token}',
        )

    def test_a_failed_job_leaves_a_readable_reason_on_the_ticket(self):
        job = self._job()
        resp = self._complete(
            job,
            {
                'status': 'failed',
                'error_kind': 'infra',
                'error_message': "Could not create worktree: fatal: '/tmp/varic-worktree-7' "
                'already exists',
            },
        )
        self.assertEqual(resp.status_code, 200)
        job.ticket.refresh_from_db()
        self.assertEqual(job.ticket.status, 'blocked')
        self.assertTrue(job.ticket.last_run_note, 'a blocked ticket with no reason is the bug')
        self.assertIn('already exists', job.ticket.last_run_note)

    def test_even_a_reasonless_failure_says_something(self):
        job = self._job()
        self._complete(job, {'status': 'failed'})
        job.ticket.refresh_from_db()
        self.assertIn('no reason', job.ticket.last_run_note)

    def test_a_richer_note_the_runner_already_set_is_not_clobbered(self):
        """The runner PATCHes per-ticket notes BEFORE completing the job, which also moves
        the ticket out of in_progress. That wording is more specific — it must survive."""
        job = self._job(ticket_status='blocked', note='⚠ Ticket-level detail')
        self._complete(job, {'status': 'failed', 'error_kind': 'infra', 'error_message': 'generic'})
        job.ticket.refresh_from_db()
        self.assertEqual(job.ticket.last_run_note, '⚠ Ticket-level detail')

    def test_success_writes_no_reason(self):
        job = self._job()
        self._complete(job, {'status': 'done'})
        job.ticket.refresh_from_db()
        self.assertEqual(job.ticket.status, 'done')
        self.assertEqual(job.ticket.last_run_note, '')

    def test_the_note_never_exceeds_the_column(self):
        job = self._job()
        self._complete(
            job, {'status': 'failed', 'error_kind': 'infra', 'error_message': 'x' * 4000}
        )
        job.ticket.refresh_from_db()
        self.assertLessEqual(len(job.ticket.last_run_note), 300)
