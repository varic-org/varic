"""Lease-expired work RETRIES — it never silently parks.

`reap_expired_runs` used to reset an expired ticket to 'ready', but both claim
endpoints select only 'queued', so "the runner will claim it again" (the comment's own
words) was false: a laptop that slept parked its ticket forever, invisibly. These pin
the fix — the reaper requeues to 'queued', the transition is legal, and the very next
claim poll actually picks the work back up.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_reaper_requeue
"""

import os
from datetime import timedelta
from unittest import mock

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from devtools.models import DevToolsTicket, Run, RunJob, RunnerToken
from devtools.tasks.runs import MAX_TICKET_ATTEMPTS, _requeue_expired, reap_expired_runs

from ..factories import mkproject

V1_PATH = '/api/devtools/runner/next-job/'


@tag('desktop')
class RequeueTransitionTests(TestCase):
    def test_in_progress_to_queued_is_legal(self):
        """The lease-expiry reaper's edge. Without it the requeue would be the one
        status write in the app that violates the ticket state machine."""
        self.assertTrue(
            DevToolsTicket.is_legal_transition(
                DevToolsTicket.Status.IN_PROGRESS, DevToolsTicket.Status.QUEUED
            )
        )


@override_settings(CREDENTIAL_RUN_GATE_ENFORCED=False)
@tag('desktop')
class ExpiredLeaseRequeueTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='dev')
        self.project = mkproject(harness_id='claude', owner=self.user, name='p', github_repo='o/r')
        self.token = RunnerToken.objects.create(project=self.project)

    def _expired_job(self, ticket_id='T-1'):
        ticket = DevToolsTicket.objects.create(
            id=ticket_id,
            project=self.project,
            owner=self.user,
            status='in_progress',
            what_to_do='do',
            acceptance_criteria=['ac'],
        )
        run = Run.objects.create(owner=self.user, project=self.project, status=Run.Status.RUNNING)
        job = RunJob.objects.create(
            run=run,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.RUNNING,
            lease_expires_at=timezone.now() - timedelta(minutes=1),
        )
        return ticket, run, job

    def test_expired_lease_requeues_ticket_job_and_run(self):
        ticket, run, job = self._expired_job()
        reap_expired_runs()
        ticket.refresh_from_db()
        run.refresh_from_db()
        job.refresh_from_db()
        self.assertEqual(ticket.status, DevToolsTicket.Status.QUEUED, 'ticket parked, not requeued')
        self.assertEqual(job.status, RunJob.Status.QUEUED)
        self.assertEqual(run.status, Run.Status.QUEUED)

    def test_a_requeued_ticket_is_actually_claimed_again(self):
        """The whole point of the fix: the claim path sees the requeued ticket. 'ready'
        satisfied nobody — next_job filters status='queued' and nothing moved ready
        back. This test fails if either side of that contract drifts."""
        ticket, _run, _job = self._expired_job()
        reap_expired_runs()
        resp = self.client.get(V1_PATH, HTTP_AUTHORIZATION=f'Bearer {self.token.token}')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertIn(ticket.id, resp.json()['ticket_ids'])

    def test_a_live_lease_is_left_alone(self):
        ticket = DevToolsTicket.objects.create(
            id='T-2',
            project=self.project,
            owner=self.user,
            status='in_progress',
            what_to_do='do',
            acceptance_criteria=['ac'],
        )
        run = Run.objects.create(owner=self.user, project=self.project, status=Run.Status.RUNNING)
        RunJob.objects.create(
            run=run,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.RUNNING,
            lease_expires_at=timezone.now() + timedelta(minutes=10),
        )
        reap_expired_runs()
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, DevToolsTicket.Status.IN_PROGRESS)

    def test_a_completion_landing_mid_sweep_is_not_clobbered(self):
        """The reaper's queryset is read once, then each iteration can spend ~20s in
        docker cleanup — a completion landing in that gap used to be overwritten off
        the stale read (job QUEUED over DONE, ticket 'queued' over 'done'), and the
        next poll re-ran a FINISHED ticket: a second paid run and a duplicate PR.
        The reset is a conditional UPDATE now; this drives it with a stale snapshot."""
        ticket, run, job = self._expired_job(ticket_id='T-3')
        stale = RunJob.objects.select_related('run', 'ticket').get(pk=job.pk)
        # The completion lands after the queryset read:
        RunJob.objects.filter(pk=job.pk).update(status=RunJob.Status.DONE)
        DevToolsTicket.objects.filter(pk=ticket.pk).update(status='done')
        Run.objects.filter(pk=run.pk).update(status=Run.Status.DONE)

        self.assertFalse(_requeue_expired(stale, timezone.now()))

        job.refresh_from_db()
        ticket.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual(job.status, RunJob.Status.DONE, 'a finished job was requeued')
        self.assertEqual(
            ticket.status, DevToolsTicket.Status.DONE, 'a finished ticket was requeued'
        )
        self.assertEqual(run.status, Run.Status.DONE)


