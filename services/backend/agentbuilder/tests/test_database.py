"""Database connector: a query → collection and a destructive action."""

from django.test import SimpleTestCase

from agentbuilder.integrations import REGISTRY
from agentbuilder.integrations.database import DatabaseClient, DatabaseConnector, DatabaseError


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
