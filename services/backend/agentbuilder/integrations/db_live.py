"""Live database access from a stored Connection — now `integrations.database.live`, re-exported.

Moved out on 2026-09-18 so the desktop plane runs the same executor
(`orchestrator/workflow_nodes_database.py`). This path stays: `run_builder` imports the
class from here, `api_workflow_connections.generate_query` does too, and
`devtools/test_conn_state.py` patches `agentbuilder.integrations.db_live.LiveDatabaseBackend`
by name. A re-export, never a copy — the two planes must run ONE class.
"""

from integrations.database.errors import (
    DatabaseError,  # noqa: F401  (re-exported: one class, two names)
)
from integrations.database.live import (
    LiveDatabaseBackend,  # noqa: F401  (re-exported: the executor)
)
