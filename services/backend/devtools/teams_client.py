"""Microsoft Teams over plain REST: the bot's token (client credentials, the workspace's own
single-tenant Entra app) and the Bot Connector calls Varic makes -- post into a conversation,
show typing, add or remove a reaction. No Microsoft SDK."""

from __future__ import annotations

import hashlib
import logging
import re
import time
from urllib.parse import quote, urlsplit

import requests
from urllib3.util import parse_url

log = logging.getLogger('varic.devtools')
LOGIN = 'https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token'
SCOPE = 'https://api.botframework.com/.default'
TIMEOUT = 15
#: Reactions are limited to two a second across every conversation the bot is in.
REACT_TRIES, REACT_WAIT_S = 2, 2.0
#: Where Bot Connector service URLs live; the bot's token is never sent anywhere else.
SERVICE_HOSTS = ('smba.trafficmanager.net',)
SERVICE_DOMAINS = ('.botframework.com', '.teams.microsoft.com', '.teams.microsoft.us')
SEND_TRIES = 2
#: Teams' answer about a person is kept a day per connection, its refusal five minutes.
MEMBER_TTL_S, REFUSED_TTL_S = 24 * 3600, 5 * 60
#: `public_config` key: when Teams last refused to name a conversation's members.
REFUSED_AT = 'member_lookup_refused_at'
EYES, DONE, FAILED = '1f440_eyes', '2705_whiteheavycheckmark', '274c_crossmark'


class TeamsError(Exception):
    """`code`: Entra's AADSTS number for a refused token, else the HTTP status."""

    def __init__(self, message: str, code: str = '', status: int = 0):
        super().__init__(message)
        self.code, self.status = code, status


def _cache_key(tenant, app_id, secret, scope) -> str:
    said = f'{tenant}:{app_id}:{secret}:{scope}'
    return 'teams-token:' + hashlib.sha256(said.encode()).hexdigest()[:24]


def token(tenant: str, app_id: str, secret: str, fresh: bool = False, scope: str = SCOPE) -> str:
    """The bot's token for `scope` (the Bot Connector's, or Graph's), kept until a minute before
    it expires. TeamsError when Entra refuses: its AADSTS code says which part is wrong."""
    from django.core.cache import cache

    key = _cache_key(tenant, app_id, secret, scope)
    if not fresh and (hit := cache.get(key)):
        return hit
    try:
        resp = requests.post(
            LOGIN.format(tenant=quote(tenant, safe='')),
            data={'grant_type': 'client_credentials', 'client_id': app_id,
                  'client_secret': secret, 'scope': scope},
            timeout=TIMEOUT,
        )  # fmt: skip
        body = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise TeamsError(f'Microsoft could not be reached: {exc}') from None
    if resp.status_code != 200 or not body.get('access_token'):
        said = body.get('error_description') or body.get('error') or f'HTTP {resp.status_code}'
        code = (re.search(r'AADSTS(\d+)', said) or [None, ''])[1]
        raise TeamsError(said.split('\r\n')[0], code=code, status=resp.status_code)
    cache.set(key, body['access_token'], max(60, int(body.get('expires_in') or 3600) - 60))
    return body['access_token']


#: A token Entra refuses for one of these needs a reconnect: kept on the row for its status.
BROKEN = {'7000222': 'Reconnect Teams: the client secret has expired.',
          '7000215': 'Reconnect Teams: Microsoft no longer accepts the client secret.',
          '700016': 'Reconnect Teams: Microsoft no longer knows this bot’s App ID.'}  # fmt: skip


def for_conn(conn, fresh: bool = False, scope: str = SCOPE) -> str:
    pub, secret = conn.public_config or {}, conn.secret_config or {}
    try:
        return token(pub.get('tenant_id', ''), pub.get('app_id', ''),
                     secret.get('client_secret', ''), fresh, scope)  # fmt: skip
    except TeamsError as exc:
        if why := BROKEN.get(exc.code):
            conn.listen_error = why
            conn.save(update_fields=['listen_error', 'updated_at'])
        raise


def call(conn, method: str, path: str, json: dict | None = None) -> requests.Response:
    """One Bot Connector call at the connection's service URL. A 401 gets one fresh token."""
    base = ((conn.public_config or {}).get('service_url') or '').rstrip('/')
    if not base:
        raise TeamsError('Teams has not reached Varic yet.')
    if not microsoft(base):
        raise TeamsError(f'{base} is not a Teams service address.')
    for fresh in (False, True):
        headers = {'Authorization': f'Bearer {for_conn(conn, fresh)}'}
        try:
            resp = requests.request(method, f'{base}{path}', json=json, headers=headers,
                                    timeout=TIMEOUT)  # fmt: skip
        except requests.RequestException as exc:
            raise TeamsError(f'Teams could not be reached: {exc}') from None
        if resp.status_code != 401:
            break
    return resp


def read(conn, path: str) -> dict:
    """A Bot Connector GET, as JSON."""
    resp = call(conn, 'GET', path)
    if resp.status_code >= 300:
        raise TeamsError(f'Teams refused: HTTP {resp.status_code}', status=resp.status_code)
    try:
        return resp.json()
    except ValueError:
        raise TeamsError('Teams answered with something that is not JSON.') from None


#: A backslash, whitespace or control character: parsers disagree on where such a host ends.
AMBIGUOUS = re.compile(r'[\\\s\x00-\x1f\x7f]')


def https_host(url) -> str:
    """The host `requests` really connects to for `url`, lowercased; '' unless it is plain https
    that every parser reads the same way (no credentials, backslash or control characters). Every
    Microsoft host check in the Teams code goes through this."""
    if not isinstance(url, str) or AMBIGUOUS.search(url) or '@' in urlsplit(url).netloc:
        return ''
    try:
        parts = parse_url(requests.Request('GET', url).prepare().url)
    except (requests.RequestException, ValueError):
        return ''
    host = (parts.host or '').lower()
    same = host == (urlsplit(url).hostname or '')
    return host if parts.scheme == 'https' and not parts.auth and same else ''