@override_settings(CREDENTIAL_RUN_GATE_ENFORCED=False)
@tag('desktop')
class RetryCapTests(TestCase):
    """RunJob rows per ticket ARE the attempt count (each claim mints one), so the
    cap needs no migration. Without it the requeue retried a wedged ticket every
    ~35min forever — each retry a fresh PAID run, and nothing else bounds extension
    spend (api_extension_builds.py says so outright)."""

    def setUp(self):
        self.user = User.objects.create(username='dev')
        self.project = mkproject(harness_id='claude', owner=self.user, name='p', github_repo='o/r')

    def _ticket_with_attempts(self, n_prior, ticket_id='T-9'):
        """A ticket with `n_prior` finished attempts plus ONE running, lease-expired job."""
        ticket = DevToolsTicket.objects.create(
            id=ticket_id,
            project=self.project,
            owner=self.user,
            status='in_progress',
            what_to_do='do',
            acceptance_criteria=['ac'],
        )
        for _ in range(n_prior):
            run = Run.objects.create(owner=self.user, project=self.project, status=Run.Status.DONE)
            RunJob.objects.create(
                run=run,
                ticket=ticket,
                owner=self.user,
                project=self.project,
                status=RunJob.Status.FAILED,
            )
        run = Run.objects.create(owner=self.user, project=self.project, status=Run.Status.RUNNING)
        RunJob.objects.create(
            run=run,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.RUNNING,
            lease_expires_at=timezone.now() - timedelta(minutes=1),
        )
        return ticket

    def test_below_the_cap_the_ticket_requeues(self):
        ticket = self._ticket_with_attempts(MAX_TICKET_ATTEMPTS - 2)
        reap_expired_runs()
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, DevToolsTicket.Status.QUEUED)

    def test_at_the_cap_the_ticket_parks_ready_loudly(self):
        ticket = self._ticket_with_attempts(MAX_TICKET_ATTEMPTS - 1)
        with self.assertLogs('varic.devtools', level='WARNING') as logs:
            reap_expired_runs()
        ticket.refresh_from_db()
        self.assertEqual(
            ticket.status, DevToolsTicket.Status.READY, 'a capped ticket kept retrying'
        )
        self.assertTrue(
            any(ticket.id in line and 'cap' in line for line in logs.output),
            f'the cap parked silently: {logs.output}',
        )


