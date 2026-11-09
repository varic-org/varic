"""The contract one engine file meets, and the refusal vocabulary every engine shares.

An engine is a module in this package exposing `ENGINE = Engine(...)` — nothing else
registers it (`registry.py` discovers by walking the package). `live.py` picks the engine a
connection's `public_config['engine']` names and delegates the four driver-touching calls
below; everything around them — the no-engine, no-host and empty-statement refusals, the
timeouts, the rollback of a read-only transaction, closing the connection — is the same for
every engine and stays in `live.py`.

The sentences here are what a person reads when a step fails. None of them may carry a word
llm_core's scrubber blanks (token, credential, secret, password, …) or the user reads
'AI service error' where the reason should be — `test_nodes.py` pins that over every engine.
"""

from dataclasses import dataclass
from typing import Any, Protocol

from .errors import DatabaseError

NO_HOST = 'this database connection has no host — set one in Integrations'
BAD_PORT = 'the port on this database connection is not a number — fix it in Integrations'
EMPTY_QUERY = 'this query step has no SQL to run'
EMPTY_STATEMENT = 'this write step has no statement to run'
SIGN_IN_REFUSED = 'the database refused the sign-in stored on this connection'
NO_SUCH_DATABASE = 'the database named on the connection does not exist'
UNREACHABLE = 'could not reach the database named on the connection'
READ_ONLY_REFUSED = 'the database refused the statement — a query step runs read-only'
NO_PRIVILEGE = 'the database refused this — the user on the connection lacks the privilege for it'
DUPLICATE_COLUMN = 'two columns share a name — alias one of them'
SENTENCES = (
    NO_HOST,
    BAD_PORT,
    EMPTY_QUERY,
    EMPTY_STATEMENT,
    SIGN_IN_REFUSED,
    NO_SUCH_DATABASE,
    UNREACHABLE,
    READ_ONLY_REFUSED,
    NO_PRIVILEGE,
    DUPLICATE_COLUMN,
)

QUERY_TIMEOUT_S = 60
WRITE_TIMEOUT_S = 300


def timed_out(seconds) -> str:
    return f'the statement exceeded {seconds} second{"" if seconds == 1 else "s"}'


def first_line(exc) -> str:
    lines = (str(exc) or '').strip().splitlines()
    return lines[0].strip() if lines else ''


def port_of(public_config: dict, default: int) -> int:
    """The row's port as a number, `default` when blank. The form's port field is free text,
    so this is where `'5432a'` becomes a sentence instead of "database error: ValueError" —
    before any driver is dialled."""
    raw = str(public_config.get('port') or '').strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        raise DatabaseError(BAD_PORT) from None


def driver_missing(name: str, driver: str) -> str:
    return f'the {name} driver ({driver}) is not installed in this runtime'


def unsupported_engine(engine_id: str, names) -> str:
    return f'engine {engine_id!r} is not supported yet ({" / ".join(names)} only)'


class Connect(Protocol):
    """Open a session; `timeout_s` caps every statement it will run. The engine decides how
    `read_only` is enforced (Postgres and MySQL: the session AND the statement shape)."""

    def __call__(
        self, public_config: dict, secret: dict, timeout_s: float, read_only: bool
    ) -> Any: ...


class Fetch(Protocol):
    """`{'rows': [dict, …] (at most `limit`), 'read_only': <the path this RAN as>}`."""

    def __call__(self, conn: Any, sql: str, limit: int, read_only: bool) -> dict: ...


class RunWrite(Protocol):
    """Execute one committing statement; `{'rowcount': n}`. The caller commits and closes."""

    def __call__(self, conn: Any, sql: str) -> dict: ...


class Refusal(Protocol):
    """The sentence for a driver error — classified, its text DISCARDED unless it is
    query-time SQL context. Never a host, a port, a user, or a word the scrubber blanks."""

    def __call__(self, exc: BaseException, timeout_s: float) -> str: ...


@dataclass(frozen=True)
class Engine:
    id: str  # the value stored in public_config['engine']
    name: str  # what the UI shows
    default_port: int
    driver: str  # import name, imported LAZILY inside the engine file
    connect: Connect
    fetch: Fetch
    run_write: RunWrite
    refusal: Refusal
