"""The MySQL engine: PyMySQL, an unbuffered cursor for reads, error-code-classified refusals.

PyMySQL because it is pure Python: the desktop runtime bundles it with no libmysqlclient to
find on a customer's machine (`bundle-python.sh` verifies the import, as it does psycopg2).

Read-only is enforced by the SESSION, the TRANSACTION and the STATEMENT SHAPE, never by
parsing the SQL — the same call as Postgres's, met with what MySQL offers: the connection
opens with autocommit off, `SET SESSION TRANSACTION READ ONLY` makes read-only the session's
default, `START TRANSACTION READ ONLY` opens the one the query runs in, and the query runs
as a derived table — `SELECT * FROM (<sql>\n) AS varic_ro`, one statement — which only a
row-returning statement fits; `live.py` always rolls the transaction back. The transaction
alone was not enough (bughunter, live): a CALL of a procedure whose body COMMITs and opens
its own READ WRITE transaction wrote rows through it, `SELECT … INTO OUTFILE` wrote a file
on the host, `FLUSH TABLES` ran, and a lone `START TRANSACTION READ WRITE` replaced it.
Inside the derived table each of those — and every INSERT/UPDATE/DELETE/CREATE, SET, SHOW,
EXPLAIN, LOCK TABLES, HANDLER, LOAD DATA, XA, DO — is a syntax error (1064) refused by the
server's parser, reported with the generic sentence because 1064 is also what a typo raises;
`SELECT … INTO` inside it is 3954 and `SELECT … FOR UPDATE`, which does parse, is the
transaction's 1792 — both the read-only sentence. A multi-statement string is a syntax
error either way: CLIENT.MULTI_STATEMENTS is never requested. What the wrap costs, and the
help text says: "Query steps run your SQL as a sub-select, so use a row-returning statement;
alias duplicate column names; SHOW/EXPLAIN need the step's read-only switch off." Two
result columns sharing a name are 1060 (their own sentence — unwrapped they silently
collapsed into one dict key), and a trailing `;` must go before wrapping — trailing
whitespace and `;` only, normalisation, not parsing.

Two timeouts, because MySQL's `MAX_EXECUTION_TIME` times SELECT statements ONLY: it is set per
session to `timeout_s` and cuts a query with 3024; PyMySQL's `read_timeout`, one second longer
so the server's precise cut speaks first, is the backstop for a write hung on a lock (2013,
"timed out"), which the server would otherwise let run for ever.

MariaDB speaks this engine too (R835), told apart by the handshake's version string (it
contains "MariaDB"; no extra round trip). It has no `MAX_EXECUTION_TIME` — setting it was
1193 on EVERY call — so it gets `max_statement_time`, in seconds, which times every statement,
writes included, and cuts with 1969. Everything else is the same SQL and holds the same way,
proven live against MariaDB 11 (`test_live_mysql.py`): the read-only session and transaction,
`sql_select_limit`, the derived-table wrap, 1792 for `SELECT … FOR UPDATE` and for
NEXTVAL/SETVAL on a sequence. Two answers differ: `SELECT … INTO OUTFILE` is 1064 (MariaDB's
parser refuses INTO inside a derived table) — refused, generic sentence — and MariaDB's own
`… RETURNING` writes are 1064 too. An interrupted `DO` ends as a success on MariaDB, so a
timed-out `DO SLEEP(n)` write reports no error after the cut.

Every driver error is CLASSIFIED before any of its text passes on (F3): a connection-phase
failure names the user and the client host (1045), the database (1049) or the server (2003)
in its one line — and so does a PRIVILEGE refusal, at connect (1044: no access to the named
database; 1130/1129: this host may not connect) or at query time (1142/1143/1370: no SELECT
on a table, a column, no EXECUTE on a routine), whose line carries `'user'@'<the runner's
own address>'`. Query-time errors otherwise keep their first line — SQL context only.

The row cap is the SERVER'S: `sql_select_limit` is set to `limit` before the query, so a
SELECT with no LIMIT of its own stops at the cap and the unbuffered cursor has nothing left
to drain on close. Closing it used to read (and discard) every remaining row, for as long as
MAX_EXECUTION_TIME allowed, before the rows in hand came back — 500 rows of a big table in
one full statement timeout.

The driver is imported on first use only: the desktop runtime must load without it and say
what is missing.
"""

import ssl

from . import tls
from .base import (
    DUPLICATE_COLUMN,
    NO_PRIVILEGE,
    NO_SUCH_DATABASE,
    READ_ONLY_REFUSED,
    SIGN_IN_REFUSED,
    UNREACHABLE,
    Engine,
    driver_missing,
    port_of,
    timed_out,
)
from .errors import DatabaseError

_NAME = 'MySQL'
_DRIVER = 'pymysql'
_PORT = 3306
# `read_timeout` sits this far past MAX_EXECUTION_TIME so a cut query reports the server's
# 3024 and not the client giving up first.
_CLIENT_GRACE_S = 1
DRIVER_MISSING = driver_missing(_NAME, _DRIVER)

