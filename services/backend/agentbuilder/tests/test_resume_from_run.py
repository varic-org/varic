"""Resume path: coding Run completes → parked workflow resumes with the PR URL.

resume_workflow_from_run is the second caller of the workflow resume path (the
first is human gate approval). complete_job enqueues it out-of-band when a Run
flips terminal; the WorkflowRunCallback pending→fired CAS makes it idempotent
against double-fires (two jobs racing all_terminal, task retries).
"""

import json
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils.timezone import now as timezone_now

from devtools.factories import mkproject
from devtools.models import DevToolsTicket, Run, RunJob, RunnerToken

from ..models import NodeRun, WorkflowDefinition, WorkflowRun, WorkflowRunCallback
from ..run_builder import run_definition
from ..tasks import LAUNCH_CALLBACK_TTL_HOURS, reap_stale_launch_callbacks, resume_workflow_from_run

PR_URL = 'https://github.com/o/r/pull/7'


class _Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = mkproject(
            harness_id='claude', name='varic', owner=self.user, github_repo='o/r'
        )
        self.token = RunnerToken.objects.create(project=self.project)

    def _parked_workflow(self):
        """trigger → launch_run → propose(passthrough): parked at the launch node."""
        d = WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='wf',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {}},
                {
                    'id': 'launch',
                    'type': 'launch_run',
                    'config': {'cfg': {'objective': 'Fix the login bug'}},
                },
                {'id': 'after', 'type': 'propose', 'config': {}},
            ],
            edges=[
                {'source': 'start', 'target': 'launch'},
                {'source': 'launch', 'target': 'after'},
            ],
        )
        wf_run = run_definition(d, owner=self.user, project=self.project)
        assert wf_run.status == WorkflowRun.Status.AWAITING_APPROVAL
        return wf_run

    def _parked_failure_workflow(self):
        """Like _parked_workflow but the launch node has on_failure='continue' and a
        'failure'-labeled edge to a handler node ('onfail', type 'propose')."""
        d = WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='wf',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {}},
                {
                    'id': 'launch',
                    'type': 'launch_run',
                    'config': {'cfg': {'objective': 'Fix the login bug', 'on_failure': 'continue'}},
                },
                {'id': 'after', 'type': 'propose', 'config': {}},
                {'id': 'onfail', 'type': 'propose', 'config': {}},
            ],
            edges=[
                {'source': 'start', 'target': 'launch'},
                {'source': 'launch', 'target': 'after'},
                {'source': 'launch', 'target': 'onfail', 'branch': 'failure'},
            ],
        )
        wf_run = run_definition(d, owner=self.user, project=self.project)
        assert wf_run.status == WorkflowRun.Status.AWAITING_APPROVAL
        return wf_run

    def _coding_run(self, wf_run, run_status=Run.Status.RUNNING, branch=''):
        """The devtools Run/RunJob a runner claim would have created for the ticket."""
        ticket = DevToolsTicket.objects.get(id=f'WF-{wf_run.id}-1')
        ticket.status = 'in_progress'
        if branch:
            ticket.runner_branch = branch
        ticket.save()
        run = Run.objects.create(owner=self.user, project=self.project, status=run_status)
        job = RunJob.objects.create(
            run=run,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.RUNNING,
        )
        return run, job, ticket


