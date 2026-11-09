"""Tests for the Level-0 workflow graph model (Seam 1).

These guard the *shape* of the seam the parallel Level-1 workstreams build
against: a secret-free WorkflowDefinition (DAG of nodes+edges), a WorkflowRun
that snapshots the spec, and NodeRuns whose outputs are the durable state a
gated run resumes from.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase

from agentbuilder.models import NodeRun, WorkflowDefinition, WorkflowRun
from devtools.models import Project


class _Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(name='varic', owner=self.user, github_repo='o/r')


class WorkflowDefinitionTests(_Base):
    def test_persists_a_dag_of_nodes_and_edges(self):
        wf = WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='PR review',
            nodes=[
                {'id': 'n1', 'type': 'trigger', 'integration': 'github', 'config': {}},
                {'id': 'n2', 'type': 'agent', 'config': {'profile': 'security'}},
            ],
            edges=[{'source': 'n1', 'target': 'n2'}],
        )
        wf.refresh_from_db()
        self.assertEqual(wf.version, 1)
        self.assertTrue(wf.is_active)
        self.assertEqual(len(wf.nodes), 2)
        self.assertEqual(wf.edges[0]['target'], 'n2')

    def test_defaults_are_empty_and_secret_free(self):
        wf = WorkflowDefinition.objects.create(owner=self.user, project=self.project, name='empty')
        self.assertEqual(wf.nodes, [])
        self.assertEqual(wf.edges, [])
        # The model has no credential field — capabilities are referenced by id.
        field_names = {f.name for f in WorkflowDefinition._meta.get_fields()}
        self.assertFalse(
            {'secret', 'token', 'credential', 'api_key'} & field_names,
            'WorkflowDefinition must stay secret-free (portable across hosts)',
        )


class WorkflowRunTests(_Base):
    def test_run_snapshots_spec_and_defaults_to_running(self):
        wf = WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='wf',
            nodes=[{'id': 'n1', 'type': 'trigger'}],
            edges=[],
        )
        run = WorkflowRun.objects.create(
            owner=self.user,
            project=self.project,
            definition=wf,
            spec={'nodes': wf.nodes, 'edges': wf.edges},
            trigger_payload={'pr_ref': 'o/r#42', 'via': 'cli'},
        )
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.RUNNING)
        self.assertEqual(run.spec['nodes'][0]['id'], 'n1')
        self.assertEqual(run.trigger_payload['pr_ref'], 'o/r#42')

    def test_definition_delete_keeps_the_run(self):
        wf = WorkflowDefinition.objects.create(owner=self.user, project=self.project, name='wf')
        run = WorkflowRun.objects.create(
            owner=self.user, project=self.project, definition=wf, spec={'nodes': [], 'edges': []}
        )
        wf.delete()
        run.refresh_from_db()
        self.assertIsNone(run.definition_id)  # SET_NULL — the run record survives


class NodeRunTests(_Base):
    def _run(self):
        return WorkflowRun.objects.create(
            owner=self.user, project=self.project, spec={'nodes': [], 'edges': []}
        )

    def test_node_outputs_are_durable_and_keyed_by_graph_node_id(self):
        run = self._run()
        nr = NodeRun.objects.create(
            run=run,
            node_id='n2',
            node_type='agent',
            inputs={'pr': 'o/r#42'},
            outputs={'verdict': 'changes_requested'},
            status=NodeRun.Status.DONE,
        )
        nr.refresh_from_db()
        self.assertEqual(nr.node_id, 'n2')
        self.assertEqual(nr.outputs['verdict'], 'changes_requested')
        self.assertEqual(run.node_runs.count(), 1)

    def test_cascades_with_its_run(self):
        run = self._run()
        NodeRun.objects.create(run=run, node_id='n1', node_type='trigger')
        run.delete()
        self.assertEqual(NodeRun.objects.count(), 0)
