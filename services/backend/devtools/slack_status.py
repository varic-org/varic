"""What a Slack connection says about itself, for the pages that poll it: connected, really
listening and why not -- from the database alone. The channels its bot is in come from Slack
only when asked (the trigger form's picker), and are kept JOINED_S.
"""

from __future__ import annotations

from . import this_computer
from .agents_slack import ANY, _client, _rows, problems_key
from .models import AgentTrigger


def status(project=None, workspace=None, channels: bool = False, fresh: bool = False) -> dict:
    """The Slack connection of a project (its workspace's) or a workspace, of this backend's
    kind (`slack_own_app.kind`): whether it is connected, really listening and why not. From
    the database alone -- it is polled. `channels`: also the channels its bot is in, for the
    trigger form's picker, asked of Slack at most every JOINED_S (`fresh`: now)."""
    from django.core.cache import cache

    from agentbuilder.slack import oauth_configured

    from . import slack_own_app as own
    from .connection_scope import workspace_of
    from .credresolve.store import scope_q

    k = own.kind()
    base = {'kind': k, 'oauth_available': k == own.CLOUD and oauth_configured(),
            'manifest_handle': own.HANDLE[k]}  # fmt: skip
    ws = workspace_of(project, workspace)
    conn = ws and _rows().filter(scope_q(None, ws)).first()
    if not conn:
        return {**base, 'connected': False, 'listening': False, 'reason': '', 'team': '',
                'bot_user': '', 'via': '', 'approvers': [], 'shared_from': '', 'channels': [],
                'app_id': '', 'heard_at': '', 'connecting': False}  # fmt: skip
    pub = conn.public_config or {}
    hearing, reason = own.listening(conn)
    granted = pub.get('slack_scopes')
    seen = cache.get(problems_key(conn)) or {'scopes': [], 'errors': []}
    missing = set(seen['scopes'])
    if isinstance(granted, str):
        missing.update(set(own.READ_SCOPES) - set(granted.split(',')))
    named = {}
    mine = {'agent__project': project} if project else {'agent__workspace': workspace}
    kinds = ['mention', 'match', 'router', 'watch']
    for t in AgentTrigger.objects.filter(this_computer.scope_q('agent__'), **mine, kind__in=kinds):
        if t.config.get('channel_id') and t.config['channel_id'] != ANY:
            named[t.config['channel_id']] = t.config.get('channel_name') or t.config['channel_id']
    joined = _joined(conn, fresh) if channels else {}
    shared = 'the workspace' if project and conn.project_id != project.pk else ''
    return {**base, 'connected': True, 'listening': hearing, 'reason': reason,
            'connecting': reason == own.NOT_YET, 'missing_read_scopes': sorted(missing),
            'read_errors': seen['errors'],
            'team': pub.get('team_name') or '', 'via': own.via(conn), 'app_id': pub.get('app_id') or '',
            'heard_at': conn.listened_at.isoformat() if conn.listened_at else '',
            'bot_user': pub.get('bot_name') or (own.HANDLE[k] if own.own_app(conn) else 'varic'),
            'approvers': own.approvers(pub.get('approvers')), 'shared_from': shared,
            'channels': [{'id': i, 'name': n} for i, n in {**named, **joined}.items()],
            'missing_channels': [{'id': i, 'name': n} for i, n in named.items()
                                 if joined and i not in joined]}  # fmt: skip


#: How long the bot's channel list is kept: the picker opens often, invites are rare.
JOINED_S = 300


def _joined(conn, fresh=False) -> dict:
    """{channel id: name} the bot is in (`users.conversations`), cached per row and token."""
    import hashlib

    import requests
    from django.core.cache import cache

    token = _client(conn).token
    key = f'slack-joined:{conn.pk}:{hashlib.sha256(token.encode()).hexdigest()[:12]}'
    if not fresh and (hit := cache.get(key)) is not None:
        return hit
    try:  # names, when the install has channels:read; ids otherwise
        resp = requests.get('https://slack.com/api/users.conversations', timeout=10,
                            headers={'Authorization': f'Bearer {token}'},
                            params={'types': 'public_channel,private_channel', 'limit': 200}).json()  # fmt: skip
    except Exception:
        return {}
    joined = {c['id']: c['name'] for c in resp.get('channels') or []}
    cache.set(key, joined, JOINED_S)
    return joined
