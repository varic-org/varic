"""The team's GitHub, read from a member's desktop: AI Chat on that computer asks about the
repositories the workspace connected on its Integrations page, and the token never leaves the
Varic server.

HOSTED HALF. `listing` rides the team pass (`team_pass.mint`): name, connection id, usable or
not, and the address of the read route -- never the token. `acting` and `call` serve that
route (`boxlink/github_read.py`): one of `github_chat`'s eight fixed GETs, run here.

DESKTOP HALF. `offered` is the listing a scope's live team pass carries; `TeamReads` is the
chat source's session (`call(tool, args, timeout)` / `close()`, as `github_chat.GithubReads`)
that posts `{tool, args}` to the route with the pass. Every failure is a sentence or a
`SourceDown` naming the remedy, never an exception the turn dies on.
"""

from __future__ import annotations

import hashlib
import json

import requests
from django.conf import settings

from agentbuilder.integrations import github_chat
from credentials_core.state import USABLE, row_state
from llm_core.sources.mcp_sdk import SourceDown

READ_PATH = '/llm/github/read'
NO_GITHUB = (
    'This workspace has no GitHub connected. Connect GitHub on the Integrations page of your '
    'Varic server.'
)
#: Tests stand a fake `requests` session in for GitHub here (hosted half).
SESSION = None


def _row(workspace):
    """`(resolved, row, state)` for the GitHub this workspace acts as, or None."""
    from .connection_scope import mode_of, visible
    from .credresolve import resolved_github

    found = resolved_github(None, workspace=workspace)
    if found is None or found.connection_id is None:
        return None
    row = visible(None, workspace).filter(pk=found.connection_id).first()
    if row is None:
        return None
    return found, row, row_state(row.public_config, row.integration, mode_of(None))


def _held(workspaces) -> dict:
    """`{workspace id: row}`: the GitHub each workspace acts as, for all of them in ONE query
    and with nothing decrypted -- its own most preferred row (`preferred_rows`' order), when
    that one is switched on and holds a secret, as `resolve` picks it."""
    from credentials_core import GITHUB, preference_key, recorded_winner_ids

    from . import this_computer
    from .credresolve.store import _connection_model

    rows = _connection_model().objects.filter(
        this_computer.scope_q(),
        project__isnull=True,
        workspace__in=workspaces,
        integration=GITHUB,
        enabled=True,
    )
    by = {}
    for row in rows.order_by('pk'):
        by.setdefault(row.workspace_id, []).append(row)
    out = {}
    for workspace_id, group in by.items():
        winners = recorded_winner_ids(r.public_config for r in group)
        first = min(group, key=lambda r: preference_key(r.pk, r.public_config, winners))
        if first.secret_config_enc:
            out[workspace_id] = first
    return out


def _listed(row) -> dict:
    from .connection_scope import mode_of

    state = row_state(row.public_config, row.integration, mode_of(None))
    said = {
        'connection_id': row.id,
        'name': row.name or 'GitHub',
        'usable': state in USABLE,
        'state': state,
    }
    body = json.dumps(said, sort_keys=True)
    return {
        **said,
        'url': f'{settings.PUBLIC_APP_URL}{READ_PATH}',
        'rev': hashlib.sha256(body.encode()).hexdigest()[:16],
    }


def listing(workspace) -> dict:
    """What the pass says of the team's GitHub; {} when it has none. No secret."""
    row = _held([workspace]).get(workspace.pk)
    return _listed(row) if row is not None else {}


def revs(workspaces) -> dict:
    """`{workspace id: rev}` for the ones that have a GitHub, one query for them all: the
    listing as one string, on the pass and on `WorkspaceOut` alike -- the desktop mints again
    when they differ (GitHub connected, renamed, refused or removed since)."""
    return {ws: _listed(row)['rev'] for ws, row in _held(workspaces).items()}


def rev(workspace) -> str:
    """`revs` for one workspace; '' for none."""
    return listing(workspace).get('rev', '')


def acting(workspace):
    """`(token, '')` for a GitHub this workspace may read with, else `(None, why)`."""
    got = _row(workspace)
    if got is None:
        return None, NO_GITHUB
    found, _row_, state = got
    if state not in USABLE:
        return None, f'The workspace’s GitHub connection is {state}: {github_chat.RECONNECT}.'
    return found.value, ''


def call(token, tool, args) -> dict:
    """One read, as the route answers it: `{text, is_error}`, or `{down}` when GitHub refused
    the account itself. No database: safe off the request's thread."""
    from agentbuilder.integrations.github import GitHubClient

    reads = github_chat.GithubReads(GitHubClient(token, session=SESSION))
    try:
        text, is_error = reads.call(tool, args, github_chat.CALL_SECONDS)
    except SourceDown as exc:
        return {'down': f'GitHub {exc}'}
    finally:
        reads.close()
    return {'text': text, 'is_error': is_error}


# ── the desktop half ─────────────────────────────────────────────────────────

#: Seconds one call waits for the Varic server, at most: its own GitHub wait and a margin.
WAIT = github_chat.CALL_SECONDS + 10


def offered(project=None) -> dict:
    """The team's GitHub for work of `project` (or of the workspace viewed) on this computer:
    its listing plus `id` (what the picker ticks), `label`, `workspace` and the pass; {} off
    the desktop, signed out, offline, or when the team has none.

    The id is namespaced: a connection id of the Varic server and one of this computer's own
    database are different rows that can share a number."""
    from .credresolve.team import team_github

    got = team_github(project)
    if not got.get('connection_id') or not got.get('url'):
        return {}
    name = str(got.get('name') or 'GitHub')
    return {
        **got,
        'id': f'team-{got["connection_id"]}',
        'name': name,
        'label': f'{name} · {got["workspace"]}’s GitHub',
    }


class TeamReads:
    """The chat source's session on the desktop: each call is one POST to the Varic server,
    which runs the read with the team's token. Holds the pass, never a GitHub token."""

    instructions = github_chat.DESCRIPTION

    def __init__(self, url, token, workspace, session=None):
        self.url, self.token, self.workspace = url, token, workspace
        self.session = session or requests.Session()

    def call(self, tool, args, timeout):
        """`(text, is_error)`. Raises only `SourceDown`: the pass or the team's GitHub was
        refused, which drops the source with that reason."""
        server = f'{self.workspace}’s Varic server'
        try:
            resp = self.session.post(
                self.url,
                json={'tool': tool, 'args': args if isinstance(args, dict) else {}},
                headers={'Authorization': f'Bearer {self.token}'},
                timeout=min(timeout or WAIT, WAIT),
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            return (
                f'Could not reach {server} ({type(exc).__name__}): this computer may be '
                'offline. Try once more.'
            ), True
        said = _said(resp)
        status = resp.status_code
        if status == 200 and isinstance(said.get('text'), str):
            return said['text'], bool(said.get('is_error'))
        words = _words(said)
        if status == 401:
            raise SourceDown(
                f'{server} refused this computer’s team pass (401): '
                f'{words or "it is not valid any more"} Sign in to it again in the app.'
            )
        if status == 409:
            raise SourceDown(words or f'{server} has no GitHub to read with.')
        if status == 429:
            return f'{server} is rate-limiting GitHub reads for you. Ask again in a minute.', True
        if status == 400 and words:
            return words, True
        return f'{server} could not read GitHub (HTTP {status}). Try once more.', True

    def close(self):
        self.session.close()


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
