"""`query_database` — the project's connected databases, as ONE chat tool
(GENERAL_CHAT_SPLIT_PLAN Phase 3, D2a — R410 proposal).

"How many users used intercept in the last 30 days" is answered by the database the project
already connected on the Integrations page, and the engine that answers it is the one the
workflow canvas has used since 2026-09-18: `live.LiveDatabaseBackend`, whose read path opens
the session `readonly=True`, runs the statement under a server-side cursor and ROLLS THE
TRANSACTION BACK before closing (`live.fetch`'s `finally`, `postgres.py`'s docstring). So the
read-only promise here is not a rule this file asks the model to follow — it is the only path
this file can reach, and the tests assert the rollback and the absent commit on the driver.

NOT A SOURCE. Everything else chat consults is dialled over MCP and reached through the
three-tool catalog (`llm_core/sources/catalog.py`). A database is not: varic owns the driver,
the transaction and the timeout, so the model gets ONE tool with a real schema instead of
three meta-tools wrapping a server's own. It therefore sits BESIDE the catalog — in the code
tools' list on every plane (`read_file`, `grep_code`, `query_database`), and beside the
catalog's three on the stdio proxy and in the prompted protocol, which are the two channels
that carry varic's own tools rather than a vendor's.

ROWS ARE PLAIN DICTS, plane-neutral like `live.py` itself: `{'id', 'name', 'integration',
'public_config', 'enabled', 'secret_config'}` — what `orchestrator/workflow_sources._rows`
and `agentbuilder/agent_sources._rows` both produce. This file never reads a store.

NOTHING RAISES. Every refusal is a SENTENCE naming the connection, because the model reads
the result: an exception here is a dead turn where an unknown name should have been one more
round.

Tests: `integrations/database/tests/test_chat_tool.py` (hermetic, `_fakes.FakePostgres`).
Run from services/:
    python -m unittest integrations.database.tests.test_chat_tool -v
"""

import time

from .errors import DatabaseError
from .live import LiveDatabaseBackend

#: The tool's name on every dialect — one spelling, read by five mounting sites.
NAME = 'query_database'

#: What a call is called in the turn's account, where the person reads it. It says the
#: MECHANISM, not the tool's identifier: "read-only query" is the fact they need.
CALL_LABEL = 'read-only query'

#: AT MOST THIS MANY ROWS REACH THE MODEL, and the true total is reported beside them.
#: A silent truncation is the failure this number exists to prevent: a model handed the
#: first 200 of 5,318 rows with nothing saying so will average them, count them and report
#: the answer as the table's — so it is told the real figure and rewrites with an aggregate
#: instead. 200 is the largest table a small open-weight model can still read in one
#: context without the answer becoming a summary of the rendering.
ROW_CAP = 200

#: A row carrying its own engine under this key is queried through it rather than dialled
#: from here: the team's databases on a member's desktop (`devtools.team_databases`), run on
#: the Varic server that holds the password. The same `fetch` shape, so every line below holds.
BACKEND = 'backend'

#: One cell's characters. A single TEXT column can be a megabyte on its own, and 200 of
#: those is the turn's whole window spent on one row nobody asked to see in full.
_CELL = 200

SPEC = {
    'name': NAME,
    'description': (
        'Run one read-only SQL query against a database this project has connected, and '
        'return its rows. `connection` is a database name from the list in your '
        'instructions; `sql` is one SELECT statement. It runs inside a read-only '
        'transaction that is always rolled back, so anything that would write is refused '
        f'by the database itself. At most {ROW_CAP} rows come back, with the TRUE total '
        'beside them — when you want a number, ask the database for it (count, sum, group '
        'by) rather than counting the rows you were shown.'
    ),
    'input_schema': {
        'type': 'object',
        'properties': {
            'connection': {
                'type': 'string',
                'description': 'the name of one connected database',
            },
            'sql': {'type': 'string', 'description': 'one read-only SQL statement'},
        },
        'required': ['connection', 'sql'],
    },
}

#: Why a name is not queryable, in words true of BOTH reasons. A turn is handed the rows the
#: Sources selection left it, so from here "unticked for this chat" and "never connected"
#: look the same — and saying the project has none tells a person with three that they
#: have none, which the model then repeats.
_NOT_THIS_TURN = (
    'it may be switched off for this chat in Sources, or not connected on the Integrations page'
)


def databases(rows):
    """The rows that ARE databases: `integration == 'database'`, still switched on.

    The integration field is the whole test, deliberately. A row is a database because the
    Integrations page says so, never because it happens to carry a host — an HTTP source
    carries one too, and a tool that decided by shape would dial a logging server with SQL.
    A connection turned off in Integrations is how a human says *don't use this anywhere*,
    so it is not offered here either.
    """
    return [
        row
        for row in (rows or [])
        if row.get('integration') == 'database' and row.get('enabled', True)
    ]


