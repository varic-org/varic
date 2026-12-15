"""Live database access from a stored connection: a real query, on the host.

Turns a connection's public_config + secrets into a session on the engine the row names —
`public_config['engine']`, Postgres when absent — and runs the statement through that
engine's four calls (`base.Engine`). What is the same for every engine lives here: the
refusals that fire before any driver is touched (no such engine, no host, an empty
statement), the timeouts, the read-only transaction always rolled back, the close, and the
rule that every driver error is CLASSIFIED by the engine before any of its text passes on
(bughunter F3) — a connection-phase failure names the host, the port and the user in its
first line, and that line used to reach the run panel on both planes.

Moved here from `agentbuilder/integrations/db_live.py` (2026-09-18) so the desktop plane
runs the same code; that module re-exports this class. The driver is the engine's to import,
on first use only: the desktop runtime must load without it and say what is missing.
"""

from decimal import Decimal

from credentials_core import urlguard

from .base import (  # noqa: F401  (sentences re-exported: callers and the shards read them here)
    BAD_PORT,
    DUPLICATE_COLUMN,
    EMPTY_QUERY,
    EMPTY_STATEMENT,
    NO_HOST,
    NO_PRIVILEGE,
    NO_SUCH_DATABASE,
    QUERY_TIMEOUT_S,
    READ_ONLY_REFUSED,
    SENTENCES,
    SIGN_IN_REFUSED,
    UNREACHABLE,
    WRITE_TIMEOUT_S,
    unsupported_engine,
)
from .errors import DatabaseError
from .registry import engines


def _plain(value):
    """A driver hands back Decimal, datetime, UUID, bytes — none of which a run's stored
    output (JSON) takes. Numbers stay numbers; everything else becomes its text."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if hasattr(value, 'isoformat'):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).decode('utf-8', 'replace')
    return str(value)


# Rows saved before `engine` was written carry none, and every one of them was Postgres.
DEFAULT_ENGINE = 'postgres'


def _classified(engine, timeout_s, fn, *args):
    """One driver-touching call; whatever escapes it becomes the engine's sentence."""
    try:
        return fn(*args)
    except DatabaseError:
        raise
    except Exception as exc:
        raise DatabaseError(engine.refusal(exc, timeout_s)) from exc


class LiveDatabaseBackend:
    """Implements the DatabaseClient backend surface (`fetch_stuck_jobs`/`reset_row`)
    plus a read-only `fetch`/`run_sql` for the builder's Query node and a committing
    `run_write` for its destructive node."""

    def __init__(self, public_config: dict, secret_config: dict, *, private_ok: bool = True):
        self.cfg = public_config or {}
        self.secrets = secret_config or {}
        # The PLANE (R824). False on a server: the host is judged as R797 judges a URL and dialled
        # at the address judged. True on the user's own machine, which reaches its own network.
        self.private_ok = private_ok

    def _engine(self):
        engine_id = (self.cfg.get('engine') or DEFAULT_ENGINE).lower()
        # ONE scan, read by this call alone: the shared dict is another thread's to refill.
        known = engines()
        engine = known.get(engine_id)
        if engine is None:
            raise DatabaseError(unsupported_engine(engine_id, [e.name for e in known.values()]))
        return engine

    def _connect(self, engine, read_only: bool, timeout_s: int = QUERY_TIMEOUT_S):
        host = (self.cfg.get('host') or '').strip()
        if not host:
            raise DatabaseError(NO_HOST)
        cfg = self.cfg
        if not self.private_ok:
            refusal, addresses = urlguard.judge_host(host)
            if refusal:
                raise DatabaseError(refusal)
            cfg = {**cfg, 'hostaddr': addresses[0]}
        return _classified(
            engine, timeout_s, engine.connect, cfg, self.secrets, timeout_s, read_only
        )

    def fetch(
        self, query: str, read_only: bool = True, limit: int = 500, timeout_s: int = QUERY_TIMEOUT_S
    ) -> dict:
        """`{'rows': [...], 'read_only': <the path this RAN as>}` — the second is what a
        trace event reports, so it says what was enforced rather than what was asked."""
        if not (query or '').strip():
            raise DatabaseError(EMPTY_QUERY)
        engine = self._engine()
        conn = self._connect(engine, read_only, timeout_s)
        try:
            out = _classified(engine, timeout_s, engine.fetch, conn, query, limit, read_only)
            out['rows'] = [{k: _plain(v) for k, v in r.items()} for r in out['rows']]
            return out
        finally:
            if read_only:
                try:
                    conn.rollback()
                except Exception:  # noqa: BLE001 — closing is what matters; nothing committed
                    pass
            conn.close()

    def run_sql(self, query: str, read_only: bool = True, limit: int = 500) -> list:
        return self.fetch(query, read_only=read_only, limit=limit)['rows']

    def run_write(self, sql: str, timeout_s: int = WRITE_TIMEOUT_S) -> dict:
        """Execute a destructive statement (UPDATE/DELETE/…) and COMMIT. Returns the
        affected row count. Used by the builder's destructive (dest) node — keep it
        behind a Human gate."""
        if not (sql or '').strip():
            raise DatabaseError(EMPTY_STATEMENT)
        engine = self._engine()
        conn = self._connect(engine, read_only=False, timeout_s=timeout_s)
        try:
            result = _classified(engine, timeout_s, engine.run_write, conn, sql)
            _classified(engine, timeout_s, conn.commit)
            return result
        finally:
            conn.close()

    # --- DatabaseClient backend surface (for the declared connector capabilities) -
    def fetch_stuck_jobs(self, **params) -> list:
        return self.run_sql(params.get('query') or 'SELECT 1 WHERE false', read_only=True)

    def reset_row(self, row_id) -> dict:
        conn = self._connect(self._engine(), read_only=False)
        try:
            with conn.cursor() as cur:
                cur.execute(self.cfg.get('reset_sql') or 'SELECT %s', [row_id])
                conn.commit()
            return {'row_id': row_id, 'status': 'ok'}
        finally:
            conn.close()
