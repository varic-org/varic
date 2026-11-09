"""Database connector (Level 1 — WS-B B2).

The second connector — and the proof that "add a system = one manifest + its
read/write code, nothing else changes." Where GitHub exercises sources + a
reversible action, the database exercises the OTHER half of the SDK: a **query**
(returns a collection — the rows a triage/for-each fans out over) and a
**destructive** action (reset a row), so the genericity isn't GitHub-shaped.

It declares:
  query   stuck_jobs  (rows of jobs wedged in processing)
  action  reset_row   (DESTRUCTIVE — re-queue/clear a job; gated like everything)

…behind a thin, mockable client. Conforms to the ConnectorHandler protocol
(read_source / run_query / execute_action); import-safe, no I/O until invoked.
"""

from __future__ import annotations

from integrations.database.errors import (
    DatabaseError,  # noqa: F401  (re-exported: one class, two names)
)

from .base import Action, BlastRadius, IntegrationManifest, Query
from .registry import REGISTRY

MANIFEST = IntegrationManifest(
    id='database',
    name='Database',
    queries=(Query(id='stuck_jobs', label='Jobs stuck in processing'),),
    actions=(Action(id='reset_row', label='Reset a row', blast_radius=BlastRadius.DESTRUCTIVE),),
)

REGISTRY.register(MANIFEST)


class DatabaseClient:
    """Thin, mockable database access. Production wires a real connection/cursor;
    tests pass a fake exposing `fetch_stuck_jobs(**params)` and
    `reset_row(row_id)`."""

    def __init__(self, backend):
        self.backend = backend

    def fetch_stuck_jobs(self, **params) -> list:
        return list(self.backend.fetch_stuck_jobs(**params))

    def reset_row(self, row_id) -> dict:
        return self.backend.reset_row(row_id)


class DatabaseConnector:
    """Maps manifest capability ids to client calls (ConnectorHandler)."""

    integration_id = 'database'

    def __init__(self, client: DatabaseClient):
        self.client = client

    def read_source(self, source_id: str, params: dict, connection=None):
        raise DatabaseError(f'unknown source {source_id!r}')

    def run_query(self, query_id: str, params: dict, connection=None) -> list:
        if query_id == 'stuck_jobs':
            return self.client.fetch_stuck_jobs(**(params or {}))
        raise DatabaseError(f'unknown query {query_id!r}')

    def execute_action(self, action_id: str, params: dict, connection=None):
        if action_id == 'reset_row':
            return self.client.reset_row(params['row_id'])
        raise DatabaseError(f'unknown action {action_id!r}')