_TERMS = (
    'Each query runs inside a read-only transaction that is rolled back, so nothing you send '
    f'can change anything. At most {ROW_CAP} rows come back and you are told how many there '
    'really are: when the answer is a number, ask the database for the number rather than '
    'counting rows. Name the connection beside any figure you report from it.'
)


def describe(rows) -> str:
    """What the model is TOLD it can query — names, and the terms every query runs on.

    `facts.brief`'s database line: the twin of "SOURCES you may ask, by name". A database
    the model is not told about is a database it answers around, guessing from code what
    the data would say — which is exactly the confident-and-wrong shape the whole honesty
    layer exists to stop.
    """
    known = databases(rows)
    if not known:
        return ''
    return (
        'DATABASES you can query, by name: '
        + ', '.join(row['name'] for row in known)
        + '. '
        + _TERMS
    )


def query_database(rows, connection_name, sql, log=None, private_ok=True) -> str:
    """One read-only query, as the model reads it: the connection's name and its rows.

    `log` is the turn's call list (`Databases.calls`) or None. Every outcome appends exactly
    one entry, so the account the PERSON reads and the answer the MODEL read describe the
    same call — a failed dial that left no trace is a source the account says nothing about.
    """
    name = str(connection_name or '').strip()
    row = _match(databases(rows), name)
    if row is None:
        return _unknown(name, databases(rows))
    statement = str(sql or '').strip()
    if not statement:
        return f'{row["name"]}: no SQL to run — send the statement in `sql`.'
    backend = _backend(row, private_ok)
    started = time.monotonic()
    try:
        got = backend.fetch(statement, read_only=True, limit=ROW_CAP)
    except DatabaseError as exc:
        _record(log, row['name'], started, reason=str(exc))
        return f'{row["name"]}: {exc}'
    except Exception as exc:  # noqa: BLE001 — the model reads the failure, the turn lives
        # The engine classifies every driver error into a sentence before it gets here;
        # anything left is named by TYPE only, because a raw driver line carries the host,
        # the port and the user (`postgres.refusal`'s reason for existing).
        _record(log, row['name'], started, reason=f'database error: {type(exc).__name__}')
        return f'{row["name"]}: database error: {type(exc).__name__}'
    _record(log, row['name'], started, read_only=bool(got['read_only']))
    return _answer(row['name'], got['rows'], backend, statement)


def run(rows, args, log=None, private_ok=True):
    """`(text, is_error)` for one call, in the shape every dialect's dispatcher wants."""
    args = args if isinstance(args, dict) else {}
    text = query_database(
        rows, args.get('connection'), args.get('sql'), log=log, private_ok=private_ok
    )
    return text, False


class Databases:
    """ONE turn's databases: what it may query, and what it did — the object every dialect
    is handed, exactly as `SourcesRuntime` is for the catalog.

    It exists for the second half. The tool itself is a pure function over rows, so without
    a place to record the call there would be no way for the done frame to say a number came
    out of a database — and a number with no account beside it is indistinguishable from one
    the model invented, which is the whole reason "Sources consulted" exists.
    """

    def __init__(self, rows=(), private_ok=True):
        self.rows = databases(rows)
        self.private_ok = private_ok  # the plane: False on a server (`live.LiveDatabaseBackend`)
        self.calls = []
        self._protocol = None

    def any(self) -> bool:
        return bool(self.rows)

    def brief(self) -> str:
        return describe(self.rows)

    def spec(self):
        """The tool spec when there is something to query, else None — a tool offered over
        an empty list is a round spent learning the project has no databases."""
        return SPEC if self.rows else None

    def run(self, args):
        return run(self.rows, args, log=self.calls, private_ok=self.private_ok)

    def names(self):
        """The databases that ANSWERED, in first-read order — the account's `used`."""
        return _distinct(call['source'] for call in self.calls if not call['reason'])

    def unreached(self):
        """The databases that were asked and could not answer, with the reason."""
        seen = {}
        for call in self.calls:
            if call['reason'] and call['source'] not in seen:
                seen[call['source']] = {'name': call['source'], 'reason': call['reason']}
        return [seen[name] for name in seen if name not in set(self.names())]

    def note_protocol(self, name, reason, followed=True):
        """HOW this turn asked, when that was not the server's native tool-calling wire.

        The same member `SourcesRuntime` carries, and here for the same reason: a project
        whose ONLY connection is a database, chatting against a server with no tool wire,
        took the prompted path too — and its reader is owed the same line about how
        reliable the number they are reading is.
        """
        self._protocol = {'name': name, 'reason': reason, 'followed': bool(followed)}

    def protocol(self):
        return self._protocol

    def call_log(self):
        """One row per call that ANSWERED, in the account's own shape (`facts.account`'s
        `calls`). A call that failed is not one: it ran nothing, and it is already reported
        by name and reason in `unreached`, which is where a reader looks for why."""
        return [
            {'source': call['source'], 'tool': call['tool'], 'ms': call['ms']}
            for call in self.calls
            if not call['reason']
        ]