class ResumeTaskTests(_Base):
    def test_resume_flips_node_and_continues_downstream(self):
        wf_run = self._parked_workflow()
        run, job, ticket = self._coding_run(wf_run, branch='varic/wf-1')
        run.status, run.pr_url = Run.Status.DONE, PR_URL
        run.save()
        job.status = RunJob.Status.DONE
        job.save()

        result = resume_workflow_from_run(run.id)

        self.assertIn('resumed 1', result)
        wf_run.refresh_from_db()
        self.assertEqual(wf_run.status, WorkflowRun.Status.DONE)
        launch = wf_run.node_runs.get(node_id='launch')
        self.assertEqual(launch.status, NodeRun.Status.DONE)
        self.assertEqual(launch.outputs['pr_url'], PR_URL)
        self.assertEqual(launch.outputs['branch'], 'varic/wf-1')
        self.assertEqual(launch.outputs['run_status'], 'done')
        self.assertEqual(launch.outputs['ticket_id'], ticket.id)
        # The PR link forwarded to the next node (auto-binding passes the whole output).
        after = wf_run.node_runs.get(node_id='after')
        self.assertEqual(after.status, NodeRun.Status.DONE)
        self.assertEqual(after.outputs.get('pr_url'), PR_URL)
        cb = WorkflowRunCallback.objects.get(workflow_run=wf_run)
        self.assertEqual(cb.state, WorkflowRunCallback.State.FIRED)
        self.assertIsNotNone(cb.fired_at)

    def test_double_fire_resumes_exactly_once(self):
        wf_run = self._parked_workflow()
        run, job, _ = self._coding_run(wf_run)
        run.status, run.pr_url = Run.Status.DONE, PR_URL
        run.save()

        first = resume_workflow_from_run(run.id)
        second = resume_workflow_from_run(run.id)

        self.assertIn('resumed 1', first)
        self.assertIn('resumed 0', second)
        wf_run.refresh_from_db()
        self.assertEqual(wf_run.status, WorkflowRun.Status.DONE)
        # Downstream executed exactly once.
        self.assertEqual(wf_run.node_runs.filter(node_id='after').count(), 1)

    def test_failed_run_stops_workflow_by_default(self):
        """No on_failure handling → honest FAILED, not a fake DONE."""
        wf_run = self._parked_workflow()
        run, _, ticket = self._coding_run(wf_run, run_status=Run.Status.FAILED)
        run.error_kind, run.error_message = 'infra', 'runner exploded'
        run.save()

        resume_workflow_from_run(run.id)

        wf_run.refresh_from_db()
        self.assertEqual(wf_run.status, WorkflowRun.Status.FAILED)
        self.assertEqual(wf_run.error, 'runner exploded')
        launch = wf_run.node_runs.get(node_id='launch')
        self.assertEqual(launch.status, NodeRun.Status.FAILED)
        self.assertEqual(launch.error, 'runner exploded')
        self.assertEqual(
            launch.outputs['error'],
            {
                'kind': 'infra',
                'message': 'runner exploded',
                'node': 'launch',
                'ticket_id': ticket.id,
            },
        )
        self.assertEqual(launch.outputs['branch'], 'failure')
        self.assertEqual(launch.outputs['run_status'], 'failed')
        # No resume: the success-path node never ran.
        self.assertFalse(wf_run.node_runs.filter(node_id='after').exists())

    def test_failed_run_continue_routes_failure_path(self):
        wf_run = self._parked_failure_workflow()
        run, _, _ = self._coding_run(wf_run, run_status=Run.Status.FAILED)  # no error fields

        resume_workflow_from_run(run.id)

        wf_run.refresh_from_db()
        self.assertEqual(wf_run.status, 'handled')
        launch = wf_run.node_runs.get(node_id='launch')
        self.assertEqual(launch.status, NodeRun.Status.FAILED)
        self.assertEqual(launch.outputs['error']['kind'], 'agent')  # fallback kind
        self.assertIn('blocked', launch.outputs['error']['message'])  # fallback message
        self.assertEqual(launch.outputs['branch'], 'failure')
        # The failure handler ran and sees the error through the auto-binding.
        onfail = wf_run.node_runs.get(node_id='onfail')
        self.assertEqual(onfail.status, NodeRun.Status.DONE)
        self.assertEqual(onfail.outputs['error']['kind'], 'agent')
        # The success-path node did NOT run (unlabeled edges don't follow on failure).
        self.assertEqual(wf_run.node_runs.get(node_id='after').status, NodeRun.Status.SKIPPED)

    def test_done_run_without_pr_in_pr_mode_fails_delivery(self):
        """The engine doesn't trust the runner: DONE + pr mode + blank pr_url = failure."""
        wf_run = self._parked_workflow()
        run, _, _ = self._coding_run(wf_run)
        run.status = Run.Status.DONE  # no pr_url
        run.save()

        resume_workflow_from_run(run.id)

        wf_run.refresh_from_db()
        self.assertEqual(wf_run.status, WorkflowRun.Status.FAILED)
        self.assertIn('no PR was produced', wf_run.error)
        launch = wf_run.node_runs.get(node_id='launch')
        self.assertEqual(launch.status, NodeRun.Status.FAILED)
        self.assertEqual(launch.outputs['error']['kind'], 'delivery')

    def test_resume_crash_after_running_flip_fails_run(self):
        """run_workflow(resume=…) flips the run to RUNNING before executing; a crash
        mid-resume must still fail the run loudly (not wedge it as RUNNING forever —
        the callback is already FIRED, nothing else will ever un-park it)."""
        wf_run = self._parked_failure_workflow()
        run, _, _ = self._coding_run(wf_run, run_status=Run.Status.FAILED)

        def _boom(*args, **kwargs):
            wf = kwargs['resume']
            wf.status = WorkflowRun.Status.RUNNING
            wf.save(update_fields=['status'])
            raise RuntimeError('mid-resume crash')

        with patch('agentbuilder.workflow.executor.run_workflow', side_effect=_boom):
            resume_workflow_from_run(run.id)

        wf_run.refresh_from_db()
        self.assertEqual(wf_run.status, WorkflowRun.Status.FAILED)
        self.assertIn('crashed', wf_run.error)

    def test_non_terminal_or_missing_run_is_a_noop(self):
        wf_run = self._parked_workflow()
        run, _, _ = self._coding_run(wf_run)  # still RUNNING

        self.assertIn('skipped', resume_workflow_from_run(run.id))
        self.assertIn('skipped', resume_workflow_from_run(999999))
        wf_run.refresh_from_db()
        self.assertEqual(wf_run.status, WorkflowRun.Status.AWAITING_APPROVAL)


