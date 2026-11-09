"""The database connectors — one engine per file, discovered, run through one executor.

A `query` or `dest` node on the cloud plane (`agentbuilder/rb_nodes.py`) and on the desktop
plane (`orchestrator/workflow_nodes_database.py`) is a three-line adapter over `nodes.py`:
the plane supplies a resolver `(connection_id) -> LiveDatabaseBackend` from its own store,
and the failure it wants raised. The executor, the refusals and the engine dispatch are
here, once. `live.py` picks the engine a row names; the engine file (`postgres.py`, …) is
the only place that knows a driver.

ADDING AN ENGINE IS ONE FILE. Drop `<engine>.py` in this package exposing
`ENGINE = Engine(...)` (`base.py` says what it carries) and it is registered: `engine_ids()`
walks the package, there is no list to append to, and the catalog both planes serve
(`integrations.catalog`) offers it the next time it is asked. The driver stays a lazy
import inside the engine file, so the package loads on a machine without it and a step
refuses with a sentence — `test_integrations_purity.py` pins that for every engine.
"""

from .errors import DatabaseError
from .live import LiveDatabaseBackend
from .nodes import DestExec, QueryExec
from .registry import ENGINES, engine_for, engine_ids

__all__ = [
    'ENGINES',
    'DatabaseError',
    'DestExec',
    'LiveDatabaseBackend',
    'QueryExec',
    'engine_for',
    'engine_ids',
]
