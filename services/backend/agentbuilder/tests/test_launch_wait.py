"""What still counts as in flight, and which run a reaper is allowed to fail.

Two defects that only exist once ONE node parks on MANY callbacks (`await_tickets`;
`launch_run` registers exactly one, which is why neither was reachable before):

  * a ticket delivered BEFORE its callback existed leaves that callback PENDING with
    nothing left to fire it — read as "still in flight", the node parks until the reaper;
  * the reaper then failed the whole run off a leftover callback belonging to a node the
    run had long since left, killing a run parked on a perfectly healthy coding run.

They compose: the first is what makes leftover PENDING callbacks common.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh agentbuilder.tests.test_launch_wait
"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils.timezone import now as timezone_now

from devtools.models import DevToolsTicket, ExtensionBuild, Project, Run, RunJob

from ..models import NodeRun, WorkflowDefinition, WorkflowRun, WorkflowRunCallback
from ..run_builder import run_definition
from ..tasks import LAUNCH_CALLBACK_TTL_HOURS, reap_stale_launch_callbacks, resume_workflow_from_run

PR_URL = 'https://github.com/o/r/pull/7'


class _Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(
            harness_id='claude', name='varic', owner=self.user, github_repo='o/r'
        )

    def ticket(self, ticket_id, branch=''):
        return DevToolsTicket.objects.create(
            id=ticket_id,
            project=self.project,
            owner=self.user,
            status='in_progress',
            what_to_do='do',
            acceptance_criteria='ac',
            runner_branch=branch,
        )

    def coding_run(self, ticket, *, status=Run.Status.DONE, pr_url=''):
        """The Run/RunJob pair a runner claim + completion leaves behind for one ticket."""
        job_status = {
            Run.Status.DONE: RunJob.Status.DONE,
            Run.Status.FAILED: RunJob.Status.FAILED,
        }.get(status, RunJob.Status.RUNNING)
        run = Run.objects.create(
            owner=self.user, project=self.project, status=status, pr_url=pr_url
        )
        RunJob.objects.create(
            run=run,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=job_status,
            pr_url=pr_url,
        )
        return run

    def _age(self, cb):
        WorkflowRunCallback.objects.filter(id=cb.id).update(
            created_at=timezone_now() - timedelta(hours=LAUNCH_CALLBACK_TTL_HOURS + 1)
        )


class WaitOutcomeTests(_Base):
    """A sibling callback is in flight only while the work behind it still is."""

    def _two_ticket_wait(self, *, early_status):
        """One node, two callbacks: an early ticket whose Run went terminal before its
        callback existed, and a late one whose completion is claiming right now."""
        # Lazy: exec_launch resolves run_builder at class-definition time, so importing it
        # first from a test module is the wrong end of that cycle (rb_ns.py).
        from ..exec_launch import wait_outcome

        wf = WorkflowRun.objects.create(
            owner=self.user, project=self.project, status=WorkflowRun.Status.AWAITING_APPROVAL
        )
        early, late = self.ticket('T-1', branch='codeagent/t-1'), self.ticket('T-2')
        self.coding_run(early, status=early_status, pr_url=PR_URL)
        stale = WorkflowRunCallback.objects.create(workflow_run=wf, node_id='deliver', ticket=early)
        late_run = self.coding_run(late)
        cb = WorkflowRunCallback.objects.create(
            workflow_run=wf,
            node_id='deliver',
            ticket=late,
            state=WorkflowRunCallback.State.FIRED,
        )
        return stale, wait_outcome(cb, late_run, late)

    def test_a_ticket_delivered_before_its_callback_existed_is_not_in_flight(self):
        """`queue_changes` makes a ticket claimable two nodes before `await_tickets`
        registers anything. A ticket delivered in that window fired a resume that found no
        callback to claim, so the callback it later gets is born stale — nothing will ever
        fire it, and treating it as in flight parks the node until the 2h reaper."""
        stale, (waiting, delivered) = self._two_ticket_wait(early_status=Run.Status.DONE)

        self.assertFalse(waiting, 'the node stayed parked on work that had already finished')
        self.assertEqual(delivered['pr_url'], PR_URL)
        self.assertEqual(delivered['ticket_ids'], ['T-1', 'T-2'])
        self.assertEqual(delivered['branch'], 'codeagent/t-1')
        stale.refresh_from_db()
        self.assertEqual(stale.state, WorkflowRunCallback.State.PENDING)  # nothing ever fires it

    def test_a_ticket_whose_run_already_failed_is_not_in_flight_either(self):
        _stale, (waiting, _delivered) = self._two_ticket_wait(early_status=Run.Status.FAILED)
        self.assertFalse(waiting)

    def test_a_sibling_still_running_keeps_the_node_parked(self):
        """The half that must not regress: real work in flight is still worth waiting for."""
        _stale, (waiting, delivered) = self._two_ticket_wait(early_status=Run.Status.RUNNING)
        self.assertTrue(waiting)
        self.assertEqual(delivered, {})


class ReaperScopeTests(_Base):
    """An expired callback may only fail the run it is actually still parking."""

    def _parked_on_the_second_node(self):
        """trigger → launch(first) → launch(second), resumed once: parked on `second`."""
        d = WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='wf',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {}},
                {'id': 'first', 'type': 'launch_run', 'config': {'cfg': {'objective': 'One'}}},
                {'id': 'second', 'type': 'launch_run', 'config': {'cfg': {'objective': 'Two'}}},
            ],
            edges=[
                {'source': 'start', 'target': 'first'},
                {'source': 'first', 'target': 'second'},
            ],
        )
        wf = run_definition(d, owner=self.user, project=self.project)
        first_ticket = DevToolsTicket.objects.get(id=f'WF-{wf.id}-1')
        resume_workflow_from_run(self.coding_run(first_ticket, pr_url=PR_URL).id)
        wf.refresh_from_db()
        self.assertEqual(wf.status, WorkflowRun.Status.AWAITING_APPROVAL)
        self.assertEqual(wf.node_runs.get(node_id='first').status, NodeRun.Status.DONE)
        return wf

    def test_a_leftover_from_a_finished_node_never_fails_a_run_parked_elsewhere(self):
        """The shape `await_tickets` produces: several callbacks under one node_id, one of
        them never fired. The node is long DONE and the run has moved on — expiring that
        leftover must not kill the healthy coding run the run is now parked on."""
        wf = self._parked_on_the_second_node()
        leftover = WorkflowRunCallback.objects.create(
            workflow_run=wf, node_id='first', ticket=self.ticket('T-9')
        )
        self._age(leftover)

        self.assertIn('expired 1', reap_stale_launch_callbacks())

        wf.refresh_from_db()
        self.assertEqual(
            wf.status, WorkflowRun.Status.AWAITING_APPROVAL, 'a healthy run was reaped'
        )
        self.assertEqual(wf.error, '')
        self.assertEqual(
            wf.node_runs.get(node_id='second').status, NodeRun.Status.AWAITING_APPROVAL
        )
        leftover.refresh_from_db()
        self.assertEqual(leftover.state, WorkflowRunCallback.State.EXPIRED)

    def test_the_node_the_run_is_really_parked_on_is_still_reaped(self):
        """Do not weaken the reaper: a run parked on a dead coding run still dies, loudly."""
        wf = self._parked_on_the_second_node()
        self._age(WorkflowRunCallback.objects.get(workflow_run=wf, node_id='second'))

        self.assertIn('expired 1', reap_stale_launch_callbacks())

        wf.refresh_from_db()
        self.assertEqual(wf.status, WorkflowRun.Status.FAILED)
        self.assertIn('did not report back', wf.error)
        self.assertEqual(wf.node_runs.get(node_id='second').status, NodeRun.Status.FAILED)

    def test_a_late_claim_survives_the_reaper_and_its_completion_still_fires(self):
        """End to end on a REAL graph: the callback ages past 2h while its ticket sits
        queued, a runner then claims it (started_at = now), the next beat must NOT
        expire it — and the run's ordinary completion fires the callback and resumes
        the workflow, which is exactly what the old expiry made impossible (the
        resume's pending→fired CAS no-ops against EXPIRED)."""
        wf = self._parked_on_the_second_node()
        cb = WorkflowRunCallback.objects.get(workflow_run=wf, node_id='second')
        self._age(cb)
        DevToolsTicket.objects.filter(pk=cb.ticket_id).update(
            status='in_progress', started_at=timezone_now()
        )

        self.assertIn('expired 0', reap_stale_launch_callbacks())
        cb.refresh_from_db()
        self.assertEqual(cb.state, WorkflowRunCallback.State.PENDING)

        cb.ticket.refresh_from_db()
        resume_workflow_from_run(self.coding_run(cb.ticket, pr_url=PR_URL).id)
        cb.refresh_from_db()
        wf.refresh_from_db()
        self.assertEqual(cb.state, WorkflowRunCallback.State.FIRED, 'the completion no-opped')
        self.assertNotEqual(wf.status, WorkflowRun.Status.FAILED)


class ExtensionCallbackReaperTests(_Base):
    """A queued EXT envelope gets no special wait: 2h queued IS the failure."""

    def _parked_ext(self, *, ticket_status='queued', started_at=None):
        ticket = DevToolsTicket.objects.create(
            id='EXT-bld_01',
            project=self.project,
            owner=self.user,
            status=ticket_status,
            what_to_do='do',
            acceptance_criteria=['ac'],
            started_at=started_at,
        )
        ExtensionBuild.objects.create(
            project=self.project,
            build_id='bld_01',
            idempotency_key=ticket.id,
            origin='https://app.example.com',
        )
        wf = WorkflowRun.objects.create(
            owner=self.user, project=self.project, status=WorkflowRun.Status.AWAITING_APPROVAL
        )
        cb = WorkflowRunCallback.objects.create(workflow_run=wf, node_id='deliver', ticket=ticket)
        self._age(cb)
        return wf, cb

    def test_a_queued_ext_ticket_is_reaped(self):
        _wf, cb = self._parked_ext()
        self.assertIn('expired 1', reap_stale_launch_callbacks())
        cb.refresh_from_db()
        self.assertEqual(cb.state, WorkflowRunCallback.State.EXPIRED)

    def test_a_freshly_claimed_ext_ticket_survives_the_reaper(self):
        """Runner off overnight, claim at hour 3: expiry keys on the CLAIM's clock
        (ticket.started_at) once the ticket has left 'queued'."""
        _wf, cb = self._parked_ext(ticket_status='in_progress', started_at=timezone_now())
        self.assertIn('expired 0', reap_stale_launch_callbacks())
        cb.refresh_from_db()
        self.assertEqual(cb.state, WorkflowRunCallback.State.PENDING, 'a healthy late claim died')

    def test_a_claim_silent_past_the_ttl_is_reaped(self):
        _wf, cb = self._parked_ext(
            ticket_status='in_progress',
            started_at=timezone_now() - timedelta(hours=LAUNCH_CALLBACK_TTL_HOURS + 1),
        )
        self.assertIn('expired 1', reap_stale_launch_callbacks())
        cb.refresh_from_db()
        self.assertEqual(cb.state, WorkflowRunCallback.State.EXPIRED)
