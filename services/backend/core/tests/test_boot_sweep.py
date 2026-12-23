"""`core.boot_sweep`: what the desktop server settles before it serves.

    infra/scripts/backend_tests_sqlite.sh core.tests.test_boot_sweep

The clock is an argument and "another boot" is a row with another `boot_id`; nothing
sleeps and no process is killed here (`infra/scripts/e2e_desktop_durability.py` does that).
"""

from datetime import UTC, datetime
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, TestCase, override_settings, tag

from agentbuilder.models import NodeRun, WorkflowRun
from devtools.factories import mkproject

from .. import background, boot_sweep
from ..models import BackgroundJob

NOW = datetime(2026, 10, 5, 12, 0, tzinfo=UTC)
RUN_WORKFLOW = 'agentbuilder.tasks.run_workflow_task'
DRAIN = 'devtools.tasks.drain_agent_events'
SENTENCE = 'Interrupted by an app restart — the run did not finish. Run it again.'


@tag('desktop')
class Decide(SimpleTestCase):
    def test_the_policy_per_task_and_state(self):
        expect = {
            (RUN_WORKFLOW, 'queued'): 'redrive',
            (RUN_WORKFLOW, 'running'): 'fail',
            (DRAIN, 'queued'): 'redrive',
            (DRAIN, 'running'): 'redrive',
            ('some.task.added.later', 'queued'): 'fail',
            ('some.task.added.later', 'running'): 'fail',
        }
        got = {key: boot_sweep.decide(*key, attempts=0)[0] for key in expect}
        self.assertEqual(got, expect)

    def test_a_job_started_three_times_is_not_started_again(self):
        self.assertEqual(boot_sweep.decide(DRAIN, 'running', attempts=2)[0], 'redrive')
        action, error = boot_sweep.decide(DRAIN, 'running', attempts=3)
        self.assertEqual(action, 'fail')
        self.assertIn('3 times', error)

    def test_every_task_the_policy_names_is_a_real_task(self):
        from .. import scheduler

        self.assertEqual(set(boot_sweep.POLICY) - set(scheduler.registry()), set())


@tag('desktop')
@override_settings(BACKGROUND_BACKEND='threads')
class Sweep(TestCase):
    """`TestCase` on purpose: a re-driven job is handed to `background.enqueue`, which is
    patched, so nothing leaves the test's transaction."""

    def setUp(self):
        self.enqueued = []
        patcher = mock.patch.object(background, 'enqueue', lambda *call: self.enqueued.append(call))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tasks = {RUN_WORKFLOW: 'RUN', DRAIN: 'DRAIN'}

    def job(self, task, state, boot='the-last-boot', **kw):
        return BackgroundJob.objects.create(task=task, state=state, boot_id=boot, **kw)

    def test_a_queued_workflow_job_is_handed_to_the_pool_once_as_this_boots_own(self):
        job = self.job(RUN_WORKFLOW, 'queued', args=[7, {'via': 'schedule'}])
        counts = boot_sweep.run(now=NOW, tasks=self.tasks)
        self.assertEqual(self.enqueued, [(job.pk, 'RUN', [7, {'via': 'schedule'}], {})])
        job.refresh_from_db()
        self.assertEqual((job.state, job.boot_id), ('queued', background.boot_id()))
        self.assertEqual((counts['redriven'], counts['failed']), (1, 0))
        # A second sweep in the same boot sees its own row and leaves it alone.
        boot_sweep.run(now=NOW, tasks=self.tasks)
        self.assertEqual(len(self.enqueued), 1)

    def test_a_workflow_job_that_was_running_is_failed_and_never_run_again(self):
        job = self.job(RUN_WORKFLOW, 'running', args=[7], attempts=1)
        boot_sweep.run(now=NOW, tasks=self.tasks)
        self.assertEqual(self.enqueued, [])
        job.refresh_from_db()
        self.assertEqual((job.state, job.finished_at), ('failed', NOW))
        self.assertIn('Interrupted by an app restart while running', job.error)

    def test_a_task_nobody_wrote_a_rule_for_is_failed_in_either_state(self):
        jobs = [self.job('some.new.task', 'queued'), self.job('some.new.task', 'running')]
        boot_sweep.run(now=NOW, tasks={'some.new.task': 'T'})
        self.assertEqual(self.enqueued, [])
        for job in jobs:
            job.refresh_from_db()
            self.assertEqual(job.state, 'failed')
            self.assertIn('no recovery rule', job.error)

    def test_a_job_whose_task_is_gone_from_this_build_is_failed(self):
        job = self.job(RUN_WORKFLOW, 'queued')
        boot_sweep.run(now=NOW, tasks={})
        job.refresh_from_db()
        self.assertEqual(job.state, 'failed')
        self.assertEqual(self.enqueued, [])

    def test_this_boots_own_rows_and_finished_rows_are_left_alone(self):
        mine = self.job(RUN_WORKFLOW, 'running', boot=background.boot_id())
        done = self.job(RUN_WORKFLOW, 'done', finished_at=NOW)
        boot_sweep.run(now=NOW, tasks=self.tasks)
        self.assertEqual(self.enqueued, [])
        self.assertEqual(BackgroundJob.objects.get(pk=mine.pk).state, 'running')
        self.assertEqual(BackgroundJob.objects.get(pk=done.pk).state, 'done')

    def test_a_row_that_cannot_be_redriven_ends_failed_and_does_not_stop_the_rest(self):
        bad = self.job(DRAIN, 'running')
        ok = self.job(RUN_WORKFLOW, 'queued')
        decide = boot_sweep.decide

        def refuses_one(task, state, attempts):
            if task == DRAIN:
                raise IndexError('list index out of range')
            return decide(task, state, attempts)

        with (
            mock.patch.object(boot_sweep, 'decide', refuses_one),
            self.assertLogs('varic.boot_sweep', 'ERROR'),
        ):
            counts = boot_sweep.run(now=NOW, tasks=self.tasks)
        self.assertEqual([call[0] for call in self.enqueued], [ok.pk])
        bad.refresh_from_db()
        self.assertEqual((bad.state, bad.finished_at), ('failed', NOW))
        self.assertIn('Could not be run again: IndexError', bad.error)
        self.assertEqual(counts['failed'], 1)
        # Nothing another boot left is still `running`, so the next boot finds nothing.
        self.assertFalse(
            BackgroundJob.objects.filter(state='running').exclude(boot_id=background.boot_id())
        )


