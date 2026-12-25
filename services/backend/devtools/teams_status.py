"""What a Teams connection says about itself, for the pages that poll it: from the database, and Teams only for the channel lists the picker asks for.
It reads Waiting for Teams until a verified request from Teams has reached this server, then
Listening, or Not listening with the reason and its one fix."""

from __future__ import annotations

ENDPOINT = '/api/agents/teams/messages/'
WAITING = ('Waiting for Teams: add the Varic app to a team, or send it a message. Teams has not '
           'reached this server yet.')  # fmt: skip
BLOCKED = 'Your Teams admin blocks channel access for apps'


def endpoint() -> str:
    """The messaging endpoint to paste into the Azure Bot."""
    from django.conf import settings

    return f'{(settings.PUBLIC_APP_URL or "").rstrip("/")}{ENDPOINT}'


#: A reason's stable name, for the pages that act on it ("Copy admin note").
CODES = {WAITING: 'waiting', BLOCKED: 'channel_access_blocked'}


def listening(conn) -> tuple[bool, str]:
    pub = conn.public_config or {}
    if conn.listen_error:
        return False, conn.listen_error
    if conn.listened_at is None:
        return False, WAITING
    if pub.get('rsc') is False:
        return False, BLOCKED
    return True, ''


def _with_channels(conn, teams: list) -> list:
    """Each team with its channels [{id, name}]; a team Teams won't list keeps its General."""
    from . import teams_graph
    from .teams_client import TeamsError

    out = []
    for t in teams:
        try:
            found = teams_graph.channels(conn, t['id'])
        except TeamsError:
            found = [{'id': t['id'], 'name': teams_graph.GENERAL}]
        out.append({**t, 'channels': found})
    return out


def status(project=None, workspace=None, channels: bool = False) -> dict:
    from . import local_box, teams_setup
    from .connection_scope import workspace_of

    base = {'endpoint': endpoint(), 'available': not local_box.on_this_computer(),
            'unavailable_reason': teams_setup.PERSONAL if local_box.on_this_computer() else ''}  # fmt: skip
    ws = workspace_of(project, workspace)
    conn = ws and teams_setup.row(ws)
    if not conn:
        return {**base, 'connected': False, 'listening': False, 'waiting': False, 'reason': '',
                'code': '',
                'app_id': '', 'tenant_id': '', 'bot_name': '', 'teams': [], 'heard_at': ''}  # fmt: skip
    pub = conn.public_config or {}
    hearing, reason = listening(conn)
    teams = pub.get('teams') or []
    return {**base, 'connected': True, 'listening': hearing, 'reason': reason,
            'code': CODES.get(reason, 'reconnect' if reason else ''),
            'waiting': reason == WAITING, 'app_id': pub.get('app_id') or '',
            'tenant_id': pub.get('tenant_id') or '', 'bot_name': pub.get('bot_name') or 'Varic',
            'teams': _with_channels(conn, teams) if channels and hearing else teams,
            'heard_at': conn.listened_at.isoformat() if conn.listened_at else ''}  # fmt: skip
