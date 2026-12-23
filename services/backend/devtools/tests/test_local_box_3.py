"""Quitting the app mid-ticket does not leave the ticket "in progress" with nobody on it.

The app owns its runners and they die with it. Before this the job kept its 30-minute lease,
so after a relaunch the board said "1 run in progress" for half an hour over an idle runner.
At boot the backend now asks the kernel whether a runner for the project is alive (the
runner's own per-project lock) and, when none is, puts the ticket back at once. A runner that
IS alive -- one the owner started by hand with the machine token -- keeps its job.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_local_box_3
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_local_box_3
"""

import fcntl
import os
from datetime import timedelta
from unittest.mock import patch

from django.test import override_settings, tag
from django.utils import timezone

from core import boot_sweep

from .. import local_box
from ..factories import mkproject
from ..models import (
    DevToolsTicket,
    HostWork,
    Project,
    ProjectRulebook,
    Run,
    RunJob,
    RunnerToken,
)
from .test_local_box import _Create


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', BACKGROUND_BACKEND='threads')
class AfterARelaunch(_Create):
    def setUp(self):
        super().setUp()
        self.local = Project.objects.get(pk=self.create(repo_path=str(self.repo)).json()['id'])
        self.token = RunnerToken.objects.get_or_create(
            project=self.local,
        )[0].token
        self.lock_path = f'/tmp/varic-runner-{self.token[:16]}.lock'
        self.addCleanup(lambda: os.path.exists(self.lock_path) and os.unlink(self.lock_path))
        self.now = timezone.now()

    def held_job(self, project, ticket_id='S1-001'):
        ticket = DevToolsTicket.objects.create(
            id=ticket_id,
            project=project,
            owner=project.owner,
            status='in_progress',
            what_to_do='do',
            acceptance_criteria=['ac'],
        )
        run = Run.objects.create(owner=project.owner, project=project, status=Run.Status.RUNNING)
        job = RunJob.objects.create(
            run=run,
            ticket=ticket,
            owner=project.owner,
            project=project,
            status=RunJob.Status.RUNNING,
            lease_expires_at=self.now + timedelta(minutes=29),
        )
        return ticket, run, job

    def runner_running(self):
        """What `runner/session_mode.py::_lock` holds for the life of a runner."""
        handle = open(self.lock_path, 'w')
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.addCleanup(handle.close)
        return handle

    def test_a_ticket_whose_runner_died_with_the_app_is_queued_again_at_boot(self):
        ticket, run, job = self.held_job(self.local)
        # The dead runner left its lock file behind, unlocked.
        self.runner_running().close()
        boot_sweep.run(now=self.now, tasks={})
        for row in (ticket, run, job):
            row.refresh_from_db()
        self.assertEqual((ticket.status, run.status, job.status), ('queued', 'queued', 'queued'))

    def test_a_runner_that_is_still_alive_keeps_its_job(self):
        ticket, run, job = self.held_job(self.local)
        self.runner_running()
        self.assertTrue(local_box.runner_process_alive(self.local))
        boot_sweep.run(now=self.now, tasks={})
        for row in (ticket, job):
            row.refresh_from_db()
        self.assertEqual((ticket.status, job.status), ('in_progress', 'running'))
        self.assertEqual(job.lease_expires_at, self.now + timedelta(minutes=29))

    def test_a_ticket_stopped_just_before_the_quit_is_not_run_again_at_boot(self):
        ticket, run, job = self.held_job(self.local)
        RunJob.objects.filter(pk=job.pk).update(cancel_requested=True)
        self.runner_running().close()
        boot_sweep.run(now=self.now, tasks={})
        for row in (ticket, run, job):
            row.refresh_from_db()
        self.assertEqual((ticket.status, run.status, job.status), ('blocked', 'failed', 'failed'))
        self.assertEqual(
            (job.error_kind, ticket.last_run_note),
            ('stopped', '⚠ Stopped by you. Reset, then Run, to try again.'),
        )

    def test_a_run_whose_ticket_was_deleted_is_settled_at_boot(self):
        """What a build without the delete fix left in the file: the ticket is gone, its
        run still says `running`, and the run it was requeued from still says `queued`."""
        running = Run.objects.create(
            owner=self.local.owner, project=self.local, status=Run.Status.RUNNING
        )
        queued = Run.objects.create(
            owner=self.local.owner, project=self.local, status=Run.Status.QUEUED
        )
        boot_sweep.run(now=self.now, tasks={})
        for row in (running, queued):
            row.refresh_from_db()
        self.assertEqual((running.status, queued.status), ('failed', 'failed'))
        self.assertEqual((running.error_kind, queued.error_kind), ('cancelled', 'cancelled'))
        self.assertEqual(running.completed_at, self.now)

    def test_a_project_that_does_not_run_here_keeps_its_lease(self):
        hosted = mkproject(owner=self.local.owner, name='Hosted twin')
        ticket, _run, job = self.held_job(hosted, 'S9-001')
        self.assertEqual(local_box.release_abandoned_work(self.now), {'jobs': 0, 'setups': 0})
        ticket.refresh_from_db()
        job.refresh_from_db()
        self.assertEqual((ticket.status, job.status), ('in_progress', 'running'))

    def test_a_scan_the_dead_worker_held_goes_back_on_the_queue(self):
        rb, _ = ProjectRulebook.objects.get_or_create(project=self.local)
        ProjectRulebook.objects.filter(pk=rb.pk).update(scan_state='scanning')
        held = HostWork.objects.create(
            project=self.local,
            workspace_id=self.local.workspace_id,
            kind=HostWork.Kind.RULEBOOK_SCAN,
            state=HostWork.State.RUNNING,
            host=self.local.box,
            claimed_at=self.now,
            lease_expires_at=self.now + timedelta(minutes=9),
        )
        self.assertEqual(local_box.release_abandoned_work(self.now), {'jobs': 0, 'setups': 1})
        rb.refresh_from_db()
        held.refresh_from_db()
        self.assertEqual((rb.scan_state, held.state), ('pending', HostWork.State.FAILED))
        self.assertTrue(
            HostWork.objects.filter(
                project=self.local, kind=held.kind, state=HostWork.State.QUEUED, attempt=2
            ).exists()
        )


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class WhatIsNotBuiltHereYetSaysSo(_Create):
    """A project that runs on this computer is not told to do something that changes
    nothing. Its hosted twin keeps every answer it had."""

    def setUp(self):
        super().setUp()
        self.local = Project.objects.get(pk=self.create(repo_path=str(self.repo)).json()['id'])
        self.twin = mkproject(owner=self.local.owner, name='Twin')

    def test_what_needs_an_api_key_says_so_and_a_key_in_the_environment_pays_for_nothing(self):
        from ninja.errors import HttpError

        from .. import api

        with patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-ant-AMBIENT'}):
            with self.assertRaises(HttpError) as here:
                api._resolve_anthropic_key(self.local)
            # The hosted twin no longer has a last rung: the operator's key pays for no
            # project on any plane (R577).
            with self.assertRaises(HttpError) as hosted:
                api._resolve_anthropic_key(self.twin)
        self.assertEqual(str(here.exception), local_box.NEEDS_API_KEY.format(what='This'))
        self.assertNotIn('Add one in project settings', str(here.exception))
        self.assertEqual(
            str(hosted.exception),
            'No Anthropic API key set for this project. Add one in Settings → AI providers.',
        )

    def test_replaying_a_recorded_setup_is_refused_in_a_sentence_about_this_computer(self):
        # Setup itself runs here now (`test_local_box_agent`); only the replay is not built.
        pressed = self.client.post(f'/api/devtools/setup/run/?project_id={self.local.id}')
        self.assertEqual(pressed.status_code, 400)
        self.assertEqual(pressed.json()['detail'], local_box.NO_REPLAY)
        twin = self.client.post(f'/api/devtools/setup/run/?project_id={self.twin.id}')
        self.assertNotIn('this computer', twin.content.decode())

    def test_the_hosted_twin_is_still_asked_for_its_repo(self):
        pressed = self.client.post(
            f'/api/devtools/setup/capture/?project_id={self.twin.id}',
            {},
            content_type='application/json',
        )
        self.assertNotIn('this computer', pressed.content.decode())
