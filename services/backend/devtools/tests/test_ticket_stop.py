"""A running ticket can be stopped, and a deleted ticket takes its run with it.

A real run (2026-10-06): the card of a running ticket offered only Delete. Delete removed
the ticket, the Run stayed `running`, and the model CLI went on working. Now Stop marks the
job, the runner asks which of its jobs to stop and ends them, and the ticket ends blocked
with "Stopped by you". Deleting a ticket (or its project) mid-run stops the run the same
way, and a Run left with no job is settled, never left `running`.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_ticket_stop
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_ticket_stop
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from .. import ticket_stop
from ..factories import mkproject
from ..models import DevToolsTicket, Run, RunJob, RunnerToken
from ..tasks.runs import reap_expired_runs

V2 = '/api/devtools/runner/next-job-v2/'
ASK = '/api/devtools/runner/jobs/stop-requests/'
STOPPED_NOTE = '⚠ Stopped by you. Reset, then Run, to try again.'


@tag('desktop')
@override_settings(CREDENTIAL_RUN_GATE_ENFORCED=False)
class _Case(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='dev')
        self.project = mkproject(owner=self.user, name='p', github_repo='o/r')
        self.token = RunnerToken.objects.create(project=self.project).token
        self.client.force_login(self.user)
        self.now = timezone.now()

    def runner(self):
        return {'HTTP_AUTHORIZATION': f'Bearer {self.token}'}

    def ticket(self, tid='T-1', status='in_progress', project=None):
        project = project or self.project
        return DevToolsTicket.objects.create(
            id=tid,
            project=project,
            owner=project.owner,
            status=status,
            what_to_do='do',
            acceptance_criteria=['ac'],
        )

    def running(self, tid='T-1', can_stop=True, run=None, project=None):
        project = project or self.project
        ticket = self.ticket(tid, project=project)
        run = run or Run.objects.create(
            owner=project.owner, project=project, status=Run.Status.RUNNING
        )
        job = RunJob.objects.create(
            run=run,
            ticket=ticket,
            owner=project.owner,
            project=project,
            status=RunJob.Status.RUNNING,
            can_stop=can_stop,
            lease_expires_at=self.now + timedelta(minutes=29),
        )
        return ticket, run, job

    def stop(self, tid='T-1', project=None):
        project = project or self.project
        return self.client.post(f'/api/devtools/tickets/{tid}/stop/?project_id={project.id}')

    def ask(self, *job_ids):
        resp = self.client.get(ASK, {'jobs': ','.join(str(j) for j in job_ids)}, **self.runner())
        self.assertEqual(resp.status_code, 200, resp.content)
        return resp.json()['stop']

    def reload(self, *rows):
        for row in rows:
            row.refresh_from_db()


class StopARunningTicket(_Case):
    def test_stop_marks_the_job_and_the_ticket_says_it_is_stopping(self):
        ticket, run, job = self.running()
        resp = self.stop()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['status'], 'in_progress')
        self.assertTrue(resp.json()['stop_requested'])
        self.reload(ticket, run, job)
        self.assertTrue(job.cancel_requested)
        # Nothing is settled until the runner says the CLI is gone.
        self.assertEqual(
            (ticket.status, job.status, run.status), ('in_progress', 'running', 'running')
        )

    def test_the_runner_is_told_which_of_its_jobs_to_stop(self):
        _t1, run, stopped = self.running('T-1')
        _t2, _run, other = self.running('T-2', run=run)
        self.assertEqual(self.ask(stopped.id, other.id), [])
        self.stop('T-1')
        self.assertEqual(self.ask(stopped.id, other.id), [stopped.id])

    def test_the_board_row_carries_the_stopping_state(self):
        self.running()
        rows = self.client.get(f'/api/devtools/tickets/?project_id={self.project.id}').json()
        self.assertFalse(rows[0]['stop_requested'])
        self.stop()
        rows = self.client.get(f'/api/devtools/tickets/?project_id={self.project.id}').json()
        self.assertTrue(rows[0]['stop_requested'])

    def test_the_runners_report_ends_it_blocked_with_the_reason_and_runnable_again(self):
        ticket, run, job = self.running()
        self.stop()
        # What runner/stop.py::settle sends: the note, then the job.
        patched = self.client.patch(
            f'/api/devtools/runner/tickets/{ticket.id}/',
            {
                'current_status': 'in_progress',
                'new_status': 'blocked',
                'last_run_note': '⚠ Stopped by you.',
            },
            content_type='application/json',
            **self.runner(),
        )
        self.assertEqual(patched.status_code, 200, patched.content)
        done = self.client.post(
            f'/api/devtools/runner/jobs/{job.id}/complete/',
            {'status': 'failed', 'error_kind': 'stopped', 'error_message': 'Stopped by you.'},
            content_type='application/json',
            **self.runner(),
        )
        self.assertEqual(done.status_code, 200, done.content)
        self.reload(ticket, run, job)
        self.assertEqual((ticket.status, job.status, run.status), ('blocked', 'failed', 'failed'))
        self.assertEqual(ticket.last_run_note, '⚠ Stopped by you.')
        self.assertEqual((run.error_kind, run.error_message), ('stopped', 'Stopped by you.'))
        row = self.client.get(f'/api/devtools/tickets/?project_id={self.project.id}').json()[0]
        self.assertFalse(row['stop_requested'])
        # Reset, then run: the ordinary way back for a blocked ticket.
        self.assertTrue(DevToolsTicket.is_legal_transition('blocked', 'ready'))
        self.assertEqual(self.ask(job.id), [], 'a finished job is not asked to stop again')

    def test_a_runner_that_never_said_it_can_stop_is_settled_here_at_once(self):
        ticket, run, job = self.running(can_stop=False)
        resp = self.stop()
        self.assertEqual(resp.json()['status'], 'blocked')
        self.reload(ticket, run, job)
        self.assertEqual((job.status, job.error_kind, run.status), ('failed', 'stopped', 'failed'))
        self.assertIn('Stopped by you', ticket.last_run_note)
        self.assertIn('older runner', ticket.last_run_note)
        # Its completion, whenever it comes, changes nothing.
        late = self.client.post(
            f'/api/devtools/runner/jobs/{job.id}/complete/',
            {'status': 'done'},
            content_type='application/json',
            **self.runner(),
        )
        self.assertEqual(late.status_code, 200)
        self.reload(ticket, job)
        self.assertEqual((ticket.status, job.status), ('blocked', 'failed'))

    def test_a_queued_ticket_goes_back_to_ready(self):
        ticket = self.ticket(status='queued')
        self.assertEqual(self.stop().json()['status'], 'ready')
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'ready')

    def test_a_ticket_marked_running_with_no_job_is_blocked_not_left(self):
        ticket = self.ticket()
        self.assertEqual(self.stop().json()['status'], 'blocked')
        ticket.refresh_from_db()
        self.assertEqual(ticket.last_run_note, STOPPED_NOTE)

    def test_a_ticket_that_is_not_running_cannot_be_stopped(self):
        for status in ('ready', 'done', 'blocked'):
            self.ticket(f'T-{status}', status=status)
            self.assertEqual(self.stop(f'T-{status}').status_code, 409, status)

    def test_somebody_elses_ticket_is_not_found(self):
        other = mkproject(owner=User.objects.create(username='other'), name='o')
        _ticket, _run, job = self.running('X-1', project=other)
        self.assertEqual(self.stop('X-1', other).status_code, 404)
        job.refresh_from_db()
        self.assertFalse(job.cancel_requested)

    def test_a_claim_records_whether_the_runner_can_stop(self):
        self.ticket('T-1', status='queued')
        resp = self.client.get(V2, {'caps': 'user-branch,deliver,stop'}, **self.runner())
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertTrue(RunJob.objects.get(ticket_id='T-1').can_stop)

    def test_a_claim_by_an_older_runner_records_that_it_cannot(self):
        self.ticket('T-1', status='queued')
        resp = self.client.get(V2, {'caps': 'user-branch,deliver'}, **self.runner())
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertFalse(RunJob.objects.get(ticket_id='T-1').can_stop)


class TheRunnersQuestion(_Case):
    def test_a_job_that_is_gone_is_a_job_to_stop(self):
        _ticket, _run, job = self.running()
        self.assertEqual(self.ask(job.id, 999_999), [999_999])

    def test_another_projects_job_reads_as_gone_and_tells_nothing(self):
        other = mkproject(owner=User.objects.create(username='other'), name='o')
        _ticket, _run, theirs = self.running('X-1', project=other)
        RunJob.objects.filter(pk=theirs.pk).update(cancel_requested=False)
        self.assertEqual(self.ask(theirs.id), [theirs.id])

    def test_it_needs_a_runner_token_and_a_well_formed_list(self):
        self.assertEqual(self.client.get(ASK, {'jobs': '1'}).status_code, 401)
        self.assertEqual(self.client.get(ASK, {'jobs': 'x,1'}, **self.runner()).status_code, 400)
        self.assertEqual(self.ask(), [])


class DeleteMidRun(_Case):
    def test_deleting_a_running_ticket_ends_its_run_and_stops_the_runner(self):
        ticket, run, job = self.running()
        resp = self.client.delete(
            f'/api/devtools/tickets/{ticket.id}/?project_id={self.project.id}'
        )
        self.assertEqual(resp.status_code, 204)
        self.assertFalse(DevToolsTicket.objects.filter(pk='T-1').exists())
        run.refresh_from_db()
        self.assertEqual((run.status, run.error_kind), ('failed', 'cancelled'))
        self.assertEqual(run.error_message, 'Its ticket was deleted.')
        self.assertIsNotNone(run.completed_at)
        # The job row went with the ticket; "gone" is how the runner hears of it.
        self.assertEqual(self.ask(job.id), [job.id])

    def test_a_run_with_another_ticket_still_working_keeps_running(self):
        ticket, run, _job = self.running('T-1')
        _other, _run, other_job = self.running('T-2', run=run)
        self.client.delete(f'/api/devtools/tickets/{ticket.id}/?project_id={self.project.id}')
        self.reload(run, other_job)
        self.assertEqual((run.status, other_job.status), ('running', 'running'))

    def test_the_requeued_run_a_deleted_ticket_left_behind_is_settled_too(self):
        """Quit mid-ticket, relaunch (the old run goes back to `queued` and a new one is
        claimed), then delete: both runs lose their only job."""
        ticket = self.ticket()
        old = Run.objects.create(owner=self.user, project=self.project, status=Run.Status.QUEUED)
        RunJob.objects.create(
            run=old,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.QUEUED,
        )
        new = Run.objects.create(owner=self.user, project=self.project, status=Run.Status.RUNNING)
        RunJob.objects.create(
            run=new,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.RUNNING,
        )
        self.client.delete(f'/api/devtools/tickets/{ticket.id}/?project_id={self.project.id}')
        self.reload(old, new)
        self.assertEqual((old.status, new.status), ('failed', 'failed'))
        self.assertEqual((old.error_kind, new.error_kind), ('cancelled', 'cancelled'))

    def test_deleting_a_project_asks_its_running_jobs_to_stop(self):
        _ticket, _run, job = self.running()
        resp = self.client.delete(f'/api/devtools/projects/{self.project.id}/')
        self.assertEqual(resp.status_code, 204)
        job.refresh_from_db()
        self.assertTrue(job.cancel_requested)


class RunsNobodyOwns(_Case):
    """Rows an older build left behind, and anything a crash leaves in future."""

    def test_a_live_run_with_no_job_is_settled_as_cancelled(self):
        running = Run.objects.create(
            owner=self.user, project=self.project, status=Run.Status.RUNNING
        )
        queued = Run.objects.create(owner=self.user, project=self.project, status=Run.Status.QUEUED)
        done = Run.objects.create(owner=self.user, project=self.project, status=Run.Status.DONE)
        _ticket, kept, _job = self.running()
        self.assertEqual(ticket_stop.settle_orphan_runs(self.now), 2)
        self.reload(running, queued, done, kept)
        self.assertEqual(
            [r.status for r in (running, queued, done, kept)],
            ['failed', 'failed', 'done', 'running'],
        )
        self.assertEqual(running.error_kind, 'cancelled')
        self.assertEqual(ticket_stop.settle_orphan_runs(self.now), 0)

    def test_the_reaper_settles_them_on_its_round(self):
        orphan = Run.objects.create(
            owner=self.user, project=self.project, status=Run.Status.RUNNING
        )
        reap_expired_runs()
        orphan.refresh_from_db()
        self.assertEqual((orphan.status, orphan.error_kind), ('failed', 'cancelled'))

    def test_a_stop_the_runner_never_confirmed_is_not_run_again_when_its_lease_ends(self):
        """Stop, then the runner dies (or the app quits) before it reports."""
        ticket, run, job = self.running()
        self.stop()
        RunJob.objects.filter(pk=job.pk).update(lease_expires_at=self.now - timedelta(minutes=1))
        reap_expired_runs()
        self.reload(ticket, run, job)
        self.assertEqual((ticket.status, job.status, run.status), ('blocked', 'failed', 'failed'))
        self.assertEqual(job.error_kind, 'stopped')
        self.assertEqual(ticket.last_run_note, STOPPED_NOTE)


@tag('desktop')
class TheCrewThatSaysItReviews(TestCase):
    """ "Claude writes, Gemini reviews" reached Done with no Gemini call (2026-10-07): the
    row pinned every reviewing persona to Claude, so its review model reviewed nothing. The
    runner runs the bughunter review, on every ticket, on the persona's pin or else on the
    review model (`runner/chainsteps.review_passes`)."""

    def _reviewer(self, row):
        from ..model_catalog_gen import provider_for

        return provider_for(row['agent_models'].get('bughunter') or row['review_model'])

    def test_the_table_and_the_stored_rows_review_on_the_vendor_they_name(self):
        from ..harness.builtins import builtin_by_id
        from ..models import DevToolsHarness

        for harness_id, vendor in (('claude_codex', 'openai'), ('claude_gemini', 'google')):
            stored = DevToolsHarness.objects.get(pk=harness_id)
            rows = (
                builtin_by_id(harness_id),
                {'agent_models': stored.agent_models, 'review_model': stored.review_model},
            )
            for row in rows:
                self.assertEqual(self._reviewer(row), vendor, harness_id)
                # Claude still writes, maps and arbitrates.
                self.assertEqual(row['agent_models']['sherlock'], 'claude-sonnet-4-6')
                self.assertEqual(row['agent_models']['architect'], 'claude-opus-4-8')

    def test_the_claim_hands_the_runner_a_crew_whose_review_is_the_other_vendor(self):
        from .. import api
        from ..models import DevToolsHarness

        project = mkproject(owner=User.objects.create(username='crew'), name='crew')
        project.harness = DevToolsHarness.objects.get(pk='claude_gemini')
        wire = api._harness_config(project)
        self.assertEqual(wire['worker_model'], 'claude-sonnet-4-6')
        self.assertNotIn('bughunter', wire['agent_models'])
        self.assertEqual(self._reviewer(wire), 'google')
