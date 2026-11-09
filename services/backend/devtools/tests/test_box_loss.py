"""R430: a box that dies mid-ticket re-queues it once; a second loss blocks it and says why.

  * the ticket unit's lease runs out -> its ticket goes back to `queued`, and the run that held
    its lane ends so the ticket can actually be claimed again;
  * the same ticket lost a second time -> `blocked`, with a sentence on the board;
  * a job that completed in the gap between the loss and the sweep is left exactly as it was;
  * a runner that exits abnormally releases its tickets the same way; a scan unit's loss hands
    the scan back to its own 5-attempt ladder.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_box_loss
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from datetime import timedelta
from itertools import count

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from devtools import host_work as hw
from devtools.factories import attach_box, mkproject
from devtools.models import DevToolsTicket, HostWork, ProjectRulebook, Run, RunJob

_ids = count(1)


class BoxLossTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='dev')
        self.project = mkproject(
            owner=self.user, name='acme', github_repo='o/acme', execution_mode='cloud'
        )
        self.host = attach_box(
            self.project, name='box-a', work_kinds=['tickets'], last_seen_at=timezone.now()
        )
        self.ticket = DevToolsTicket.objects.create(
            id=f'L-{next(_ids):04d}',
            type='fix',
            status='queued',
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
        )

    def _unit(self, kind='tickets', *, lease_minutes=-1):
        now = timezone.now()
        return HostWork.objects.create(
            project=self.project,
            workspace_id=self.project.workspace_id,
            kind=kind,
            state=HostWork.State.RUNNING,
            host=self.host,
            claimed_at=now,
            lease_expires_at=now + timedelta(minutes=lease_minutes),
        )

    def _runner_claims(self):
        """What `/runner/next-job-v2/` writes for one claimed ticket."""
        now = timezone.now()
        run = Run.objects.create(
            owner=self.user, project=self.project, status=Run.Status.RUNNING, started_at=now
        )
        DevToolsTicket.objects.filter(pk=self.ticket.pk).update(status='in_progress')
        return RunJob.objects.create(
            run=run,
            ticket=self.ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.RUNNING,
            claimed_at=now,
            lease_expires_at=now + timedelta(minutes=30),
        )

    def _lose(self):
        work = self._unit()
        job = self._runner_claims()
        hw.reclaim()
        work.refresh_from_db()
        job.refresh_from_db()
        self.ticket.refresh_from_db()
        return work, job


class TestLeaseLoss(BoxLossTestCase):
    def test_a_lost_box_requeues_the_ticket_and_frees_its_lane(self):
        work, job = self._lose()

        self.assertEqual((work.state, work.error_kind), (HostWork.State.FAILED, 'host_lost'))
        self.assertEqual((job.status, job.error_kind), (RunJob.Status.FAILED, 'box_lost'))
        self.assertEqual(self.ticket.status, 'queued')
        self.assertEqual(job.run.status, Run.Status.FAILED)

    def test_a_second_loss_blocks_the_ticket_and_says_why(self):
        self._lose()
        self._lose()

        self.assertEqual(self.ticket.status, 'blocked')
        self.assertIn('stopped twice', self.ticket.last_run_note)
        self.assertIn('queue the ticket again', self.ticket.last_run_note)

    def test_a_job_completed_in_the_gap_is_not_overwritten(self):
        from devtools.tasks.runs import requeue_lost

        job = self._runner_claims()
        stale = RunJob.objects.get(pk=job.pk)
        RunJob.objects.filter(pk=job.pk).update(status=RunJob.Status.DONE)
        DevToolsTicket.objects.filter(pk=self.ticket.pk).update(status='done')

        self.assertFalse(requeue_lost(stale, timezone.now(), reason='gone'))

        job.refresh_from_db()
        self.ticket.refresh_from_db()
        self.assertEqual((job.status, job.error_kind), (RunJob.Status.DONE, ''))
        self.assertEqual(self.ticket.status, 'done')

    def test_a_live_lease_is_left_alone(self):
        work = self._unit(lease_minutes=5)
        job = self._runner_claims()
        hw.reclaim()
        work.refresh_from_db()
        job.refresh_from_db()
        self.assertEqual(work.state, HostWork.State.RUNNING)
        self.assertEqual(job.status, RunJob.Status.RUNNING)


class TestRunnerExit(BoxLossTestCase):
    def _result(self, work, **body):
        return self.client.post(
            f'/api/devtools/host/work/{work.id}/result/',
            data={'ok': True, **body},
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.host.bearer}',
        )

    def test_a_crashed_runner_fails_the_unit_and_requeues_its_ticket(self):
        work = self._unit(lease_minutes=5)
        self._runner_claims()

        resp = self._result(work, exit_code=137, signal='KILL')

        self.assertEqual(resp.json()['state'], HostWork.State.FAILED)
        work.refresh_from_db()
        self.ticket.refresh_from_db()
        self.assertEqual(work.result, {'idle': False, 'exit_code': 137, 'signal': 'KILL'})
        self.assertEqual(self.ticket.status, 'queued')

    def test_an_idle_exit_is_done_and_touches_no_ticket(self):
        work = self._unit(lease_minutes=5)

        resp = self._result(work, idle=True, exit_code=0)

        self.assertEqual(resp.json()['state'], HostWork.State.DONE)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, 'queued')


class TestScanLoss(BoxLossTestCase):
    def test_a_lost_scan_unit_hands_the_scan_to_its_own_ladder(self):
        from devtools.tasks import reclaim_stale_scans

        rulebook = ProjectRulebook.objects.create(
            project=self.project,
            scan_state='scanning',
            scan_id='s1',
            scan_attempts=1,
            scan_lease_expires_at=timezone.now() + timedelta(minutes=15),
        )
        self._unit('rulebook_scan')
        hw.reclaim()
        reclaim_stale_scans()

        rulebook.refresh_from_db()
        self.assertEqual(rulebook.scan_state, 'pending')