# ── the parts ────────────────────────────────────────────────────────────────


def _match(known, name):
    """The connection this name means. Exact first, then case-insensitively — a model
    retyping a name out of a list gets the case wrong before it gets the name wrong."""
    for row in known:
        if row['name'] == name:
            return row
    lowered = name.lower()
    for row in known:
        if str(row['name']).lower() == lowered:
            return row
    return None


def _backend(row, private_ok=True):
    """The engine the connection names: a server it dials, never a file on this machine.
    Everything above and below this line is written against
    `fetch(sql, read_only, limit) -> {'rows', 'read_only'}`."""
    if row.get(BACKEND) is not None:
        return row[BACKEND]
    return LiveDatabaseBackend(
        row.get('public_config') or {}, row.get('secret_config') or {}, private_ok=private_ok
    )


def _unknown(name, known) -> str:
    """A name THIS TURN has no database for — a SENTENCE listing the ones it does have.

    Never an exception, and never a bare "not found": the model picked the name out of a
    brief it may have paraphrased, and the list is what lets it correct itself in the next
    round instead of concluding the project has no data. And never a claim about the
    PROJECT — `known` is only what this turn was left with (`_NOT_THIS_TURN`).
    """
    named = name or '(no connection named)'
    if not known:
        return f'{named} is not available to this turn — {_NOT_THIS_TURN}. No database is.'
    have = ', '.join(row['name'] for row in known)
    return (
        f'{named} is not a database this turn can query — {_NOT_THIS_TURN}. '
        f'These are available: {have}.'
    )


def _answer(name, rows, backend, statement) -> str:
    """The result the model reads: the connection, the count it can trust, the rows."""
    if not rows:
        return f'{name} — no rows ({CALL_LABEL}).'
    total = _total(backend, statement) if len(rows) >= ROW_CAP else len(rows)
    if total is None:
        head = (
            f'{name} — showing the first {len(rows)} rows ({CALL_LABEL}); the query matched '
            f'MORE than {ROW_CAP} and the total could not be counted. Ask the database for '
            'the number you want rather than counting these.'
        )
    elif total > len(rows):
        head = (
            f'{name} — showing {len(rows)} of {total} rows ({CALL_LABEL}). The other '
            f'{total - len(rows)} are NOT below: ask the database for the number you want '
            'rather than counting these.'
        )
    else:
        head = f'{name} — {total} row{"" if total == 1 else "s"} ({CALL_LABEL}).'
    return '\n'.join([head, '', *_table(rows)])


def _total(backend, statement) -> int | None:
    """The TRUE number of rows the statement matches, or None when it cannot be had.

    A SECOND read-only transaction, and only when the first one filled the cap: the row
    fetch is one server-side cursor and cannot also report a total, so the choice was
    between a count nobody asked for on every query and one on the queries where the model
    is about to be misled. A statement this cannot wrap (a `SHOW`, a set-returning call
    with no column list) simply has no total, and the caller says so rather than guessing.
    """
    wrapped = f'SELECT count(*) AS varic_total FROM ({statement.rstrip().rstrip(";")}) AS varic_q'
    try:
        got = backend.fetch(wrapped, read_only=True, limit=1)
    except Exception:  # noqa: BLE001 — no total is an honest answer; a dead turn is not
        return None
    rows = got['rows']
    if not rows:
        return None
    try:
        return int(list(rows[0].values())[0])
    except (TypeError, ValueError, IndexError):
        return None


def _table(rows) -> list[str]:
    """The rows as a pipe table — what `AnswerMarkdown` already renders and what every
    model reads without instruction. Columns come from the FIRST row; a row missing one
    shows blank rather than shifting the table under it."""
    columns = list(rows[0].keys())
    lines = [' | '.join(columns), ' | '.join('---' for _ in columns)]
    for row in rows:
        lines.append(' | '.join(_cell(row.get(column)) for column in columns))
    return lines


def _cell(value) -> str:
    if value is None:
        return ''
    text = str(value).replace('|', '\\|').replace('\n', ' ')
    return text if len(text) <= _CELL else text[:_CELL] + '…'


def _record(log, name, started, *, read_only=False, reason=''):
    if log is None:
        return
    log.append(
        {
            'source': name,
            # The path the query RAN as, off the ENGINE's own answer — never the path it was
            # asked for. `live.fetch` returns one precisely so a report says what was
            # enforced; a row labelled 'query' would mean the read-only path did not hold.
            'tool': CALL_LABEL if read_only else 'query',
            'ms': int((time.monotonic() - started) * 1000),
            'reason': reason,
        }
    )


def _distinct(values):
    out = []
    for value in values:
        if value not in out:
            out.append(value)
    return out
