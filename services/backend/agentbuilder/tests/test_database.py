"""Database connector (WS-B B2) + the stuck-job triage template (T2.2).

Proves the platform generalizes beyond GitHub: a second connector exercising the
OTHER half of the SDK (a query → collection + a destructive action), run through
the same generic engine + gate as PR-review.
"""

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from agentbuilder.graphs import approve_db_triage, db_triage_graph, run_db_triage
from agentbuilder.integrations import REGISTRY
from agentbuilder.integrations.database import DatabaseClient, DatabaseConnector, DatabaseError
from agentbuilder.models import NodeRun, WorkflowRun
from agentbuilder.workflow.state import topo_sort
from devtools.models import Project


class _FakeBackend:
    def __init__(self, rows):
        self._rows = rows
        self.reset = []

    def fetch_stuck_jobs(self, **params):
        return list(self._rows)

    def reset_row(self, row_id):
        self.reset.append(row_id)
        return {'row_id': row_id, 'status': 'requeued'}


class ConnectorTests(SimpleTestCase):
    def test_registered_with_query_and_destructive_action(self):
        m = REGISTRY.get('database')
        self.assertIsNotNone(m.query('stuck_jobs'))
        self.assertEqual(m.action('reset_row').blast_radius.value, 'destructive')
        # surfaced in the palette aggregations
        self.assertTrue(any(q['id'] == 'stuck_jobs' for q in REGISTRY.offered_queries()))

    def test_run_query_returns_rows(self):
        conn = DatabaseConnector(DatabaseClient(_FakeBackend([{'id': 1}, {'id': 2}])))
        self.assertEqual(conn.run_query('stuck_jobs', {}, None), [{'id': 1}, {'id': 2}])

    def test_execute_reset_row(self):
        backend = _FakeBackend([])
        conn = DatabaseConnector(DatabaseClient(backend))
        self.assertEqual(
            conn.execute_action('reset_row', {'row_id': 7}, None)['status'], 'requeued'
        )
        self.assertEqual(backend.reset, [7])

    def test_unknown_capabilities_raise(self):
        conn = DatabaseConnector(DatabaseClient(_FakeBackend([])))
        with self.assertRaises(DatabaseError):
            conn.run_query('nope', {}, None)
        with self.assertRaises(DatabaseError):
            conn.execute_action('nope', {}, None)


class _Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(name='varic', owner=self.user, github_repo='o/r')


class TriageGraphTests(_Base):
    def test_graph_is_a_valid_dag(self):
        nodes, edges = db_triage_graph()
        self.assertEqual(
            [n['id'] for n in topo_sort(nodes, edges)], ['start', 'find', 'propose', 'gate']
        )

    def test_stuck_rows_become_gate_proposals(self):
        backend = _FakeBackend([{'id': 11}, {'id': 22}])
        run = run_db_triage(
            owner=self.user, project=self.project, database_client=DatabaseClient(backend)
        )
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        proposals = run.node_runs.get(node_id='gate').outputs['proposals']
        self.assertEqual([p['params']['row_id'] for p in proposals], [11, 22])
        self.assertEqual(proposals[0]['blast_radius'], 'destructive')
        self.assertEqual(backend.reset, [])  # nothing reset before approval

    def test_no_stuck_rows_completes_without_pausing(self):
        run = run_db_triage(
            owner=self.user, project=self.project, database_client=DatabaseClient(_FakeBackend([]))
        )
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(run.node_runs.get(node_id='gate').status, NodeRun.Status.DONE)

    def test_approving_executes_resets_and_settles_done(self):
        backend = _FakeBackend([{'id': 11}, {'id': 22}])
        client = DatabaseClient(backend)
        run = run_db_triage(owner=self.user, project=self.project, database_client=client)
        run = approve_db_triage(
            run=run, approved_indices=[0, 1], database_client=client, user=self.user
        )
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(backend.reset, [11, 22])

    def test_approving_subset_resets_only_approved(self):
        backend = _FakeBackend([{'id': 11}, {'id': 22}])
        client = DatabaseClient(backend)
        run = run_db_triage(owner=self.user, project=self.project, database_client=client)
        approve_db_triage(run=run, approved_indices=[1], database_client=client, user=self.user)
        self.assertEqual(backend.reset, [22])
