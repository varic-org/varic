"""Tests for conditional routing (WS-A A2).

A branch node selects which labelled edges the executor follows; unreached nodes
become SKIPPED and never run. Straight-line graphs (no labels) are unaffected —
every node is taken — which the existing suites already cover.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase

from agentbuilder.contracts import NodeContext, NodeSpec
from agentbuilder.models import NodeRun, WorkflowRun
from agentbuilder.nodes import build_node_registry
from agentbuilder.workflow import run_workflow
from devtools.models import Project


class _RecordNode:
    """A stub leaf node that records that it ran (for asserting which path took)."""

    spec = NodeSpec(type='record')

    def run(self, ctx: NodeContext):
        return {'ran': ctx.node_id}


class _BoomNode:
    """A stub node that always raises (for failure-routing tests)."""

    spec = NodeSpec(type='boom')

    def run(self, ctx: NodeContext):
        raise RuntimeError('kaboom')


class _Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(name='varic', owner=self.user, github_repo='o/r')
        self.registry = {**build_node_registry(), 'record': _RecordNode()}

    def _run(self, nodes, edges, trigger=None):
        return run_workflow(
            owner=self.user,
            project=self.project,
            nodes=nodes,
            edges=edges,
            node_registry=self.registry,
            trigger_payload=trigger or {},
        )


class BranchRoutingTests(_Base):
    def _diamond(self):
        # trigger -> branch ={{trigger.label}} -> (yes) bug_path / (no) other_path
        nodes = [
            {'id': 'start', 'type': 'trigger', 'config': {}},
            {'id': 'b', 'type': 'branch', 'config': {'value': '{{ trigger.label }}'}},
            {'id': 'bug_path', 'type': 'record', 'config': {}},
            {'id': 'other_path', 'type': 'record', 'config': {}},
        ]
        edges = [
            {'source': 'start', 'target': 'b'},
            {'source': 'b', 'target': 'bug_path', 'branch': 'bug'},
            {'source': 'b', 'target': 'other_path', 'branch': 'other'},
        ]
        return nodes, edges

    def test_takes_only_matching_branch(self):
        nodes, edges = self._diamond()
        run = self._run(nodes, edges, trigger={'label': 'bug'})
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(run.node_runs.get(node_id='bug_path').status, NodeRun.Status.DONE)
        self.assertEqual(run.node_runs.get(node_id='other_path').status, NodeRun.Status.SKIPPED)

    def test_takes_the_other_branch(self):
        nodes, edges = self._diamond()
        run = self._run(nodes, edges, trigger={'label': 'other'})
        run.refresh_from_db()
        self.assertEqual(run.node_runs.get(node_id='bug_path').status, NodeRun.Status.SKIPPED)
        self.assertEqual(run.node_runs.get(node_id='other_path').status, NodeRun.Status.DONE)

    def test_no_matching_branch_skips_both(self):
        nodes, edges = self._diamond()
        run = self._run(nodes, edges, trigger={'label': 'neither'})
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(run.node_runs.get(node_id='bug_path').status, NodeRun.Status.SKIPPED)
        self.assertEqual(run.node_runs.get(node_id='other_path').status, NodeRun.Status.SKIPPED)

    def test_skipped_node_does_not_propagate(self):
        # trigger -> b -(bug)-> p1 -> p2 ; choosing 'other' skips p1 AND its child p2
        nodes = [
            {'id': 'start', 'type': 'trigger', 'config': {}},
            {'id': 'b', 'type': 'branch', 'config': {'value': '{{ trigger.label }}'}},
            {'id': 'p1', 'type': 'record', 'config': {}},
            {'id': 'p2', 'type': 'record', 'config': {}},
        ]
        edges = [
            {'source': 'start', 'target': 'b'},
            {'source': 'b', 'target': 'p1', 'branch': 'bug'},
            {'source': 'p1', 'target': 'p2'},
        ]
        run = self._run(nodes, edges, trigger={'label': 'other'})
        run.refresh_from_db()
        self.assertEqual(run.node_runs.get(node_id='p1').status, NodeRun.Status.SKIPPED)
        self.assertEqual(run.node_runs.get(node_id='p2').status, NodeRun.Status.SKIPPED)


class FailureRoutingTests(_Base):
    """Reserved edge labels ('failure', '✓') + on_failure='continue' routing +
    the 'handled' terminal status (honest workflow status Wave 2)."""

    def setUp(self):
        super().setUp()
        self.registry['boom'] = _BoomNode()

    def _record(self, *ids):
        return [{'id': i, 'type': 'record', 'config': {}} for i in ids]

    def test_failure_edge_never_follows_on_success(self):
        nodes = [{'id': 'start', 'type': 'trigger', 'config': {}}, *self._record('ok', 'a', 'b')]
        edges = [
            {'source': 'start', 'target': 'ok'},
            {'source': 'ok', 'target': 'a'},
            {'source': 'ok', 'target': 'b', 'branch': 'failure'},
        ]
        run = self._run(nodes, edges)
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(run.node_runs.get(node_id='a').status, NodeRun.Status.DONE)
        self.assertEqual(run.node_runs.get(node_id='b').status, NodeRun.Status.SKIPPED)

    def test_success_follows_check_label_and_unlabeled(self):
        nodes = [
            {'id': 'start', 'type': 'trigger', 'config': {}},
            *self._record('ok', 'a', 'b', 'c'),
        ]
        edges = [
            {'source': 'start', 'target': 'ok'},
            {'source': 'ok', 'target': 'a', 'branch': '✓'},
            {'source': 'ok', 'target': 'b'},
            {'source': 'ok', 'target': 'c', 'branch': 'failure'},
        ]
        run = self._run(nodes, edges)
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(run.node_runs.get(node_id='a').status, NodeRun.Status.DONE)
        self.assertEqual(run.node_runs.get(node_id='b').status, NodeRun.Status.DONE)
        self.assertEqual(run.node_runs.get(node_id='c').status, NodeRun.Status.SKIPPED)

    def test_failure_continue_routes_only_failure_edges(self):
        nodes = [
            {'id': 'start', 'type': 'trigger', 'config': {}},
            {'id': 'boom', 'type': 'boom', 'config': {'on_failure': 'continue'}},
            *self._record('a', 'b', 'c'),
        ]
        edges = [
            {'source': 'start', 'target': 'boom'},
            {'source': 'boom', 'target': 'a'},
            {'source': 'boom', 'target': 'b', 'branch': '✓'},
            {'source': 'boom', 'target': 'c', 'branch': 'failure'},
        ]
        run = self._run(nodes, edges)
        run.refresh_from_db()
        self.assertEqual(run.status, 'handled')
        self.assertEqual(run.node_runs.get(node_id='a').status, NodeRun.Status.SKIPPED)
        self.assertEqual(run.node_runs.get(node_id='b').status, NodeRun.Status.SKIPPED)
        self.assertEqual(run.node_runs.get(node_id='c').status, NodeRun.Status.DONE)
        boom_nr = run.node_runs.get(node_id='boom')
        self.assertEqual(boom_nr.status, NodeRun.Status.FAILED)
        self.assertIn('kaboom', boom_nr.error)
        self.assertEqual(
            boom_nr.outputs,
            {
                'error': {'kind': 'infra', 'message': 'kaboom', 'node': 'boom', 'ticket_id': ''},
                'branch': 'failure',
            },
        )

    def test_failure_continue_without_failure_edge_ends_handled(self):
        # on_failure='continue' but the user wired NO ✗ edge: the failure has nowhere
        # to route, downstream success-path nodes are skipped, and the run must end
        # HANDLED (the failure stays visible) — never 'done', never a wedged 'running'.
        nodes = [
            {'id': 'start', 'type': 'trigger', 'config': {}},
            {'id': 'boom', 'type': 'boom', 'config': {'on_failure': 'continue'}},
            *self._record('a'),
        ]
        edges = [
            {'source': 'start', 'target': 'boom'},
            {'source': 'boom', 'target': 'a'},
        ]
        run = self._run(nodes, edges)
        run.refresh_from_db()
        self.assertEqual(run.status, 'handled')
        self.assertEqual(run.node_runs.get(node_id='boom').status, NodeRun.Status.FAILED)
        self.assertEqual(run.node_runs.get(node_id='a').status, NodeRun.Status.SKIPPED)

    def test_failure_without_continue_fails_run(self):
        nodes = [
            {'id': 'start', 'type': 'trigger', 'config': {}},
            {'id': 'boom', 'type': 'boom', 'config': {}},
            *self._record('a'),
        ]
        edges = [
            {'source': 'start', 'target': 'boom'},
            {'source': 'boom', 'target': 'a'},
        ]
        run = self._run(nodes, edges)
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('kaboom', run.error)

    def test_resume_replays_failure_branch(self):
        # boom fails-and-continues onto a gate that pauses; after the gate settles,
        # the resume must REPLAY boom's 'failure' branch or 'after' gets skipped.
        nodes = [
            {'id': 'start', 'type': 'trigger', 'config': {}},
            {'id': 'boom', 'type': 'boom', 'config': {'on_failure': 'continue'}},
            {'id': 'g', 'type': 'gate', 'config': {'proposals': ['p1']}},
            *self._record('after'),
        ]
        edges = [
            {'source': 'start', 'target': 'boom'},
            {'source': 'boom', 'target': 'g', 'branch': 'failure'},
            {'source': 'g', 'target': 'after'},
        ]
        run = self._run(nodes, edges)
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)

        gate_nr = run.node_runs.get(node_id='g')
        gate_nr.status = NodeRun.Status.DONE
        gate_nr.outputs = {'proposals': ['p1'], 'results': []}
        gate_nr.save()
        run = run_workflow(resume=run, node_registry=self.registry)

        run.refresh_from_db()
        self.assertEqual(run.status, 'handled')  # boom's failure still counts
        self.assertEqual(run.node_runs.get(node_id='after').status, NodeRun.Status.DONE)