_SIGN_IN = (1045, 1130, 1129)  # wrong password; this host may not connect / is blocked
_NO_DATABASE = (1049,)
_NO_PRIVILEGE = (1044, 1142, 1143, 1370)  # database / table / column / routine access denied
_UNREACHABLE = (2003, 2005, 2006, 2013)
_NO_ENCRYPTION = (2026,)  # the client requires TLS and the server's handshake offers none
_TIMED_OUT = (3024, 1969)  # MySQL's MAX_EXECUTION_TIME; MariaDB's max_statement_time
# 1792: a locking read inside the transaction; 1568: a mode change while it is open; 3954:
# `SELECT … INTO OUTFILE/DUMPFILE/@var` — INTO cannot sit inside the read-only wrap.
_READ_ONLY = (1792, 1568, 3954)
_DUPLICATE_COLUMN = (1060,)


def _driver():
    """The driver, imported on first use so the package loads without it."""
    try:
        import pymysql
        import pymysql.cursors  # noqa: F401  (the unbuffered dict cursor lives here)
    except ImportError as exc:
        raise DatabaseError(DRIVER_MISSING) from exc
    return pymysql


def _statement_timeout(conn, timeout_s):
    # The handshake's version string, no round trip: MariaDB has no MAX_EXECUTION_TIME (1193
    # on every call) and its max_statement_time is seconds, timing EVERY statement. MySQL's
    # times SELECT only; `read_timeout` caps a write there.
    if 'MariaDB' in conn.get_server_info():
        return f'SET SESSION max_statement_time={timeout_s}'
    return f'SET SESSION MAX_EXECUTION_TIME={int(timeout_s * 1000)}'


def connect(public_config, secret, timeout_s, read_only):
    encryption = {'ssl': tls.context(public_config)} if tls.required(public_config) else {}
    conn = _driver().connect(
        # The address the cloud plane judged (`live._connect`), else the name.
        host=public_config.get('hostaddr') or (public_config.get('host') or '').strip(),
        port=port_of(public_config, _PORT),
        database=public_config.get('database') or None,
        user=public_config.get('user'),
        password=secret.get('password'),
        connect_timeout=8,
        read_timeout=timeout_s + _CLIENT_GRACE_S,
        write_timeout=timeout_s + _CLIENT_GRACE_S,
        autocommit=False,
        **encryption,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(_statement_timeout(conn, timeout_s))
            if read_only:
                cur.execute('SET SESSION TRANSACTION READ ONLY')
                cur.execute('START TRANSACTION READ ONLY')
    except Exception:
        conn.close()  # the socket is open and `live.py` never sees this connection
        raise
    return conn


def fetch(conn, sql, limit, read_only):
    if read_only:
        # The statement shape: only a row-returning statement parses inside a derived table.
        # Trailing whitespace and `;` are stripped first (a trailing `;` is a syntax error
        # inside the wrap — normalisation, not parsing); the newline before the close keeps
        # a trailing line comment from swallowing it.
        # Concatenated, not one f-string: a backslash inside an f-string's braces needs python
        # 3.12, and a box imports this on its distro's 3.10.
        sql = 'SELECT * FROM (' + sql.rstrip('; \t\r\n') + '\n) AS varic_ro'
    with conn.cursor() as cur:
        # The cap, on the server: a SELECT with no LIMIT of its own stops here, so closing
        # the unbuffered cursor below never has a table's worth left to drain.
        cur.execute(f'SET SESSION sql_select_limit={int(limit)}')
    with conn.cursor(_driver().cursors.SSDictCursor) as cur:
        cur.execute(sql)
        rows = [dict(r) for r in cur.fetchmany(limit)] if cur.description else []
    return {'rows': rows, 'read_only': read_only}


def run_write(conn, sql):
    with conn.cursor() as cur:
        cur.execute(sql)
        return {'rowcount': cur.rowcount}


def _message(exc):
    text = exc.args[1] if len(exc.args) > 1 else str(exc)
    lines = (str(text) or '').strip().splitlines()
    return lines[0].strip() if lines else ''


def refusal(exc, timeout_s):
    """MySQL's error number first — every driver error carries one as `args[0]`; a bare
    socket error carries an errno there instead and is the server not answering."""
    if isinstance(exc, OSError):
        return UNREACHABLE
    # PyMySQL wraps a failed TLS handshake in its generic 2003, the reason kept beside it.
    if isinstance(getattr(exc, 'original_exception', None), ssl.SSLCertVerificationError):
        return tls.UNVERIFIED
    code = exc.args[0] if exc.args and isinstance(exc.args[0], int) else None
    if code in _NO_ENCRYPTION:
        return tls.NO_ENCRYPTION
    if code in _TIMED_OUT:
        return timed_out(timeout_s)
    if code in _SIGN_IN:
        return SIGN_IN_REFUSED
    if code in _NO_DATABASE:
        return NO_SUCH_DATABASE
    if code in _NO_PRIVILEGE:
        return NO_PRIVILEGE
    if code in _READ_ONLY:
        return READ_ONLY_REFUSED
    if code in _DUPLICATE_COLUMN:
        return DUPLICATE_COLUMN
    if code in _UNREACHABLE:
        # 2013 is also what the client's own read_timeout raises — the write the server
        # would not time. Its text is sniffed for that and DISCARDED.
        if code == 2013 and 'timed out' in _message(exc).lower():
            return timed_out(timeout_s)
        return UNREACHABLE
    if code:  # a server-side error at query time: SQL context, no connection detail
        return f'database error: {_message(exc)[:200]}'
    return f'database error: {type(exc).__name__}'


ENGINE = Engine(
    id='mysql',
    name=_NAME,
    default_port=_PORT,
    driver=_DRIVER,
    connect=connect,
    fetch=fetch,
    run_write=run_write,
    refusal=refusal,
)
