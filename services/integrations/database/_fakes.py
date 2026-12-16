"""What the two drivers look like to the engine files, faked: enough of psycopg2 and PyMySQL
for the hermetic suites (`test_live.py`, `test_mysql.py`) and the parity kit to run an engine
file's own `connect` / `fetch` / `run_write` and record what it asked for.

An underscore name, so neither the registry nor the purity scan reads it; no engine imports
it. The feature itself — a real server refusing a write, a real commit, a real refused
password — is `test_live_postgres.py` / `test_live_mysql.py`; a fake proves the wiring and
nothing more (BUILDING_SMART_FEATURES R1's driver twin).
"""

ROWS = [{'id': 1, 'name': 'a'}, {'id': 2, 'name': 'b'}]


class Cursor:
    def __init__(self, rows=ROWS, description=True, rowcount=3):
        self.rows = rows
        self.description = ('id',) if description else None
        self.rowcount = rowcount
        self.executed = []
        self.fetched = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.executed.append(sql)

    def fetchmany(self, n):
        self.fetched.append(n)
        return [dict(r) for r in self.rows[:n]]


class Conn:
    """Both drivers' connection, recording the session calls each engine file makes:
    psycopg2's `set_session` and named cursor, PyMySQL's cursor class. One cursor answers
    every `cursor()` call, so `executed` is the whole statement sequence in order."""

    def __init__(self, cursor, server_version='8.4.0'):
        self._cursor = cursor
        self.server_version = server_version  # PyMySQL: the handshake's version string
        self.session = None  # psycopg2: set_session kwargs
        self.factory = None  # psycopg2: cursor_factory
        self.cursor_name = None  # psycopg2: a named (server-side) cursor
        self.cursor_class = None  # PyMySQL: the cursor class of the LAST cursor() call
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def get_server_info(self):
        return self.server_version

    def set_session(self, **kw):
        self.session = kw

    def cursor(self, cursor_class=None, name=None, cursor_factory=None):
        self.cursor_class = cursor_class
        self.cursor_name = name
        self.factory = cursor_factory
        return self._cursor

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


class _Driver:
    def __init__(self, conn):
        self.conn = conn
        self.connect_kwargs = None

    def connect(self, **kw):
        self.connect_kwargs = kw
        return self.conn


class _PgExtras:
    RealDictCursor = object()


class FakePostgres(_Driver):
    """psycopg2 as `postgres.py` uses it: `connect(**kw)` and `extras.RealDictCursor`."""

    extras = _PgExtras()


class _MySQLCursors:
    SSDictCursor = object()


class FakeMySQL(_Driver):
    """PyMySQL as `mysql.py` uses it: `connect(**kw)` and `cursors.SSDictCursor`."""

    cursors = _MySQLCursors()


#: A public address (example.com's): what a test's made-up database host resolves to, so the
#: cloud plane's guard (`urlguard.judge_host`, R824) judges it and the driver is handed it pinned.
PUBLIC_ADDRESS = '93.184.216.34'


def resolving(*addresses):
    """Every host the cloud plane looks up resolves to `addresses` (default: one public one)."""
    from unittest import mock

    from credentials_core import urlguard

    infos = [(2, 1, 6, '', (a, 0)) for a in (addresses or (PUBLIC_ADDRESS,))]
    return mock.patch.object(urlguard.socket, 'getaddrinfo', return_value=infos)