class CompleteJobEnqueueTests(_Base):
    """The complete_job side: enqueue happens only when a parked workflow waits."""

    def _complete(self, job, payload):
        return self.client.post(
            f'/api/devtools/runner/jobs/{job.id}/complete/',
            data=json.dumps(payload),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token.token}',
        )

    def test_complete_job_enqueues_resume_for_waiting_workflow(self):
        wf_run = self._parked_workflow()
        run, job, _ = self._coding_run(wf_run)

        with (
            patch('agentbuilder.tasks.resume_workflow_from_run.delay') as delay,
            self.captureOnCommitCallbacks(execute=True),
        ):
            resp = self._complete(job, {'status': 'done', 'pr_url': PR_URL})
        self.assertEqual(resp.status_code, 200)
        delay.assert_called_once_with(run.id)

    def test_complete_job_does_not_enqueue_without_callback(self):
        ticket = DevToolsTicket.objects.create(
            id='T-1',
            project=self.project,
            owner=self.user,
            status='in_progress',
            what_to_do='do',
            acceptance_criteria='ac',
        )
        run = Run.objects.create(owner=self.user, project=self.project, status=Run.Status.RUNNING)
        job = RunJob.objects.create(
            run=run,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.RUNNING,
        )

        with (
            patch('agentbuilder.tasks.resume_workflow_from_run.delay') as delay,
            self.captureOnCommitCallbacks(execute=True),
        ):
            resp = self._complete(job, {'status': 'done'})
        self.assertEqual(resp.status_code, 200)
        delay.assert_not_called()

    def test_end_to_end_complete_resumes_workflow(self):
        """Full loop with the task running inline (as the worker would)."""
        wf_run = self._parked_workflow()
        run, job, _ = self._coding_run(wf_run, branch='varic/wf-1')

        with (
            patch(
                'agentbuilder.tasks.resume_workflow_from_run.delay',
                side_effect=resume_workflow_from_run,
            ),
            self.captureOnCommitCallbacks(execute=True),
        ):
            resp = self._complete(job, {'status': 'done', 'pr_url': PR_URL})

        self.assertEqual(resp.status_code, 200)
        wf_run.refresh_from_db()
        self.assertEqual(wf_run.status, WorkflowRun.Status.DONE)
        self.assertEqual(wf_run.node_runs.get(node_id='launch').outputs['pr_url'], PR_URL)


class ReaperTests(_Base):
    """TTL backstop: a run that never reports back must not park a workflow forever."""

    def _age(self, cb, hours):
        WorkflowRunCallback.objects.filter(id=cb.id).update(
            created_at=timezone_now() - timedelta(hours=hours)
        )

    def test_stale_park_fails_loudly(self):
        wf_run = self._parked_workflow()
        cb = WorkflowRunCallback.objects.get(workflow_run=wf_run)
        self._age(cb, LAUNCH_CALLBACK_TTL_HOURS + 1)

        result = reap_stale_launch_callbacks()

        self.assertIn('expired 1', result)
        cb.refresh_from_db()
        self.assertEqual(cb.state, WorkflowRunCallback.State.EXPIRED)
        wf_run.refresh_from_db()
        self.assertEqual(wf_run.status, WorkflowRun.Status.FAILED)
        self.assertIn('did not report back', wf_run.error)
        launch = wf_run.node_runs.get(node_id='launch')
        self.assertEqual(launch.status, NodeRun.Status.FAILED)

    def test_fresh_park_is_untouched(self):
        wf_run = self._parked_workflow()
        self.assertIn('expired 0', reap_stale_launch_callbacks())
        wf_run.refresh_from_db()
        self.assertEqual(wf_run.status, WorkflowRun.Status.AWAITING_APPROVAL)

    def test_timeout_with_continue_routes_failure_path(self):
        wf_run = self._parked_failure_workflow()
        cb = WorkflowRunCallback.objects.get(workflow_run=wf_run)
        self._age(cb, LAUNCH_CALLBACK_TTL_HOURS + 1)

        result = reap_stale_launch_callbacks()

        self.assertIn('expired 1', result)
        wf_run.refresh_from_db()
        self.assertEqual(wf_run.status, 'handled')
        launch = wf_run.node_runs.get(node_id='launch')
        self.assertEqual(launch.status, NodeRun.Status.FAILED)
        self.assertIn('did not report back', launch.error)  # plain-language message
        self.assertEqual(launch.outputs['error']['kind'], 'timeout')
        self.assertEqual(launch.outputs['branch'], 'failure')
        self.assertEqual(wf_run.node_runs.get(node_id='onfail').status, NodeRun.Status.DONE)
        self.assertEqual(wf_run.node_runs.get(node_id='after').status, NodeRun.Status.SKIPPED)

    def test_late_completion_after_expiry_is_a_noop(self):
        wf_run = self._parked_workflow()
        run, job, _ = self._coding_run(wf_run)
        cb = WorkflowRunCallback.objects.get(workflow_run=wf_run)
        self._age(cb, LAUNCH_CALLBACK_TTL_HOURS + 1)
        reap_stale_launch_callbacks()

        run.status, run.pr_url = Run.Status.DONE, PR_URL
        run.save()
        self.assertIn('resumed 0', resume_workflow_from_run(run.id))
        wf_run.refresh_from_db()
        self.assertEqual(wf_run.status, WorkflowRun.Status.FAILED)  # expiry stands
