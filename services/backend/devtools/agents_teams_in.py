"""What a verified Teams activity means to Varic: a message goes to the inbox (`agents_inbox.post`,
deduped by its activity id); the bot added to or removed from a team, or a message from a team
it does not list, updates the connection's team list. Every verified activity is proof Teams
reaches this server (`listened_at`)."""

from __future__ import annotations

import html
import re
from datetime import timedelta
from urllib.parse import quote

from django.db import transaction
from django.utils import timezone

from . import agents_inbox as inbox
from . import agents_inbox_keys as keys
from . import agents_teams_files, teams_client, teams_graph
from .teams_client import TeamsError

AT = re.compile(r'<at[^>]*>(.*?)</at>', re.I | re.S)
TAG = re.compile(r'<[^>]+>')
BREAK = re.compile(r'<br\s*/?>|</p>|</div>', re.I)
HEARD = timedelta(minutes=1)  # how often an activity re-stamps `listened_at`
ADDED, REMOVED = ('add', 'add-upgrade'), ('remove', 'remove-upgrade')


def inbound(conn, activity: dict):
    """Handle one verified activity of `conn`'s bot. The inbox event, or None."""
    heard(conn, activity)
    kind = activity.get('type')
    if kind in ('conversationUpdate', 'installationUpdate'):
        installed(conn, activity)
        return None
    if kind != 'message' or (activity.get('from') or {}).get('id') == _bot(activity):
        return None
    learn(conn, activity)
    body = parse(activity)
    if not (body['text'] or body['tagged'] or body['files']):
        return None
    key = keys.teams(body['tenant'], body['conversation'], body['id'])
    return inbox.post(inbox.Source.TEAMS, key=key, payload=body)


def _locked(conn):
    """`conn` re-read under its row lock: two deliveries at once each keep the other's write."""
    return type(conn).objects.select_for_update().get(pk=conn.pk)


def heard(conn, activity: dict) -> None:
    """Teams reached us: stamp the time and keep the service URL replies go to."""
    url = (activity.get('serviceUrl') or '').rstrip('/')
    url = url if teams_client.microsoft(url) else ''
    last, now = conn.listened_at, timezone.now()
    if url in ('', (conn.public_config or {}).get('service_url')) and last and now - last < HEARD:
        return
    with transaction.atomic():
        row = _locked(conn)
        pub = dict(row.public_config or {})
        changed = bool(url) and pub.get('service_url') != url
        if changed:
            pub['service_url'] = url
        row.public_config, row.listened_at = pub, now
        row.save(update_fields=['listened_at', 'public_config', 'updated_at'])
    conn.public_config, conn.listened_at = row.public_config, row.listened_at


def installed(conn, activity: dict) -> None:
    """The bot was added to or removed from a team: the connection lists the teams it is in."""
    data = activity.get('channelData') or {}
    team = data.get('team') or {}
    bot = _bot(activity)
    action = activity.get('action') or ''
    if activity.get('type') == 'conversationUpdate':
        added = any(m.get('id') == bot for m in activity.get('membersAdded') or [])
        gone = any(m.get('id') == bot for m in activity.get('membersRemoved') or [])
        action = 'add' if added else 'remove' if gone else ''
    with transaction.atomic():
        row = _locked(conn)
        _install(row, team, action, activity)
    conn.public_config = row.public_config
    if team.get('id') and action in ADDED:
        if team.get('aadGroupId'):
            teams_graph.remember_group(conn, team['id'], team['aadGroupId'])
        teams_graph.probe(conn, team['id'])


def learn(conn, activity: dict) -> None:
    """A message from a team the connection does not list (its install notice never reached
    Varic): the team is added as an install would have added it."""
    team = (activity.get('channelData') or {}).get('team') or {}
    tid = team.get('id') or ''
    if not tid or any(t.get('id') == tid for t in (conn.public_config or {}).get('teams') or []):
        return
    try:
        found = teams_client.read(conn, f'/v3/teams/{quote(tid, safe="")}')
    except TeamsError:
        found = {}
    named = {'id': tid, 'name': found.get('name') or team.get('name') or tid}
    with transaction.atomic():
        row = _locked(conn)
        _install(row, named, 'add', {})
    conn.public_config = row.public_config
    if group := found.get('aadGroupId') or team.get('aadGroupId'):
        teams_graph.remember_group(conn, tid, group)
    teams_graph.probe(conn, tid)


def _install(row, team, action, activity) -> None:
    pub = dict(row.public_config or {})
    teams = [t for t in pub.get('teams') or [] if t.get('id') != team.get('id')]
    if team.get('id') and action in ADDED:
        teams.append({'id': team['id'], 'name': team.get('name') or team['id']})
        if who := (activity.get('from') or {}).get('name'):
            pub['installed_by'] = who
    elif not (team.get('id') and action in REMOVED):
        if team.get('id') and team.get('name'):  # a rename, or a channel added
            teams.append({'id': team['id'], 'name': team['name']})
        else:
            return
    pub['teams'] = teams
    row.public_config = pub
    row.save(update_fields=['public_config', 'updated_at'])


def parse(activity: dict) -> dict:
    """The inbox payload of a message: whose, where, its thread, its text with the bot's own
    mention taken out and other people's as @Name, and its files."""
    conv = activity.get('conversation') or {}
    data = activity.get('channelData') or {}
    kind = conv.get('conversationType') or ('channel' if data.get('channel') else 'personal')
    cid, aid = conv.get('id') or '', activity.get('id') or ''
    root = cid.split(';messageid=', 1)[1] if ';messageid=' in cid else ''
    top = kind == 'channel' and root in ('', aid)  # a new post may carry its own id as root
    if top and not root:
        cid = f'{cid};messageid={aid}'  # a new post starts its own thread
    bot = _bot(activity)
    tagged_by = [m for m in activity.get('entities') or [] if m.get('type') == 'mention']
    mine = [m for m in tagged_by if (m.get('mentioned') or {}).get('id') == bot]
    others = [m for m in tagged_by if m not in mine]
    sender = activity.get('from') or {}
    return {
        'tenant': (data.get('tenant') or {}).get('id') or conv.get('tenantId') or '',
        'conversation': cid, 'id': aid, 'kind': kind, 'top': top,
        'channel': (data.get('channel') or {}).get('id') or cid.split(';', 1)[0],
        'team': (data.get('team') or {}).get('id') or '',
        'user': sender.get('aadObjectId') or sender.get('id') or '',
        'name': sender.get('name') or '',
        'text': plain(activity.get('text') or '', [m.get('text') or '' for m in mine]),
        'dm': kind == 'personal', 'tagged': bool(mine) or kind == 'personal',
        'others': [(m.get('mentioned') or {}).get('name') or '' for m in others],
        'files': agents_teams_files.attachments(activity),
    }  # fmt: skip


def plain(text: str, drop=()) -> str:
    """Teams' message HTML as typed: the bot's own <at> mention dropped, others as @Name."""
    for at in drop:
        text = text.replace(at, ' ')
    text = AT.sub(lambda m: f'@{m[1]}', BREAK.sub('\n', text))
    text = html.unescape(TAG.sub('', text))
    return re.sub(r'[ \t\u00a0]+', ' ', text).strip()


def _bot(activity: dict) -> str:
    return (activity.get('recipient') or {}).get('id') or ''
