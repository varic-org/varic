"""What a Teams connection says about itself, for the pages that poll it: from the database alone.
It reads Waiting for Teams until a verified request from Teams has reached this server, then
Listening, or Not listening with the reason and its one fix."""

from __future__ import annotations

ENDPOINT = '/api/agents/teams/messages/'
WAITING = ('Waiting for Teams: add the Varic app to a team, or send it a message. Teams has not '
           'reached this server yet.')  # fmt: skip
BLOCKED = ('Your Teams admin blocks channel access for apps. Ask them to allow group-specific '
           'consent for Varic, then add it to the team again.')  # fmt: skip


def endpoint() -> str:
    """The messaging endpoint to paste into the Azure Bot."""
    from django.conf import settings

    return f'{(settings.PUBLIC_APP_URL or "").rstrip("/")}{ENDPOINT}'


def listening(conn) -> tuple[bool, str]:
    pub = conn.public_config or {}
    if conn.listen_error:
        return False, conn.listen_error
    if conn.listened_at is None:
        return False, WAITING
    if pub.get('rsc') is False:
        return False, BLOCKED
    return True, ''


def status(project=None, workspace=None) -> dict:
    from . import local_box, teams_setup
    from .connection_scope import workspace_of

    base = {'endpoint': endpoint(), 'available': not local_box.on_this_computer(),
            'unavailable_reason': teams_setup.PERSONAL if local_box.on_this_computer() else ''}  # fmt: skip
    ws = workspace_of(project, workspace)
    conn = ws and teams_setup.row(ws)
    if not conn:
        return {**base, 'connected': False, 'listening': False, 'waiting': False, 'reason': '',
                'app_id': '', 'tenant_id': '', 'bot_name': '', 'teams': [], 'heard_at': ''}  # fmt: skip
    pub = conn.public_config or {}
    hearing, reason = listening(conn)
    return {**base, 'connected': True, 'listening': hearing, 'reason': reason,
            'waiting': reason == WAITING, 'app_id': pub.get('app_id') or '',
            'tenant_id': pub.get('tenant_id') or '', 'bot_name': pub.get('bot_name') or 'Varic',
            'teams': pub.get('teams') or [],
            'heard_at': conn.listened_at.isoformat() if conn.listened_at else ''}  # fmt: skip
