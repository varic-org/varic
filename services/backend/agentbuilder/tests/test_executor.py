"""Conformance proof for the generic executor (Block 3).

This is the Level-0 acceptance test: the four frozen seams compose into a working
run. A stub graph runs end-to-end, an upstream node's output flows into a
downstream node's config through a {{ ref }} binding, and the run + per-node
records persist. If this passes, the engine is genuinely generic — the real node
types just plug into the same registry.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase

from agentbuilder.contracts import NodeContext, NodeSpec
from agentbuilder.models import NodeRun, WorkflowRun
from agentbuilder.workflow import STUB_NODES, run_workflow
from agentbuilder.workflow.state import CycleError, topo_sort
from devtools.models import Project


class _Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(name='varic', owner=self.user, github_repo='o/r')


class TopoSortTests(_Base):
    def test_orders_dependencies_first(self):
        nodes = [{'id': 'b', 'type': 'echo'}, {'id': 'a', 'type': 'constant'}]
        edges = [{'source': 'a', 'target': 'b'}]
        order = [n['id'] for n in topo_sort(nodes, edges)]
        self.assertEqual(order, ['a', 'b'])

    def test_cycle_raises(self):
        nodes = [{'id': 'a', 'type': 'echo'}, {'id': 'b', 'type': 'echo'}]
        edges = [{'source': 'a', 'target': 'b'}, {'source': 'b', 'target': 'a'}]
        with self.assertRaises(CycleError):
            topo_sort(nodes, edges)

    def test_unknown_edge_node_raises(self):
        with self.assertRaises(ValueError):
            topo_sort([{'id': 'a', 'type': 'echo'}], [{'source': 'a', 'target': 'ghost'}])


class ExecutorConformanceTests(_Base):
    def _run(self, nodes, edges, trigger=None):
        return run_workflow(
            owner=self.user,
            project=self.project,
            nodes=nodes,
            edges=edges,
            node_registry=STUB_NODES,
            trigger_payload=trigger or {},
        )

    def test_output_flows_through_a_binding(self):
        # constant(value="hi") -> echo(text="{{ c1.value }}")  => echo emits "hi"
        nodes = [
            {'id': 'c1', 'type': 'constant', 'config': {'value': 'hi'}},
            {'id': 'e1', 'type': 'echo', 'config': {'text': '{{ c1.value }}'}},
        ]
        edges = [{'source': 'c1', 'target': 'e1'}]
        run = self._run(nodes, edges)

        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertIsNotNone(run.completed_at)
        self.assertEqual(run.node_runs.count(), 2)

        echo_run = run.node_runs.get(node_id='e1')
        self.assertEqual(echo_run.status, NodeRun.Status.DONE)
        self.assertEqual(echo_run.inputs['text'], 'hi')  # binding resolved before run
        self.assertEqual(echo_run.outputs['text'], 'hi')  # and carried through
        self.assertEqual(echo_run.trace[0]['kind'], 'echo')

    def test_trigger_payload_is_bindable(self):
        nodes = [{'id': 'e1', 'type': 'echo', 'config': {'text': 'PR {{ trigger.pr }}'}}]
        run = self._run(nodes, [], trigger={'pr': 42})
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(run.node_runs.get(node_id='e1').outputs['text'], 'PR 42')

    def test_unknown_node_type_fails_the_run(self):
        run = self._run([{'id': 'x', 'type': 'mystery', 'config': {}}], [])
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('mystery', run.error)

    def test_bad_binding_fails_the_node_and_run(self):
        nodes = [{'id': 'e1', 'type': 'echo', 'config': {'text': '{{ trigger.missing }}'}}]
        run = self._run(nodes, [], trigger={'pr': 1})
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)

    def test_node_raise_is_recorded(self):
        class Boom:
            spec = NodeSpec(type='boom')

            def run(self, ctx: NodeContext):
                raise RuntimeError('kaboom')

        run = run_workflow(
            owner=self.user,
            project=self.project,
            nodes=[{'id': 'b1', 'type': 'boom', 'config': {}}],
            edges=[],
            node_registry={'boom': Boom()},
            trigger_payload={},
        )
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        node_run = run.node_runs.get(node_id='b1')
        self.assertEqual(node_run.status, NodeRun.Status.FAILED)
        self.assertIn('kaboom', node_run.error)
        self.assertIn('kaboom', run.error)
