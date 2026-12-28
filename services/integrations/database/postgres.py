"""The Postgres engine: psycopg2, a server-side cursor for reads, SQLSTATE-classified refusals.

Read-only is enforced by the SESSION and the STATEMENT SHAPE, never by parsing the SQL, per
the council's call: the query runs as a server-side (named) cursor — `DECLARE … CURSOR FOR
<sql>`, one statement — inside a transaction the session opened read-only, and `live.py`
always rolls that transaction back. `set_session(readonly=True)` alone was a DEFAULT the
simple-query protocol let a multi-statement string flip (`SET TRANSACTION READ WRITE; …`,
`SET transaction_read_only = off; …`, `BEGIN READ WRITE; …; COMMIT` all ran — bughunter
F1, live runs 57/59/61); under a cursor each is a syntax error or a refused mode change,
and a data-modifying CTE is refused by the server. SHOW-style statements stop working
under read-only, accepted.

Every statement runs under a `statement_timeout` (F5), and every driver error is
CLASSIFIED before any of its text passes on (F3): a connection-phase failure names the
host, the port and the user in its first line, and that line used to reach the run panel
on both planes. Query-time errors keep their first line — SQL context only.

The driver is imported on first use only: the desktop runtime must load without it and
say what is missing.
"""

from . import tls
from .base import (
    NO_SUCH_DATABASE,
    SIGN_IN_REFUSED,
    UNREACHABLE,
    Engine,
    driver_missing,
    first_line,
    port_of,
    timed_out,
)
from .errors import DatabaseError

_NAME = 'Postgres'
_DRIVER = 'psycopg2'
_PORT = 5432
_CURSOR = 'varic_ro'
DRIVER_MISSING = driver_missing(_NAME, _DRIVER)


def _driver():
    """The driver, imported on first use so the package loads without it."""
    try:
        import psycopg2
        import psycopg2.extras  # noqa: F401  (the cursor factory lives here)
    except ImportError as exc:
        raise DatabaseError(DRIVER_MISSING) from exc
    return psycopg2


def connect(public_config, secret, timeout_s, read_only):
    # The address the cloud plane judged (`live._connect`); libpq keeps `host` for TLS.
    pinned = {'hostaddr': public_config['hostaddr']} if public_config.get('hostaddr') else {}
    dial = {
        'host': (public_config.get('host') or '').strip(),
        **pinned,
        'port': port_of(public_config, _PORT),
        'dbname': public_config.get('database'),
        'user': public_config.get('user'),
        'password': secret.get('password'),
        'connect_timeout': 8,
        'options': f'-c statement_timeout={int(timeout_s * 1000)}',
    }
    if tls.required(public_config):
        with tls.root_file(public_config) as roots:
            # GSS off: libpq would take a GSS-encrypted session as enough and check no certificate.
            conn = _driver().connect(
                **dial, sslmode='verify-full', sslrootcert=roots, gssencmode='disable'
            )
    else:
        conn = _driver().connect(**dial)
    if read_only:
        conn.set_session(readonly=True, autocommit=False)
    return conn


def fetch(conn, sql, limit, read_only):
    factory = _driver().extras.RealDictCursor
    if read_only:
        with conn.cursor(name=_CURSOR, cursor_factory=factory) as cur:
            cur.itersize = limit
            cur.execute(sql)
            rows = [dict(r) for r in cur.fetchmany(limit)]
    else:
        with conn.cursor(cursor_factory=factory) as cur:
            cur.execute(sql)
            rows = [dict(r) for r in cur.fetchmany(limit)] if cur.description else []
    return {'rows': rows, 'read_only': read_only}


def run_write(conn, sql):
    with conn.cursor() as cur:
        cur.execute(sql)
        return {'rowcount': cur.rowcount}


def refusal(exc, timeout_s):
    """SQLSTATE first; a connection-phase failure has none and is told apart by its type,
    then its text is sniffed and DISCARDED."""
    code = getattr(exc, 'pgcode', None) or ''
    if code == '57014':
        return timed_out(timeout_s)
    if code.startswith('28'):
        return SIGN_IN_REFUSED
    if code == '3D000':
        return NO_SUCH_DATABASE
    if code.startswith('08'):
        return UNREACHABLE
    if code:  # a server-side error at query time: SQL context, no connection detail
        return f'database error: {first_line(exc)[:200]}'
    if type(exc).__name__ == 'OperationalError':  # connect() failed: no code, a leaky line
        low = str(exc).lower()
        if 'does not support ssl' in low:
            return tls.NO_ENCRYPTION
        if 'certificate verify failed' in low or 'server certificate' in low:
            return tls.UNVERIFIED
        if 'password authentication failed' in low:
            return SIGN_IN_REFUSED
        if 'database' in low and 'does not exist' in low:
            return NO_SUCH_DATABASE
        return UNREACHABLE
    return f'database error: {type(exc).__name__}'


ENGINE = Engine(
    id='postgres',
    name=_NAME,
    default_port=_PORT,
    driver=_DRIVER,
    connect=connect,
    fetch=fetch,
    run_write=run_write,
    refusal=refusal,
)