@tag('desktop')
@override_settings(BACKGROUND_BACKEND='threads')
class InterruptedRuns(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('owner@example.com')
        self.project = mkproject(owner=self.user, name='p')

    def run_in(self, status):
        return WorkflowRun.objects.create(owner=self.user, project=self.project, status=status)

    def test_after_a_restart_nothing_says_running_that_is_not(self):
        run = self.run_in('running')
        step = NodeRun.objects.create(run=run, node_id='n1', node_type='agent', status='running')
        finished = NodeRun.objects.create(run=run, node_id='n0', node_type='trigger', status='done')
        self.assertEqual(boot_sweep.run(now=NOW, tasks={})['runs_failed'], 1)
        run.refresh_from_db()
        step.refresh_from_db()
        finished.refresh_from_db()
        self.assertEqual((run.status, run.error, run.completed_at), ('failed', SENTENCE, NOW))
        self.assertEqual((step.status, step.error, step.completed_at), ('failed', SENTENCE, NOW))
        self.assertEqual((finished.status, finished.error), ('done', ''))
        self.assertFalse(WorkflowRun.objects.filter(status='running').exists())
        self.assertFalse(NodeRun.objects.filter(status='running').exists())

    def test_a_run_waiting_on_a_person_or_the_runner_is_left_waiting(self):
        run = self.run_in('awaiting_approval')
        gate = NodeRun.objects.create(
            run=run, node_id='g', node_type='gate', status='awaiting_approval'
        )
        self.assertEqual(boot_sweep.run(now=NOW, tasks={})['runs_failed'], 0)
        run.refresh_from_db()
        gate.refresh_from_db()
        self.assertEqual((run.status, gate.status, run.error), ('awaiting_approval',) * 2 + ('',))

    def test_a_step_left_running_under_a_waiting_run_goes_back_to_pending(self):
        # A wave sibling whose result was dropped when the gate beside it parked the run.
        # `failed` or `skipped` would read as settled on resume and the step would not run.
        run = self.run_in('awaiting_approval')
        NodeRun.objects.create(run=run, node_id='g', node_type='gate', status='awaiting_approval')
        stale = NodeRun.objects.create(run=run, node_id='a', node_type='agent', status='running')
        self.assertEqual(boot_sweep.run(now=NOW, tasks={})['runs_failed'], 0)
        run.refresh_from_db()
        stale.refresh_from_db()
        self.assertEqual(
            (run.status, stale.status, stale.error), ('awaiting_approval', 'pending', '')
        )
        self.assertFalse(NodeRun.objects.filter(status='running').exists())
        from agentbuilder.workflow.resume import _context_from_done_nodes

        self.assertNotIn('a', _context_from_done_nodes(run))

    def test_finished_runs_keep_their_outcome(self):
        runs = [self.run_in(s) for s in ('done', 'failed', 'rejected', 'handled', 'cancelled')]
        boot_sweep.run(now=NOW, tasks={})
        self.assertEqual(
            [WorkflowRun.objects.get(pk=r.pk).status for r in runs],
            ['done', 'failed', 'rejected', 'handled', 'cancelled'],
        )

    @override_settings(BACKGROUND_BACKEND='celery')
    def test_hosted_cannot_reach_the_sweep(self):
        run = self.run_in('running')
        job = BackgroundJob.objects.create(task=RUN_WORKFLOW, state='queued', boot_id='x')
        with self.assertRaises(ImproperlyConfigured):
            boot_sweep.run(now=NOW, tasks={})
        with self.assertRaises(ImproperlyConfigured):
            boot_sweep.fail_interrupted_runs(NOW)
        self.assertEqual(WorkflowRun.objects.get(pk=run.pk).status, 'running')
        self.assertEqual(BackgroundJob.objects.get(pk=job.pk).state, 'queued')
