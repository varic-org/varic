"""The builder node executors that carry no connector of their own: the trigger,
the two database nodes, the structural passthrough, and the gate's no-op
approval handler.

Lifted verbatim out of `run_builder.py` (2026-08-22 file-size paydown), the same
shape the `exec_*` modules took in the 2026-08-21 pass. `run_builder` re-exports
every name, so `_registry` and the suite still reach them all as before.

The two database nodes are adapters over `integrations.database.nodes` (2026-09-18): the
executor, its refusals and its trace event are shared with the desktop plane; what is this
plane's is
the resolver `run_builder._connection_resolver` hands in and the NodeFailure raised. The
old `DestExec` passed GREEN on a missing connection or statement (`{'written': False}`)
— the exact pass-through R118/R129 forbid; the shared one fails by sentence.
"""

from integrations.database import nodes as db_nodes

from .agent_sources import DIALLED
from .contracts import NodeSpec
from .workflow.executor import NodeFailure


class TriggerExec:
    spec = NodeSpec(type='trigger')

    def run(self, ctx):
        return dict(ctx.config.get('_payload') or {})


def _infra(message):
    return NodeFailure(message, kind='infra')


def connection_id(cid) -> int | None:
    """The row a step's `connection` names, read one way for its stamp and its resolver."""
    try:
        return int(cid)
    except (TypeError, ValueError):
        return None


def _dialled(ctx):
    """Stamp the step before it reads, so a failed read still hides its inputs."""
    if (row_id := connection_id(ctx.config.get('connection'))) is not None:
        ctx.emit({'kind': DIALLED, 'connection_ids': [row_id]})


class QueryExec(db_nodes.QueryExec):
    spec = NodeSpec(type='query')

    def __init__(self, conns):
        super().__init__(conns, _infra)  # conns: (connection_id) -> LiveDatabaseBackend

    def run(self, ctx):
        _dialled(ctx)
        return super().run(ctx)


class DestExec(db_nodes.DestExec):
    """Destructive DB write (UPDATE/DELETE) — the 'dest' node. Runs a committing
    statement against a database Connection. Keep it behind a Human gate; the SQL
    can reference upstream values via {{ bindings }} (e.g. a loop row's id)."""

    spec = NodeSpec(type='dest')

    def __init__(self, conns):
        super().__init__(conns, _infra)  # conns: (connection_id) -> LiveDatabaseBackend

    def run(self, ctx):
        _dialled(ctx)
        return super().run(ctx)


class PassthroughExec:
    """A structural node (`loop_end`): passes its input forward."""

    spec = NodeSpec(type='noop')

    def run(self, ctx):
        inp = ctx.config.get('input')
        return inp if isinstance(inp, dict) else {'value': inp}


class _NoopHandler:
    """Gate approval for builder runs doesn't execute connector actions yet — the
    gate is a checkpoint. Settles the run without side effects."""

    def read_source(self, *a, **k):
        return None

    def run_query(self, *a, **k):
        return []

    def execute_action(self, capability, params, connection):
        return {'approved': True}
