"""What the Teams bot reads, with the access adding it to a team grants (resource-specific consent,
RSC): a team's channels and people over the Bot Connector, and channel and group-chat messages
over Microsoft Graph with the bot's app-only token. Only Microsoft's hosts ever get a token.

A 403 reading a team's General channel means the tenant blocks that consent: the connection
records `rsc` False and its status says so; a channel read that works records True. Other 403s
(a private channel, a group chat) say nothing about the tenant, so they change nothing."""

from __future__ import annotations

import logging
from urllib.parse import quote, urlparse

import requests
from django.db import transaction

from . import teams_client
from .teams_client import TIMEOUT, TeamsError

log = logging.getLogger('varic.devtools')
GRAPH = 'https://graph.microsoft.com/v1.0'
GRAPH_HOST = 'graph.microsoft.com'
SCOPE = 'https://graph.microsoft.com/.default'
LIST_TTL = 300  # a team's channels and people, for five minutes
MAX_PAGES = 5
GENERAL = 'General'  # Teams sends the General channel with no name


class Blocked(TeamsError):
    """The tenant does not let the bot read where it was added."""


def _q(part: str) -> str:
    return quote(part, safe='')


def graph(conn, path: str, params: dict | None = None) -> dict:
    """One Graph GET (a path under v1.0, or a nextLink Graph gave). A 401 gets one fresh token."""
    url = path if '://' in path else f'{GRAPH}{path}'
    parts = urlparse(url)
    if parts.scheme != 'https' or (parts.hostname or '').lower() != GRAPH_HOST:
        raise TeamsError(f'{url} is not a Microsoft Graph address.')
    for fresh in (False, True):
        headers = {'Authorization': f'Bearer {teams_client.for_conn(conn, fresh, SCOPE)}'}
        try:
            resp = requests.request('GET', url, params=params, headers=headers, timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise TeamsError(f'Microsoft Graph could not be reached: {exc}') from None
        if resp.status_code != 401:
            break
    if resp.status_code == 403:
        raise Blocked('Your Teams admin blocks channel access for apps', status=403)
    if resp.status_code >= 300:
        raise TeamsError(f'Microsoft Graph refused: HTTP {resp.status_code}',
                         status=resp.status_code)  # fmt: skip
    try:
        return resp.json()
    except ValueError:
        raise TeamsError('Microsoft Graph answered with something that is not JSON.') from None


def _messages(conn, path: str, top: int) -> list[dict]:
    """Messages at `path` in Graph's order, at most `top`."""
    page = graph(conn, path, {'$top': min(max(top, 1), 50)})
    found = list(page.get('value') or [])
    for _ in range(MAX_PAGES - 1):
        nxt = page.get('@odata.nextLink')
        if not nxt or len(found) >= top:
            break
        page = graph(conn, nxt)
        found += page.get('value') or []
    return [m for m in found if not m.get('deletedDateTime')][:top]


def _in_channel(conn, team: str, channel: str, read):
    """`read()` in a team's channel, recording whether the tenant lets the bot read channels."""
    try:
        found = read()
    except Blocked:
        if channel == team:  # General: never private or shared, so only consent blocks it
            mark(conn, False)
        raise
    mark(conn, True)
    return found


def mark(conn, allowed: bool) -> None:
    """Keep whether the tenant lets the bot read channels (`rsc`), once it changes."""
    if (conn.public_config or {}).get('rsc') is allowed:
        return
    with transaction.atomic():
        row = type(conn).objects.select_for_update().get(pk=conn.pk)
        row.public_config = {**(row.public_config or {}), 'rsc': allowed}
        row.save(update_fields=['public_config', 'updated_at'])
    conn.public_config = row.public_config


def group(conn, team: str) -> str:
    """The Microsoft 365 group id Graph names a team by (Teams names it by its thread id)."""
    pub = conn.public_config or {}
    if found := (pub.get('groups') or {}).get(team):
        return found
    found = str(teams_client.read(conn, f'/v3/teams/{_q(team)}').get('aadGroupId') or '')
    if not found:
        raise TeamsError('Teams did not say which Microsoft 365 group this team is.')
    remember_group(conn, team, found)
    return found


def remember_group(conn, team: str, group_id: str) -> None:
    with transaction.atomic():
        row = type(conn).objects.select_for_update().get(pk=conn.pk)
        pub = dict(row.public_config or {})
        pub['groups'] = {**(pub.get('groups') or {}), team: group_id}
        row.public_config = pub
        row.save(update_fields=['public_config', 'updated_at'])
    conn.public_config = row.public_config


def thread(conn, team: str, channel: str, root: str, top: int = 30) -> list[dict]:
    """A channel thread, oldest first: its first post, then its newest `top` replies. Graph does
    not promise an order for replies, so up to MAX_PAGES pages are read and sorted here."""
    base = f'/teams/{_q(group(conn, team))}/channels/{_q(channel)}/messages/{_q(root)}'

    def read():
        replies = _messages(conn, f'{base}/replies', MAX_PAGES * 50)
        return graph(conn, base), sorted(replies, key=lambda m: m.get('createdDateTime') or '')

    first, replies = _in_channel(conn, team, channel, read)
    return [m for m in [first, *replies[-top:]] if m.get('id')]


def channel_messages(conn, team: str, channel: str, top: int = 20) -> list[dict]:
    """A channel's newest posts, newest first."""
    path = f'/teams/{_q(group(conn, team))}/channels/{_q(channel)}/messages'
    return _in_channel(conn, team, channel, lambda: _messages(conn, path, top))


def chat_messages(conn, chat: str, top: int = 20) -> list[dict]:
    """A group chat's newest messages, newest first."""
    return _messages(conn, f'/chats/{_q(chat)}/messages', top)


def _cached(key: str, fetch):
    from django.core.cache import cache

    if (kept := cache.get(key)) is not None:
        return kept
    found = fetch()
    cache.set(key, found, LIST_TTL)
    return found


def channels(conn, team: str, fresh: bool = False) -> list[dict]:
    """[{id, name}] of a team's channels the bot can post in (the team's id is its General's)."""
    from django.core.cache import cache

    key = f'teams-channels:{conn.pk}:{team}'
    if fresh:
        cache.delete(key)

    def fetch():
        rows = teams_client.read(conn, f'/v3/teams/{_q(team)}/conversations').get('conversations')
        return [
            {'id': c['id'], 'name': c.get('name') or GENERAL} for c in rows or [] if c.get('id')
        ]

    return _cached(key, fetch)


def members(conn, conversation: str) -> list[dict]:
    """[{id, name, email}] of the people in a team or chat (`id`: their Entra object id)."""

    def fetch():
        found, token = [], ''
        for _ in range(MAX_PAGES):
            path = f'/v3/conversations/{_q(conversation)}/pagedmembers?pageSize=200'
            page = teams_client.read(
                conn, f'{path}&continuationToken={_q(token)}' if token else path
            )
            found += [{'id': m.get('aadObjectId') or m.get('id') or '', 'name': m.get('name') or '',
                       'email': m.get('email') or m.get('userPrincipalName') or ''}
                      for m in page.get('members') or []]  # fmt: skip
            if not (token := page.get('continuationToken') or ''):
                break
        return found

    return _cached(f'teams-members:{conn.pk}:{conversation}', fetch)


def probe(conn, team: str) -> None:
    """Whether the bot may read the team it was just added to: one read of its General channel."""
    try:
        channel_messages(conn, team, team, top=1)
    except Blocked:
        log.warning('teams: channel read blocked in team %s', team)
    except TeamsError as exc:
        log.warning('teams: channel read check in team %s failed: %s', team, exc)


def team_of(conn, channel: str) -> str:
    """The team a channel is in, among the teams the bot was added to; '' when none lists it."""
    for t in (conn.public_config or {}).get('teams') or []:
        if t.get('id') == channel:
            return channel
        try:
            if any(c['id'] == channel for c in channels(conn, t['id'])):
                return t['id']
        except TeamsError as exc:
            log.warning('teams: channels of %s unavailable: %s', t.get('id'), exc)
    return ''
