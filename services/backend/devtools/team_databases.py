"""The team's SQL databases, queried from a member's desktop: AI Chat and agents on that computer
query the databases the workspace connected on its Integrations page, and the password never
leaves the Varic server. The twin of `team_github`.

HOSTED HALF. `listing` rides the team pass (`team_pass.mint`): per database, its name, connection
id, engine and whether it is usable, and the address of the read route -- never a password, a
host or a DSN. `acting` and `fetch` serve that route (`boxlink/database_read.py`): one statement
through the owned engine (`integrations.database.live`), read-only and rolled back, here.

DESKTOP HALF. `rows` turns the listing a scope's live team pass carries into the plain rows
`chat_tool.query_database` reads, each with a `TeamBackend` that posts the SQL to the route with
the pass. Every failure is a `DatabaseError` sentence the tool hands the model, never an
exception the turn dies on.

Only SQL databases (integration 'database'). A later kind rides the same pass under its own key.
"""

from __future__ import annotations

import datetime
import decimal
import hashlib
import json
import uuid

import requests
from django.conf import settings

from credentials_core.state import USABLE, row_state
from integrations.database import chat_tool as chat_db
from integrations.database.base import QUERY_TIMEOUT_S
from integrations.database.errors import DatabaseError

READ_PATH = '/llm/databases/read'
#: A team database's id on this computer: a Varic server's connection id and a local one can
#: share a number.
PREFIX = 'team-'
DATABASE = 'database'
NOT_HERE = (
    'Connection {id} is not a database of this workspace that is switched on. Check it on the '
    'Integrations page of your Varic server.'
)
#: Seconds one query waits for the Varic server, at most: its own query timeout and a margin.
WAIT = QUERY_TIMEOUT_S + 10


def _held(workspaces):
    """The workspace-level databases switched on, for all of `workspaces` in one query."""
    from . import this_computer
    from .credresolve.store import _connection_model

    return (
        _connection_model()
        .objects.filter(
            this_computer.scope_q(),
            project__isnull=True,
            workspace__in=workspaces,
            integration=DATABASE,
            enabled=True,
        )
        .order_by('pk')
    )


def _state(row) -> str:
    from .connection_scope import mode_of

    return row_state(row.public_config, row.integration, mode_of(None))


def _item(row) -> dict:
    state = _state(row)
    return {
        'connection_id': row.id,
        'name': row.name,
        'engine': str((row.public_config or {}).get('engine') or ''),
        'usable': state in USABLE,
        'state': state,
    }


def _listed(items) -> dict:
    if not items:
        return {}
    body = json.dumps(items, sort_keys=True)
    return {
        'items': items,
        'url': f'{settings.PUBLIC_APP_URL}{READ_PATH}',
        'rev': hashlib.sha256(body.encode()).hexdigest()[:16],
    }


def listing(workspace) -> dict:
    """What the pass says of the team's databases; {} when it has none. No secret."""
    return _listed([_item(row) for row in _held([workspace])])


def revs(workspaces) -> dict:
    """`{workspace id: rev}` for the ones with a database, one query for them all: on the pass
    and on `WorkspaceOut` alike, so the desktop mints again when they differ."""
    by = {}
    for row in _held(workspaces):
        by.setdefault(row.workspace_id, []).append(_item(row))
    return {ws: _listed(items)['rev'] for ws, items in by.items()}


def rev(workspace) -> str:
    return listing(workspace).get('rev', '')


def acting(workspace, connection_id):
    """`(row, 200, '')` -- the plain row the engine dials, secret decrypted -- for a database
    of `workspace` that is switched on and usable; else `(None, status, why)`."""
    row = _held([workspace]).filter(pk=connection_id).first()
    if row is None:
        return None, 404, NOT_HERE.format(id=connection_id)
    state = _state(row)
    if state not in USABLE:
        why = f'{row.name} is {state} on your Varic server: fix it on its Integrations page.'
        return None, 409, why
    plain = {
        'name': row.name,
        'public_config': row.public_config,
        'secret_config': row.secret_config,
    }
    return plain, 200, ''


def _cell(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (decimal.Decimal, datetime.date, datetime.time, uuid.UUID)):
        return str(value)
    if isinstance(value, (bytes, memoryview)):
        return f'<{len(bytes(value))} bytes>'
    return str(value)