@override_settings(CREDENTIAL_RUN_GATE_ENFORCED=False)
@tag('desktop')
class LeaseLostGuardTests(TestCase):
    """A runner waking after the reaper reset its job must not be able to act on it:
    complete_job used to accept a QUEUED job (mirroring stale state onto a ticket a
    SECOND claim may already be running — two executions, racing pushes on one
    branch), and heartbeat_job resurrected its lease unconditionally."""

    def setUp(self):
        self.user = User.objects.create(username='dev')
        self.project = mkproject(harness_id='claude', owner=self.user, name='p', github_repo='o/r')
        self.token = RunnerToken.objects.create(project=self.project).token
        self.ticket = DevToolsTicket.objects.create(
            id='T-5',
            project=self.project,
            owner=self.user,
            status='in_progress',
            what_to_do='do',
            acceptance_criteria=['ac'],
        )
        run = Run.objects.create(owner=self.user, project=self.project, status=Run.Status.RUNNING)
        self.job = RunJob.objects.create(
            run=run,
            ticket=self.ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.RUNNING,
            lease_expires_at=timezone.now() - timedelta(minutes=1),
        )
        reap_expired_runs()
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, RunJob.Status.QUEUED)

    def test_completing_a_reaped_job_is_409_and_touches_nothing(self):
        resp = self.client.post(
            f'/api/devtools/runner/jobs/{self.job.id}/complete/',
            data={'status': 'done'},
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertIn('lease', resp.json()['detail'])
        self.job.refresh_from_db()
        self.ticket.refresh_from_db()
        self.assertEqual(self.job.status, RunJob.Status.QUEUED)
        self.assertEqual(self.ticket.status, DevToolsTicket.Status.QUEUED, 'stale state mirrored')

    def test_heartbeat_on_a_reaped_job_does_not_resurrect_the_lease(self):
        resp = self.client.post(
            f'/api/devtools/runner/jobs/{self.job.id}/heartbeat/',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(resp.status_code, 409, resp.content)
        self.job.refresh_from_db()
        self.assertIsNone(self.job.lease_expires_at, 'a reaped job got its lease back')

    def test_a_reaper_firing_after_the_status_read_cannot_clobber_the_completion(self):
        """MEDIUM-E: the guard used to be read-then-act — a reaper reset landing
        between the handler's read and its save left job DONE over QUEUED and the
        ticket 'queued' over 'done' (a finished ticket re-runs). The terminal write is
        an atomic status=RUNNING CAS now; this interleaves the reaper exactly in the
        old window by hijacking the handler's read."""
        # Fresh, live job — the reaper "fires" via the hijacked read below.
        RunJob.objects.filter(pk=self.job.pk).update(
            status=RunJob.Status.RUNNING,
            lease_expires_at=timezone.now() + timedelta(minutes=30),
        )
        DevToolsTicket.objects.filter(pk=self.ticket.pk).update(status='in_progress')

        real_select_related = RunJob.objects.select_related

        def hijacked(*args, **kwargs):
            qs = real_select_related(*args, **kwargs)

            class _QS:
                def get(self, **kw):
                    inst = qs.get(**kw)
                    # The reaper resets the job right after the handler's read:
                    RunJob.objects.filter(pk=inst.pk).update(status=RunJob.Status.QUEUED)
                    return inst

            return _QS()

        with mock.patch.object(RunJob.objects, 'select_related', side_effect=hijacked):
            resp = self.client.post(
                f'/api/devtools/runner/jobs/{self.job.id}/complete/',
                data={'status': 'done'},
                content_type='application/json',
                HTTP_AUTHORIZATION=f'Bearer {self.token}',
            )
        self.assertEqual(resp.status_code, 409, resp.content)
        self.job.refresh_from_db()
        self.ticket.refresh_from_db()
        self.assertEqual(self.job.status, RunJob.Status.QUEUED, 'the stale write won')
        self.assertEqual(self.ticket.status, DevToolsTicket.Status.IN_PROGRESS)


@override_settings(CREDENTIAL_RUN_GATE_ENFORCED=False)
@tag('desktop')
class BatchHeartbeatTests(TestCase):
    """HIGH-C: the claim stamps a 30-min lease on EVERY job of a batch, but the runner
    heartbeats only the FIRST job — on any batch longer than 30 min the siblings
    expired mid-run, the reaper requeued their tickets and reset the still-live parent
    Run, and a second claim raced the first. One heartbeat now renews every RUNNING
    sibling of the same run, server-side, so old runners are protected too."""

    def setUp(self):
        self.user = User.objects.create(username='dev')
        self.project = mkproject(harness_id='claude', owner=self.user, name='p', github_repo='o/r')
        self.token = RunnerToken.objects.create(project=self.project).token
        self.run = Run.objects.create(
            owner=self.user, project=self.project, status=Run.Status.RUNNING
        )
        now = timezone.now()
        self.jobs = []
        self.tickets = []
        for n, lease in enumerate(
            [now + timedelta(minutes=30), now - timedelta(minutes=1)]  # sibling EXPIRED
        ):
            ticket = DevToolsTicket.objects.create(
                id=f'T-B{n}',
                project=self.project,
                owner=self.user,
                status='in_progress',
                what_to_do='do',
                acceptance_criteria=['ac'],
            )
            self.tickets.append(ticket)
            self.jobs.append(
                RunJob.objects.create(
                    run=self.run,
                    ticket=ticket,
                    owner=self.user,
                    project=self.project,
                    status=RunJob.Status.RUNNING,
                    lease_expires_at=lease,
                )
            )

    def _heartbeat_first(self):
        resp = self.client.post(
            f'/api/devtools/runner/jobs/{self.jobs[0].id}/heartbeat/',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_one_heartbeat_renews_every_running_sibling(self):
        self._heartbeat_first()
        sibling = RunJob.objects.get(pk=self.jobs[1].pk)
        self.assertIsNotNone(sibling.lease_expires_at)
        self.assertGreater(sibling.lease_expires_at, timezone.now(), 'sibling lease not renewed')

    def test_an_expired_sibling_is_not_requeued_while_the_batch_is_alive(self):
        self._heartbeat_first()
        reap_expired_runs()
        sibling = RunJob.objects.get(pk=self.jobs[1].pk)
        self.assertEqual(sibling.status, RunJob.Status.RUNNING, 'live batch sibling requeued')
        self.assertEqual(
            DevToolsTicket.objects.get(pk=self.tickets[1].pk).status,
            DevToolsTicket.Status.IN_PROGRESS,
        )
        self.assertEqual(Run.objects.get(pk=self.run.pk).status, Run.Status.RUNNING)

    def test_a_terminal_sibling_is_never_resurrected(self):
        RunJob.objects.filter(pk=self.jobs[1].pk).update(
            status=RunJob.Status.DONE, lease_expires_at=None
        )
        self._heartbeat_first()
        sibling = RunJob.objects.get(pk=self.jobs[1].pk)
        self.assertEqual(sibling.status, RunJob.Status.DONE)
        self.assertIsNone(sibling.lease_expires_at, 'a finished job got a lease back')