def microsoft(url: str) -> bool:
    """An https address on Microsoft's Bot Connector hosts."""
    host = https_host(url)
    return bool(host) and (host in SERVICE_HOSTS or host.endswith(SERVICE_DOMAINS))


def _conversation(conversation: str) -> str:
    return f'/v3/conversations/{quote(conversation, safe="")}'


def member(conn, conversation: str, user: str) -> dict:
    """Who Teams says a person in a conversation is: their `email` (never their sign-in name, which
    proves no mailbox) and home `tenant`; '' for what it does not say. An answer is kept a day and
    a refusal five minutes; a failure is not kept, so the next message asks again."""
    from django.core.cache import cache

    key = f'teams-member:{conn.pk}:{hashlib.sha256(user.encode()).hexdigest()[:24]}'
    if (hit := cache.get(key)) is not None:
        return hit
    nobody = {'email': '', 'tenant': ''}
    path = f'{_conversation(conversation.split(";", 1)[0])}/members/{quote(user, safe="")}'
    try:
        resp = call(conn, 'GET', path)
    except TeamsError as exc:
        log.warning('teams member lookup failed: %s', exc)
        return nobody
    if resp.status_code >= 300:
        log.warning('teams member lookup: HTTP %s', resp.status_code)
        if resp.status_code in (401, 403):
            _note_refused(conn, True)
            cache.set(key, nobody, REFUSED_TTL_S)
        return nobody
    try:
        body = resp.json()
    except ValueError:
        return nobody
    body = body if isinstance(body, dict) else {}
    found = {'email': str(body.get('email') or '')[:254], 'tenant': str(body.get('tenantId') or '')}
    _note_refused(conn, False)
    cache.set(key, found, MEMBER_TTL_S)
    return found


def _note_refused(conn, refused: bool) -> None:
    """Keep on the row when Teams last refused to name members, for every process to read; an
    answer clears it."""
    from django.db import transaction
    from django.utils import timezone

    if not refused and REFUSED_AT not in (conn.public_config or {}):
        return
    with transaction.atomic():
        row = type(conn).objects.select_for_update().get(pk=conn.pk)
        pub = dict(row.public_config or {})
        if refused:
            pub[REFUSED_AT] = timezone.now().isoformat()
        else:
            pub.pop(REFUSED_AT, None)
        row.public_config = pub
        row.save(update_fields=['public_config', 'updated_at'])
    conn.public_config = row.public_config


def refusing(conn) -> bool:
    """Teams refused to name a member in the last day, and has named no one since."""
    from datetime import datetime

    from django.utils import timezone

    at = (conn.public_config or {}).get(REFUSED_AT)
    return bool(at) and (timezone.now() - datetime.fromisoformat(at)).total_seconds() < MEMBER_TTL_S


def send(conn, conversation: str, activity: dict) -> None:
    """Post one activity into a conversation (a channel thread's id carries `;messageid=`)."""
    for left in range(SEND_TRIES - 1, -1, -1):
        resp = call(conn, 'POST', f'{_conversation(conversation)}/activities',
                    {'type': 'message', **activity})  # fmt: skip
        if resp.status_code != 429 or not left:
            break
        time.sleep(_wait(resp.headers.get('Retry-After')))
    if resp.status_code >= 300:
        raise TeamsError(f'Teams refused the message: HTTP {resp.status_code}',
                         status=resp.status_code)  # fmt: skip


def post_new(conn, channel: str, activity: dict) -> None:
    """A new post (its own thread) in a channel of a team the bot is in."""
    body = {'isGroup': True, 'channelData': {'channel': {'id': channel}},
            'activity': {'type': 'message', 'textFormat': 'markdown', **activity}}  # fmt: skip
    resp = call(conn, 'POST', '/v3/conversations', body)
    if resp.status_code >= 300:
        raise TeamsError(
            f'Teams refused the post: HTTP {resp.status_code}', status=resp.status_code
        )


def say(conn, conversation: str, text: str) -> None:
    """A line of Markdown into the conversation; a failure is logged, never raised."""
    try:
        send(conn, conversation, {'text': text, 'textFormat': 'markdown'})
    except TeamsError as exc:
        log.warning('teams post to %s failed: %s', conversation, exc)


def typing(conn, conversation: str) -> None:
    try:
        call(conn, 'POST', f'{_conversation(conversation)}/activities', {'type': 'typing'})
    except TeamsError as exc:
        log.warning('teams typing in %s failed: %s', conversation, exc)


def react(conn, conversation: str, activity_id: str, reaction: str, remove: bool = False):
    """Add (or remove) the bot's reaction on a message. Rate limited: a 429 waits its
    Retry-After once, then the reaction is dropped without a word."""
    path = f'{_conversation(conversation)}/activities/{quote(activity_id, safe="")}/reactions/{reaction}'  # fmt: skip
    for left in range(REACT_TRIES - 1, -1, -1):
        try:
            resp = call(conn, 'DELETE' if remove else 'PUT', path)
        except TeamsError as exc:
            log.warning('teams reaction %s failed: %s', reaction, exc)
            return
        if resp.status_code != 429:
            if resp.status_code >= 300:
                log.warning('teams reaction %s: HTTP %s', reaction, resp.status_code)
            return
        if left:
            time.sleep(_wait(resp.headers.get('Retry-After')))


def _wait(after) -> float:
    try:
        return min(max(float(after), 0.0), REACT_WAIT_S)
    except (TypeError, ValueError):
        return 1.0
