"""The `query` and `dest` executors — what a database node does, on either plane.

Each plane wraps these in an adapter that supplies two things: `conns`, a resolver
`(connection_id) -> LiveDatabaseBackend` over that plane's own connection store (it raises
`DatabaseError` with a sentence when the id names nothing it may spend), and `fail`, a
callable `(message) -> Exception` returning that plane's NodeFailure(kind='infra'). Nothing
else differs between the planes, so nothing else is theirs.

A node that cannot do its job FAILS — no connection selected, a connection missing or
turned off, no host, a driver the runtime lacks, no statement — and never emits `skipped`
with its input passed through: a data step that quietly returns its input is
indistinguishable from one that read something (R12, R129). The sentences below carry none
of the words llm_core's scrubber blanks (token, credential, secret, …), or the user would
read 'AI service error' where the reason should be.
"""

from .base import QUERY_TIMEOUT_S, WRITE_TIMEOUT_S
from .errors import DatabaseError

NO_CONNECTION = 'this step has no database connection selected — pick one on the step'
MISSING_OR_OFF = 'this step names a database connection that is missing or turned off'
NOT_A_DATABASE = 'this step names a connection that is not a database'
NO_SQL = 'this write step has no statement to run'
SENTENCES = (NO_CONNECTION, MISSING_OR_OFF, NOT_A_DATABASE, NO_SQL)


def _timeout(value, default):
    """`statement_timeout` on the step, in seconds; anything but a positive number is the
    default. The backend turns it into the server's `statement_timeout`."""
    try:
        seconds = int(float(value))
    except (TypeError, ValueError):
        return default
    return seconds if seconds > 0 else default


class _DatabaseNode:
    def __init__(self, conns, fail):
        self.conns = conns  # (connection_id) -> LiveDatabaseBackend, or raise DatabaseError
        self.fail = fail  # (message) -> the plane's NodeFailure(kind='infra')

    def _backend(self, cid):
        if not cid:
            raise self.fail(NO_CONNECTION)
        try:
            return self.conns(cid)
        except DatabaseError as exc:
            raise self.fail(str(exc)) from exc

    def _call(self, fn, *args, **kwargs):
        """The backend owns every sentence — it classifies the driver's errors so no
        host, port or user reaches a run panel. Anything else that escapes it is named by
        TYPE only: a raw line is exactly what must not pass through here."""
        try:
            return fn(*args, **kwargs)
        except DatabaseError as exc:
            raise self.fail(str(exc)) from exc
        except Exception as exc:
            raise self.fail(f'database error: {type(exc).__name__}') from exc


class QueryExec(_DatabaseNode):
    def run(self, ctx):
        query = ctx.config.get('query') or ''
        read_only = ctx.config.get('read_only') != 'false'
        timeout_s = _timeout(ctx.config.get('statement_timeout'), QUERY_TIMEOUT_S)
        backend = self._backend(ctx.config.get('connection'))
        got = self._call(backend.fetch, query, read_only=read_only, timeout_s=timeout_s)
        rows = got['rows']
        # `read_only` on the event is the path the backend RAN, not the request.
        ctx.emit({'kind': 'query', 'rows': len(rows), 'read_only': bool(got['read_only'])})
        return {'rows': rows, 'count': len(rows)}


class DestExec(_DatabaseNode):
    """Destructive DB write (UPDATE/DELETE) — the 'dest' node. Runs a committing statement
    against a database connection. Keep it behind a Human gate; the SQL can reference
    upstream values via {{ bindings }} (e.g. a loop row's id)."""

    def run(self, ctx):
        integration = ctx.config.get('integration')
        if integration != 'database':
            raise self.fail(
                f'this write step is set to {integration!r} — only a {"database"!r} write runs'
            )
        cid = ctx.config.get('connection')
        if not cid:
            raise self.fail(NO_CONNECTION)
        sql = ctx.config.get('sql') or ''
        if not sql.strip():
            raise self.fail(NO_SQL)
        timeout_s = _timeout(ctx.config.get('statement_timeout'), WRITE_TIMEOUT_S)
        result = self._call(self._backend(cid).run_write, sql, timeout_s=timeout_s)
        ctx.emit({'kind': 'dest', 'rowcount': result.get('rowcount')})
        return {'written': True, 'rowcount': result.get('rowcount')}
