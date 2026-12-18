"""The Slack listener: one Socket Mode connection per workspace's own Slack app.

It runs in ONE process per backend and never in a web worker. The desktop app's backend
starts it on a thread (`start`, This computer's connection); a server runs it as its own
service (`manage.py slack_socket` -> `listen`, the Cloud connection). A save only wakes it,
so on a server the web process opens no socket: the service picks the row up within EVERY_S.

What it hears goes where the webhook's does (`agentbuilder.slack_ingest`). On a server an
@mention no agent takes goes on to the Slack workflow, as the webhook's does; this computer
has no such lane. Whether it is really listening is written on the row (`beat`) for every
reader in any process (`slack_own_app.listening`).
"""

from __future__ import annotations

import logging
import os
import threading
import time

from agentbuilder.slack_team import BOUND_ELSEWHERE, bound_elsewhere  # noqa: F401 -- their owner

from . import slack_own_app, this_computer
from .models import Project

log = logging.getLogger('varic.devtools')
CLIENTS = {}
_lock = threading.Lock()
_stop = threading.Event()
_wake = threading.Event()
EVERY_S = 30
#: Passes a client that once connected may stay down before it is replaced: the SDK's own
#: reconnect gets a pass, then a fresh client (its reconnect can give up for good).
DOWN_PASSES = 2
#: The server's process beat (`listen`): touched every pass, rows or none; the compose
#: healthcheck reads its age (`healthy`).
BEAT_FILE = '/tmp/varic-slack-socket.beat'
#: An @mention no agent takes goes on to the workflow: a server's listener (`listen`).
WORKFLOW = False


def _rows():
    """The Slack apps that listen here: every signed-in workspace's (`this_computer.runs_q`),
    not only the viewed one's -- each its own team."""
    from agentbuilder.models import Connection

    return Connection.objects.filter(this_computer.runs_q(), integration='slack', enabled=True)


def _row(workspace):
    from agentbuilder.models import Connection

    from .credresolve.store import scope_q

    return Connection.objects.filter(scope_q(None, workspace), integration='slack').first()


def save(project: Project | None, user, bot: str, app: str, workspace=None,
         approvers=None, cloud_app_id: str = '') -> dict:  # fmt: skip
    """Connect the workspace's own Slack app (both tokens), or disconnect its Slack (both
    blank). Opened from a project, it is that project's workspace's: integrations have no
    project rung. A workspace holds ONE Slack team (R617): a reconnect of it updates its row in
    place, keeping its approvers; another team is refused. Tokens Slack refuses, an app token
    that cannot open a socket, a bot missing the manifest's scopes, or a Slack app another
    listener holds (`cloud_app_id`: the cloud connection's, as this computer's page read it)
    change nothing (`slack_own_app.Refused`). A turned-off row is turned back on."""
    from agentbuilder import slack_team
    from agentbuilder.models import Connection

    workspace = workspace if workspace is not None else project.workspace
    conn = _row(workspace)
    if not (bot or app):
        if conn is not None:
            conn.delete()
    else:
        slack_own_app.check_shapes(bot, app)
        team = (conn.public_config or {}).get('team_id') if conn is not None else None
        stamp = slack_team.team_for(bot, workspace, team)
        slack_own_app.check_app_token(app)
        granted = stamp.pop('scopes', None)
        slack_own_app.check_scopes(granted)
        stamp['slack_scopes'] = granted
        stamp['app_id'] = slack_own_app.app_id_of(bot, stamp.pop('bot_id', ''))
        slack_own_app.check_app_unique(stamp['app_id'], conn, cloud_app_id)
        if conn is None:
            conn = Connection(owner=user, workspace=workspace, integration='slack', name='Slack')
        conn.public_config = {**(conn.public_config or {}), **stamp}
        if approvers is not None:
            conn.public_config['approvers'] = slack_own_app.approvers(approvers)
        secret = dict(conn.secret_config or {})
        secret.pop('user_token', None)
        secret.pop('user_scopes', None)
        conn.secret_config = {**secret, 'bot_token': bot, 'app_token': app}
        conn.listened_at, conn.listen_error, conn.enabled = None, '', True
        conn.save()
    wake()
    from . import slack_status

    return slack_status.status(project, workspace)


def set_approvers(project: Project | None, workspace, text) -> dict:
    """Who may approve a paid run from Slack, on the workspace's Slack row of either kind."""
    workspace = workspace if workspace is not None else project.workspace
    conn = _row(workspace)
    if conn is None:
        raise LookupError('Connect Slack first.')
    conn.public_config = {**(conn.public_config or {}),
                          'approvers': slack_own_app.approvers(text)}  # fmt: skip
    conn.save(update_fields=['public_config', 'updated_at'])
    from . import slack_status

    return slack_status.status(project, workspace)


def wake() -> None:
    """Check the rows now, not in up to EVERY_S (the listener in THIS process only)."""
    _wake.set()