def fetch(row, sql: str, limit: int) -> dict:
    """One read-only statement, as the route answers it: `{rows, read_only}`, or `{error}` --
    a sentence. No database of this server's own: safe off the request's thread."""
    from integrations.database.live import LiveDatabaseBackend

    from . import local_box

    backend = LiveDatabaseBackend(
        row['public_config'] or {},
        row['secret_config'] or {},
        private_ok=local_box.on_this_computer(),
    )
    try:
        got = backend.fetch(sql, read_only=True, limit=max(1, min(limit, chat_db.ROW_CAP)))
    except DatabaseError as exc:
        return {'error': str(exc)}
    except Exception as exc:  # noqa: BLE001 — a driver line carries host and user; name the type
        return {'error': f'database error: {type(exc).__name__}'}
    rows = [{str(k): _cell(v) for k, v in r.items()} for r in got['rows']]
    return {'rows': rows, 'read_only': bool(got['read_only'])}


# ── the desktop half ─────────────────────────────────────────────────────────


def offered(project=None, agent=None) -> list[dict]:
    """The team's usable databases for work of `project` (or `agent`, or the workspace viewed)
    on this computer, each with `id` (what the picker ticks), the pass and the workspace's name;
    [] off the desktop, signed out, offline, or when the team has none.

    The id is namespaced as the team's GitHub's is (`team-<id>`): a connection id of the Varic
    server and one of this computer's own database can share a number."""
    from .credresolve.team import team_databases

    got = team_databases(project, agent)
    if not got.get('url'):
        return []
    return [
        {
            **item,
            'id': f'{PREFIX}{item["connection_id"]}',
            'url': got['url'],
            'token': got['token'],
            'workspace': got['workspace'],
        }
        for item in got.get('items') or []
        if item.get('usable') and item.get('connection_id') and item.get('name')
    ]


def unknown(ids, project=None, agent=None) -> set[str]:
    """The team databases among `ids` whose fate this work cannot know: all of them while its
    pass is not live, so a save or a move made offline keeps them; none while it is."""
    from .credresolve.team import team_live

    return set() if team_live(project, agent) else {i for i in ids if i.startswith(PREFIX)}


def rows(local, project=None, agent=None) -> list[dict]:
    """The team's databases as `chat_tool` rows, beside this computer's `local` rows.

    A LOCAL CONNECTION WITH THE SAME NAME WINS: the team's is not offered at all, because the
    model asks a database by name and one name must mean one database.
    """
    taken = {str(r['name']).casefold() for r in local}
    return [
        {
            'id': team['id'],
            'name': team['name'],
            'workspace_id': None,
            'integration': DATABASE,
            'public_config': {
                'engine': team.get('engine') or '',
                'host': f'{team["workspace"]}’s Varic server',
            },
            'enabled': True,
            'secret_config': {},
            chat_db.BACKEND: TeamBackend(
                team['url'], team['token'], team['workspace'], team['connection_id']
            ),
        }
        for team in offered(project, agent)
        if team['name'].casefold() not in taken
    ]


class TeamBackend:
    """`LiveDatabaseBackend.fetch`'s shape, run on the Varic server: each fetch is one POST with
    the pass. Holds the pass, never a password."""

    def __init__(self, url, token, workspace, connection_id):
        self.url, self.token = url, token
        self.workspace, self.connection_id = workspace, connection_id

    def fetch(self, query, read_only=True, limit=chat_db.ROW_CAP):
        server = f'{self.workspace}’s Varic server'
        try:
            resp = requests.post(
                self.url,
                json={'connection_id': self.connection_id, 'sql': query, 'limit': limit},
                headers={'Authorization': f'Bearer {self.token}'},
                timeout=WAIT,
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise DatabaseError(
                f'could not reach {server} ({type(exc).__name__}): this computer may be '
                'offline. Try once more.'
            ) from exc
        said = _said(resp)
        status = resp.status_code
        if status == 200 and isinstance(said.get('rows'), list):
            return {'rows': said['rows'], 'read_only': bool(said.get('read_only'))}
        if status == 200 and isinstance(said.get('error'), str):
            raise DatabaseError(said['error'])
        words = _words(said)
        if status == 401:
            raise DatabaseError(
                f'{server} refused this computer’s team pass (401): '
                f'{words or "it is not valid any more"} Sign in to it again in the app.'
            )
        if status == 429:
            raise DatabaseError(
                f'{server} is rate-limiting queries for you. Ask again in a minute.'
            )
        if status in (400, 403, 404, 409) and words:
            raise DatabaseError(words)
        raise DatabaseError(f'{server} could not run the query (HTTP {status}). Try once more.')


def _said(resp) -> dict:
    try:
        body = resp.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _words(said) -> str:
    error = said.get('error')
    message = error.get('message') if isinstance(error, dict) else ''
    return message.strip() if isinstance(message, str) else ''
