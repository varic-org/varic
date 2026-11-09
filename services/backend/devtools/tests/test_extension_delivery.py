"""How a Build becomes an ADDRESS: the run it fired, and the pull request it ended in.

Split out of `test_extension_workflow.py` when that file crossed the 500-line ceiling. The
seam is a real one rather than a line count: everything here is about what a build can be
POINTED AT afterwards — the run id the extension links to, and the delivery the run parks on
so the pull request lands in its own activity. The parent file is about the arc running.

The base class comes from the parent, the same way the parent takes `ArcTestCase` from
`test_extension_arc` — one fixture, three files, no third copy of a project and a packet.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_delivery
"""

import os
from unittest import mock

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User

from agentbuilder import extension_trigger
from agentbuilder.models import NodeRun, WorkflowRun, WorkflowRunCallback
from devtools.models import DevToolsTicket, ExtensionToken, Project
from devtools.tests.test_extension_arc import entry, packet
from devtools.tests.test_extension_ingest import BUILDS_URL
from devtools.tests.test_extension_workflow import PointerWorkflowTestCase


class PointerRunLookupTests(PointerWorkflowTestCase):
    """`See the build ↗` — the extension has to be told which run its build made.

    The 202 cannot answer it: the run is created in `_dispatch`, after the response has
    gone. So the POLL answers it, and the answer is read back out of the trigger payload
    the fire wrote — no new column, no migration.
    """

    def test_a_build_finds_the_run_it_fired(self):
        build = self.make_build()
        run = self.run_graph(build)
        self.assertEqual(extension_trigger.run_for(build).id, run.id)

    def test_a_build_that_fired_nothing_has_no_run(self):
        # The fallback path: no active Pointer workflow, the arc runs on its own celery
        # task, and there is no run to link to. None is the honest answer.
        build = self.make_build()
        self.assertIsNone(extension_trigger.run_for(build))

    def test_one_build_never_picks_up_another_builds_run(self):
        first = self.make_build()
        self.run_graph(first)
        second_packet = packet([entry('e_9', ['t_1'])], ['t_1'])
        second_packet['build_id'] = 'bld_second'
        second_packet['idempotency_key'] = 'key_second'
        second = self.make_build(second_packet)
        self.assertIsNone(extension_trigger.run_for(second))

    def test_the_poll_hands_the_extension_both_halves_of_the_link(self):
        build = self.make_build()
        run = self.run_graph(build)
        _row, token = ExtensionToken.mint(self.user, 'Work Chrome')
        resp = self.client.get(
            f'{BUILDS_URL}{build.build_id}/',
            HTTP_AUTHORIZATION=f'Bearer {token}',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(body['project_id'], self.project.id)
        self.assertEqual(body['run_id'], run.id)

    def test_the_poll_says_which_plane_the_project_runs_on(self):
        # The panel suppresses its per-row run link and swaps the footer go-button for a
        # "watch it in the desktop app" caption for LOCAL-plane builds — it can only do
        # that if the poll says which plane this is. Additive and defaulted: an older
        # backend that never sends it leaves the panel exactly as it behaves today.
        build = self.make_build()
        _row, token = ExtensionToken.mint(self.user, 'Work Chrome')
        auth = {'HTTP_AUTHORIZATION': f'Bearer {token}'}
        body = self.client.get(f'{BUILDS_URL}{build.build_id}/', **auth).json()
        self.assertIs(body['local'], False)
        self.project.execution_mode = 'local'
        self.project.save(update_fields=['execution_mode'])
        body = self.client.get(f'{BUILDS_URL}{build.build_id}/', **auth).json()
        self.assertIs(body['local'], True)

    def test_a_workflow_layer_that_cannot_answer_never_takes_the_status_with_it(self):
        # The poll is what tells a designer their build FAILED. A lookup that raised would
        # replace that sentence with a 500.
        build = self.make_build()
        with mock.patch(
            'agentbuilder.models.WorkflowRun.objects.filter', side_effect=RuntimeError('boom')
        ):
            self.assertIsNone(extension_trigger.run_for(build))


class AwaitTicketsTests(PointerWorkflowTestCase):
    """`await_tickets` — the general runner-wait, in the graph that first needed one.

    GENERAL, not Pointer-shaped: it takes `ticket_ids` from whatever is upstream, so any
    graph that queues work can wait for that work to be delivered. The Pointer default
    leaves it blank and it falls back to the queued tickets of the build flowing through,
    which is what keeps that graph free of bindings.
    """

    def test_it_waits_on_ticket_ids_it_was_GIVEN_not_only_a_build(self):
        """The clause that makes it reusable. A graph with no extension build in it at all
        can still wait for tickets it queued some other way."""
        from agentbuilder.run_builder import AwaitTicketsExec

        build = self.make_build()
        self.run_graph(build)  # queues a ticket the normal way
        ticket = DevToolsTicket.objects.filter(project=self.project).first()

        run = WorkflowRun.objects.create(owner=self.user, project=self.project)
        node = AwaitTicketsExec(self.project)
        ctx = mock.Mock(run=run, node_id='wait', config={'ticket_ids': ticket.id})
        with self.assertRaises(Exception) as caught:  # PauseSignal
            node.run(ctx)
        self.assertEqual(type(caught.exception).__name__, 'PauseSignal')
        self.assertEqual(
            WorkflowRunCallback.objects.filter(workflow_run=run, ticket=ticket).count(), 1
        )

    def test_a_ticket_in_another_project_is_not_waitable(self):
        """A graph must not learn when somebody else's ticket was delivered."""
        from agentbuilder.run_builder import AwaitTicketsExec

        other_user = User.objects.create(username='not-me')
        other = Project.objects.create(owner=other_user, name='theirs', github_repo='o/t')
        theirs = DevToolsTicket.objects.create(
            id='X-001',
            project=other,
            owner=other_user,
            status='queued',
            what_to_do='do',
            acceptance_criteria='ac',
        )
        run = WorkflowRun.objects.create(owner=self.user, project=self.project)
        node = AwaitTicketsExec(self.project)
        ctx = mock.Mock(run=run, node_id='wait', config={'ticket_ids': theirs.id})
        out = node.run(ctx)  # returns rather than parking: nothing it may wait on
        self.assertEqual(out['waiting'], 0)
        self.assertEqual(WorkflowRunCallback.objects.filter(workflow_run=run).count(), 0)

    def test_a_build_that_queued_nothing_does_not_park(self):
        """Parking on a delivery that was never dispatched is how a run waits forever.

        The reported build: every mark came back class C, nothing was queued, and there
        is no pull request coming. The run must finish.
        """
        # A packet with no active marks: no envelope is minted, nothing to wait for.
        build = self.make_build(packet([], []))
        run = self.run_graph(build)

        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        node = NodeRun.objects.get(run=run, node_id='deliver')
        self.assertEqual(node.status, NodeRun.Status.DONE)
        self.assertEqual(node.outputs['pr_url'], '')
        self.assertEqual(node.outputs['waiting'], 0)

    def test_a_ticket_ALREADY_delivered_is_not_something_to_wait_for(self):
        """The empty case one step further: there is a ticket, and its delivery already
        happened. No resume is coming for it, so parking is parking until the reaper.
        """
        from agentbuilder.run_builder import AwaitTicketsExec
        from devtools.models import Run, RunJob

        build = self.make_build()
        self.run_graph(build)
        ticket = DevToolsTicket.objects.filter(project=self.project).first()
        pr = 'https://github.com/o/r/pull/4'
        coding = Run.objects.create(
            owner=self.user, project=self.project, status=Run.Status.DONE, pr_url=pr
        )
        RunJob.objects.create(
            run=coding,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.DONE,
            pr_url=pr,
        )

        run = WorkflowRun.objects.create(owner=self.user, project=self.project)
        ctx = mock.Mock(run=run, node_id='wait', config={'ticket_ids': ticket.id})
        out = AwaitTicketsExec(self.project).run(ctx)  # returns rather than parking

        self.assertEqual(out['waiting'], 0)
        self.assertEqual(out['pr_url'], pr)
        self.assertEqual(out['ticket_ids'], [ticket.id])
        self.assertEqual(out['run_status'], 'done')
        self.assertEqual(WorkflowRunCallback.objects.filter(workflow_run=run).count(), 0)

    def test_a_build_that_queued_work_parks_and_names_what_it_waits_for(self):
        build = self.make_build()
        run = self.run_graph(build)

        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        node = NodeRun.objects.get(run=run, node_id='deliver')
        self.assertEqual(node.status, NodeRun.Status.AWAITING_APPROVAL)
        # One callback per queued ticket — that is what the resume path claims.
        self.assertEqual(
            WorkflowRunCallback.objects.filter(workflow_run=run, node_id='deliver').count(),
            DevToolsTicket.objects.filter(project=self.project).count(),
        )

    def test_the_pull_request_reaches_the_node_when_the_runner_delivers(self):
        build = self.make_build()
        run = self.run_graph(build)
        self.deliver(build, pr_url='https://github.com/o/r/pull/9')

        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        node = NodeRun.objects.get(run=run, node_id='deliver')
        self.assertEqual(node.outputs['pr_url'], 'https://github.com/o/r/pull/9')
        self.assertEqual(node.outputs['run_status'], 'done')


class AwaitTicketsWaitsForEveryTicketTests(PointerWorkflowTestCase):
    """Two tickets, two runner Runs — still ONE delivery.

    One build is one envelope ticket now, so a Pointer build alone can no longer produce
    this shape — but the node is GENERAL, and a stream can still carry more than one
    ticket (an answered question's amend rides beside the envelope, and any graph may
    pass explicit ids). The node registers one callback per ticket under ONE node_id,
    and un-parking on the first callback would publish whichever Run happened to land
    first while abandoning the rest. These pin the multi-ticket wait semantics.
    """

    def two_ticket_run(self):
        """The shipped graph, with `deliver` waiting on the envelope AND a second queued
        ticket on the same project — the amend-beside-the-envelope shape."""
        build = self.make_build()
        extra = DevToolsTicket.objects.create(
            id='EXTRA-01',
            project=self.project,
            owner=self.user,
            status=DevToolsTicket.Status.QUEUED,
            what_to_do='an amend riding the same workstream',
            acceptance_criteria=[],
        )
        d = self.definition
        nodes = [dict(n) for n in d.nodes]
        for n in nodes:
            if n['id'] == 'deliver':
                n['config'] = {
                    **n['config'],
                    'cfg': {'ticket_ids': [f'EXT-{build.build_id}', extra.id]},
                }
        d.nodes = nodes
        d.customized = True
        d.save(update_fields=['nodes', 'customized'])
        run = self.run_graph(build, definition=d)
        envelope = DevToolsTicket.objects.get(id=f'EXT-{build.build_id}')
        tickets = [envelope, extra]
        self.assertEqual(
            WorkflowRunCallback.objects.filter(workflow_run=run, node_id='deliver').count(), 2
        )
        return run, tickets

    def terminal_run(self, ticket, *, pr_url, status=None):
        """A Run for this ticket that reached terminal WITHOUT anything resuming on it —
        what the runner's own clock leaves behind when it beats the node to the park."""
        from devtools.models import Run, RunJob

        run = Run.objects.create(
            owner=self.user,
            project=self.project,
            status=status or Run.Status.DONE,
            pr_url=pr_url,
        )
        RunJob.objects.create(
            run=run,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.DONE,
            pr_url=pr_url,
        )
        return run

    def deliver_ticket(self, ticket, *, pr_url, status=None):
        """Play ONE runner poll: a Run carrying exactly this ticket."""
        from agentbuilder.tasks import resume_workflow_from_run

        run = self.terminal_run(ticket, pr_url=pr_url, status=status)
        resume_workflow_from_run(run.id)
        return run

    def test_the_node_stays_parked_until_the_last_ticket_is_delivered(self):
        wf, tickets = self.two_ticket_run()
        pr = 'https://github.com/o/r/pull/9'

        self.deliver_ticket(tickets[0], pr_url=pr)

        wf.refresh_from_db()
        node = NodeRun.objects.get(run=wf, node_id='deliver')
        self.assertEqual(wf.status, WorkflowRun.Status.AWAITING_APPROVAL)
        self.assertEqual(node.status, NodeRun.Status.AWAITING_APPROVAL)

        self.deliver_ticket(tickets[1], pr_url=pr)

        wf.refresh_from_db()
        node.refresh_from_db()
        self.assertEqual(wf.status, WorkflowRun.Status.DONE)
        self.assertEqual(node.status, NodeRun.Status.DONE)
        self.assertEqual(node.outputs['pr_url'], pr)
        self.assertEqual(node.outputs['ticket_ids'], sorted(t.id for t in tickets))

    def test_a_run_that_failed_to_PUSH_is_never_reported_as_delivered(self):
        """THE OVERRIDE MUST NOT SWALLOW A REAL FAILURE.

        `_failure_of` classifies a FAILED Run as `(True, run.error_kind or 'agent', …)`,
        and `error_kind` is a free CharField filled with whatever the runner sent — the
        runner emits the literal `'delivery'` for a failed `git push`
        (`services/runner/delivery.py:129`) and for "PR delivery produced no PR" (:206).

        So the reused-PR override, which keys on `kind == 'delivery'`, matched a genuinely
        FAILED run: the code was never pushed, and the node published a SIBLING's pr_url
        and went DONE. `delivery.py:125` records this exact class being fixed once in the
        runner — "a failed push used to be print-warned while status stayed 'done', the run
        read as delivered with nothing on the remote". This is that bug, one layer up.

        The override exists only for the ARTIFACT CHECK on a Run that finished cleanly with
        no pr_url of its own. A FAILED run is never covered by it.
        """
        from devtools.models import Run

        wf, tickets = self.two_ticket_run()
        pr = 'https://github.com/o/r/pull/9'

        # Ticket 0 lands the PR for the shared branch.
        self.deliver_ticket(tickets[0], pr_url=pr)
        # Ticket 1's run FAILS to push — error_kind is the runner's literal 'delivery'.
        run = Run.objects.create(
            owner=self.user,
            project=self.project,
            status=Run.Status.FAILED,
            pr_url='',
            error_kind='delivery',
            error_message='git push of codeagent/x failed: permission denied',
        )
        from agentbuilder.tasks import resume_workflow_from_run
        from devtools.models import RunJob

        RunJob.objects.create(
            run=run,
            ticket=tickets[1],
            owner=self.user,
            project=self.project,
            status=RunJob.Status.FAILED,
            pr_url='',
        )
        resume_workflow_from_run(run.id)

        node = NodeRun.objects.get(run=wf, node_id='deliver')
        self.assertEqual(
            node.status,
            NodeRun.Status.FAILED,
            f'a failed push was reported as delivered; outputs={node.outputs}',
        )
        self.assertEqual(node.outputs.get('error', {}).get('kind'), 'delivery')

    def test_a_batch_that_reused_the_pr_does_not_fail_the_node(self):
        """One build = one stream = one branch = one reused PR. Whichever Run opened it
        delivered for both tickets, so the batch that reused it reports no pr_url of its
        own — and the per-Run artifact check would fail the whole workflow on it."""
        wf, tickets = self.two_ticket_run()
        pr = 'https://github.com/o/r/pull/9'

        self.deliver_ticket(tickets[0], pr_url='')  # reused the branch, opened nothing
        self.deliver_ticket(tickets[1], pr_url=pr)

        wf.refresh_from_db()
        node = NodeRun.objects.get(run=wf, node_id='deliver')
        self.assertEqual(wf.status, WorkflowRun.Status.DONE)
        self.assertEqual(node.outputs['pr_url'], pr)

    def test_a_coding_run_that_failed_un_parks_without_waiting_for_the_rest(self):
        """A failure is terminal for the node: waiting on the siblings would park the run
        until the 2h reaper for an answer that cannot change."""
        from devtools.models import Run

        wf, tickets = self.two_ticket_run()

        self.deliver_ticket(tickets[0], pr_url='', status=Run.Status.FAILED)

        wf.refresh_from_db()
        node = NodeRun.objects.get(run=wf, node_id='deliver')
        self.assertEqual(node.status, NodeRun.Status.FAILED)
        self.assertEqual(wf.status, WorkflowRun.Status.FAILED)

    def test_a_ticket_delivered_before_the_node_parked_still_un_parks_it(self):
        """THE RUNNER POLLS ON ITS OWN CLOCK. `queue_changes` makes a ticket claimable two
        nodes before `await_tickets` registers any callback, so a ticket whose Run went
        terminal in that window fired a resume that found nothing to claim. The callback it
        gets afterwards is born stale — nothing will ever fire it — and reading it as
        "still in flight" parks the node until the 2h reaper kills the run.
        """
        wf, tickets = self.two_ticket_run()
        pr = 'https://github.com/o/r/pull/9'

        self.terminal_run(tickets[0], pr_url=pr)  # delivered in the window: no resume ran
        self.deliver_ticket(tickets[1], pr_url='')  # the last poll has to finish the wait

        wf.refresh_from_db()
        node = NodeRun.objects.get(run=wf, node_id='deliver')
        self.assertEqual(
            wf.status, WorkflowRun.Status.DONE, f'parked forever; outputs={node.outputs}'
        )
        self.assertEqual(node.status, NodeRun.Status.DONE)
        self.assertEqual(node.outputs['pr_url'], pr)

    def test_neither_ticket_delivering_a_pr_is_still_a_delivery_failure(self):
        wf, tickets = self.two_ticket_run()

        self.deliver_ticket(tickets[0], pr_url='')
        self.deliver_ticket(tickets[1], pr_url='')

        wf.refresh_from_db()
        node = NodeRun.objects.get(run=wf, node_id='deliver')
        self.assertEqual(node.status, NodeRun.Status.FAILED)
        self.assertEqual(node.outputs['error']['kind'], 'delivery')