def ensure_all() -> None:
    """Connect every listening Slack app (`_rows`) that has an app token; drop clients whose
    row is gone, whose tokens changed, that never connected or that lost Slack for
    DOWN_PASSES passes (they are tried again)."""
    rows = {c.pk: c for c in _rows()}
    with _lock:
        for pk in [pk for pk, live in CLIENTS.items() if pk not in rows]:
            client = CLIENTS.pop(pk)['client']
            if client:
                client.close()
        for pk in [pk for pk, live in CLIENTS.items() if _dead(live, _tokens(rows[pk]))]:
            client = CLIENTS.pop(pk)['client']
            if client:
                # Its own reconnect may be mid-call: closing waits on it, the loop must not.
                threading.Thread(target=client.close, name='varic-slack-close', daemon=True).start()
        for pk, conn in rows.items():
            if pk not in CLIENTS and _tokens(conn)[1]:
                CLIENTS[pk] = _connect(conn)


def _dead(live, tokens) -> bool:
    """Replace this client: its tokens changed, it never connected, or it has been down for
    DOWN_PASSES passes in a row."""
    if live['tokens'] != tokens or not live['client']:
        return True
    live['down'] = 0 if live['client'].is_connected() else live.get('down', 0) + 1
    return live['down'] >= DOWN_PASSES


def beat() -> None:
    """Write each client's state on its row: now, when it is connected; else why not. Two
    UPDATEs a pass, however many rows."""
    from django.utils import timezone

    from agentbuilder.models import Connection

    with _lock:
        live = {pk: (e['client'], e['error']) for pk, e in CLIENTS.items()}
    up = [pk for pk, (client, _) in live.items() if client is not None and client.is_connected()]
    Connection.objects.filter(pk__in=up).update(listened_at=timezone.now(), listen_error='')
    down = {pk: error for pk, (_, error) in live.items() if pk not in up}
    for error in set(down.values()):
        Connection.objects.filter(pk__in=[pk for pk, e in down.items() if e == error]).update(
            listen_error=(error or 'Lost the connection to Slack — retrying.')[:300]
        )


def healthy(path: str = BEAT_FILE, now: float | None = None) -> bool:
    """The server process is alive: its last pass is younger than three of them."""
    try:
        return (now or time.time()) - os.path.getmtime(path) < 3 * EVERY_S + 30
    except OSError:
        return False


def _tokens(conn):
    secret = conn.secret_config or {}
    return secret.get('bot_token', ''), secret.get('app_token', '')


def _why(exc) -> str:
    said = str(exc)
    if any(w in said for w in ('invalid_auth', 'token_revoked', 'not_allowed_token_type',
                               'not_authed', 'account_inactive')):  # fmt: skip
        return 'Slack didn’t accept the app-level token.'
    return f'Could not reach Slack: {said}'[:300]


def _connect(conn) -> dict:
    from slack_sdk import WebClient
    from slack_sdk.socket_mode.builtin import SocketModeClient

    bot, app = _tokens(conn)
    entry = {'tokens': (bot, app), 'client': None, 'error': ''}
    team = (conn.public_config or {}).get('team_id')
    try:
        client = SocketModeClient(app_token=app, web_client=WebClient(token=bot))
        client.socket_mode_request_listeners.append(lambda c, req: _on_request(team, c, req))
        client.connect()
        entry['client'] = client
    except Exception as exc:
        entry['error'] = _why(exc)
    return entry


def _on_request(team, client, req, workflow=None) -> None:
    """One envelope from the Slack app of team `team`. Acked whatever it is; dropped when it
    names another team, or is a resent click (a click settles a run: the webhook drops
    Slack's retries too). Buttons are the workflow's (an approval, Show technical details):
    this computer, which has no workflow lane, ignores them."""
    from slack_sdk.socket_mode.response import SocketModeResponse

    from agentbuilder.slack_ingest import ingest_event, ingest_interaction

    _fresh_db()
    workflow = WORKFLOW if workflow is None else workflow
    payload = req.payload or {}
    said = (
        payload.get('team_id')
        if req.type == 'events_api'
        else (payload.get('team') or {}).get('id')
    )
    if team and said and said != team:
        log.warning('slack socket: envelope for team %s on team %s’s app dropped', said, team)
    elif req.type == 'events_api':
        ingest_event({**payload, 'team_id': team or said}, workflow=workflow, socket=True)
    elif req.type == 'interactive' and workflow and not getattr(req, 'retry_attempt', None):
        ingest_interaction(payload)
    client.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id))


def _fresh_db() -> None:
    """Drop a dead or aged database connection before using one: the listener outlives
    the database's restarts (as boxlink does). Never inside a transaction -- a test's."""
    from django.db import close_old_connections, connection

    if not connection.in_atomic_block:
        close_old_connections()


def _loop(beat_file: str | None = None) -> None:
    while not _stop.is_set():
        try:
            _fresh_db()
            ensure_all()
            beat()
            if beat_file:
                with open(beat_file, 'a'):
                    os.utime(beat_file)
        except Exception:
            log.exception('agent slack sockets')
        _wake.wait(EVERY_S)
        _wake.clear()


def start() -> None:
    """The desktop profile's Slack loop: connect now, then check the rows every EVERY_S."""
    threading.Thread(target=_loop, name='varic-agent-slack', daemon=True).start()


def listen() -> None:
    """A server's Slack loop, in the foreground of its own process (`manage.py slack_socket`):
    an @mention no agent takes goes on to the workflow, as the webhook's does."""
    global WORKFLOW
    WORKFLOW = True
    _loop(BEAT_FILE)
