from __future__ import annotations

import logging
import threading

from django.core.cache import cache

from core import background

from . import this_computer
from .models import Project

log = logging.getLogger('varic.devtools')
CLIENTS = {}
_lock = threading.Lock()
_stop = threading.Event()
_wake = threading.Event()
EVERY_S = 30
MANIFEST = {
    'display_information': {'name': 'varic', 'description': 'Your varic agents in Slack'},
    'features': {'bot_user': {'display_name': 'varic', 'always_online': True},
                 'app_home': {'messages_tab_enabled': True, 'messages_tab_read_only_enabled': False}},
    'oauth_config': {'scopes': {'bot': [
        'app_mentions:read', 'channels:history', 'groups:history', 'channels:read', 'groups:read',
        'chat:write', 'chat:write.customize', 'users:read', 'reactions:write', 'files:read',
        'im:history',
    ]}},
    'settings': {
        'event_subscriptions': {'bot_events': ['app_mention', 'message.channels', 'message.groups',
                                               'message.im']},
        'socket_mode_enabled': True, 'org_deploy_enabled': False, 'token_rotation_enabled': False,
    },
}  # fmt: skip


#: R617's words (`team_bound_elsewhere`): one Slack team, one Varic workspace -- on this
#: computer too, across the hosted workspaces it holds.
BOUND_ELSEWHERE = ('This Slack workspace is already connected to another Varic workspace. '
                   'Disconnect it there first, then try again.')  # fmt: skip


def _rows():
    """The Slack apps that listen here: every signed-in workspace's (`this_computer.runs_q`),
    not only the viewed one's -- each its own team."""
    from agentbuilder.models import Connection

    return Connection.objects.filter(this_computer.runs_q(), integration='slack', enabled=True)


def bound_elsewhere(team_id, workspace) -> bool:
    """Whether a live row of ANOTHER workspace -- another hosted workspace on this computer
    too -- holds Slack team `team_id`. An expired row binds nothing (`api_workflow_slack_oauth`
    asks the same)."""
    from django.db.models import Q

    from agentbuilder.models import Connection
    from credentials_core import row_state, usable

    from .connection_scope import mode_of

    rows = Connection.objects.filter(integration='slack', public_config__team_id=team_id)
    others = rows.exclude(Q(workspace=workspace) & this_computer.scope_q())
    return any(usable(row_state(c.public_config, 'slack', mode_of(None))) for c in others)


def save(project: Project | None, user, bot: str, app: str, workspace=None) -> dict:
    """Connect the workspace's Slack app (both tokens), or disconnect it (both blank). Opened from
    a project, it is that project's workspace's: integrations have no project rung. A workspace
    holds ONE Slack team (R617): a reconnect of it updates its row in place, keeping the channel
    allowlist and approvers; another team is refused. Tokens Slack refuses change nothing."""
    from agentbuilder import slack_team
    from agentbuilder.models import Connection

    from .credresolve.store import scope_q

    workspace = workspace if workspace is not None else project.workspace
    mine = scope_q(None, workspace)
    conn = Connection.objects.filter(mine, integration='slack').first()
    if not (bot or app):
        if conn is not None:
            conn.delete()
    else:
        if not (bot.startswith('xoxb-') and app.startswith('xapp-')):
            raise ValueError('Paste the bot token (xoxb-…) and the app-level token (xapp-…).')
        team = (conn.public_config or {}).get('team_id') if conn is not None else None
        stamp = slack_team.team_for(bot, workspace, team)
        if conn is None:
            conn = Connection(owner=user, workspace=workspace, integration='slack', name='Slack',
                              public_config={'channels': ['*']})  # fmt: skip
        conn.public_config = {**(conn.public_config or {}), **stamp}
        conn.secret_config = {**(conn.secret_config or {}), 'bot_token': bot, 'app_token': app}
        conn.save()
    ensure_all()
    from . import agents_slack

    return agents_slack.status(project, workspace)


def error(conn) -> str:
    return CLIENTS.get(conn.pk, {}).get('error', '')


def wake() -> None:
    """Check the rows now, not in up to EVERY_S: the signed-in hosted workspaces changed."""
    _wake.set()


def ensure_all() -> None:
    """Connect every listening Slack app (`_rows`) that has an app token; drop clients whose row
    is gone or whose workspace no longer runs here."""
    rows = {c.pk: c for c in _rows()}
    with _lock:
        for pk in [
            pk
            for pk, live in CLIENTS.items()
            if pk not in rows or live['tokens'] != _tokens(rows[pk])
        ]:
            client = CLIENTS.pop(pk)['client']
            if client:
                client.close()
        for pk, conn in rows.items():
            if pk not in CLIENTS and _tokens(conn)[1]:
                CLIENTS[pk] = _connect(conn)


def _tokens(conn):
    secret = conn.secret_config or {}
    return secret.get('bot_token', ''), secret.get('app_token', '')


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
        entry['error'] = str(exc)
    return entry


def _on_request(team, client, req) -> None:
    from slack_sdk.socket_mode.response import SocketModeResponse

    from .agents_slack_in import inbound
    from .tasks import agent_slack_mention, agent_slack_message

    if req.type != 'events_api':
        return
    client.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id))
    event = req.payload.get('event') or {}
    if not (got := inbound(event, team)):
        return
    kind, body = got
    edit = event.get('event_ts') if 'edited_from' in body else ''
    if not cache.add(f'slack:{team}:{kind}:{body["channel"]}:{body["ts"]}:{edit}', 1, 3600):
        return  # sent again after a reconnect
    background.submit(agent_slack_mention if kind == 'mention' else agent_slack_message, body)


def start() -> None:
    """The desktop profile's Slack loop: connect now, then check the rows every EVERY_S."""

    def loop():
        while not _stop.is_set():
            try:
                ensure_all()
            except Exception:
                log.exception('agent slack sockets')
            _wake.wait(EVERY_S)
            _wake.clear()

    threading.Thread(target=loop, name='varic-agent-slack', daemon=True).start()
