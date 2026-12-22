"""Slack adapter primitives: inbound request-signature verification, thread fetch,
and outbound posting.

Thin wrapper over the Slack Web API (`chat.postMessage`, `conversations.replies`)
plus the v0 request-signing check. The bot token lives on a project-scoped
Connection (integration='slack', secret_config['bot_token']); the signing secret is
env (VARIC_SLACK_SIGNING_SECRET) for Phase 0. Cloud-only — the desktop orchestrator
has no public URL to receive events, so there is no orchestrator twin of this file.

Design notes for the reviewer:
- `verify_signature` fails CLOSED: no secret, missing header, stale timestamp
  (>5-min replay window), or mismatch → False. The webhook REQUIRES the secret
  (unlike the GitHub hook's dev fallback) precisely because an inbound Slack mention
  can spend money.
- `sanitize_outbound` neutralizes broadcast tokens (<!channel>/<!here>/<!everyone>)
  and escapes Slack's control chars so an LLM answer that happens to echo "@channel"
  can't make the bot ping a whole channel.
"""

import hashlib
import hmac
import re
import time

import requests

_API = 'https://slack.com/api'
_TIMEOUT = 15


class SlackError(Exception):
    """A Slack Web API call returned ok:false."""


def verify_signature(
    body: bytes, timestamp: str, signature: str, secret: str, max_skew: int = 60 * 5
) -> bool:
    """Validate Slack's `v0=` request signature. Fails CLOSED on anything
    suspicious: missing secret/header, a timestamp outside the replay window, or an
    HMAC mismatch."""
    if not (secret and timestamp and signature):
        return False
    try:
        if abs(time.time() - int(timestamp)) > max_skew:
            return False
    except (TypeError, ValueError):
        return False
    base = b'v0:' + timestamp.encode() + b':' + body
    mac = hmac.new(secret.encode(), base, hashlib.sha256)
    return hmac.compare_digest('v0=' + mac.hexdigest(), signature)


def sanitize_outbound(text: str) -> str:
    """Escape Slack control chars and defuse broadcast mentions so posted text can
    never ping a whole channel or inject markup. Slack requires only &, <, > to be
    escaped in message text; doing so also renders any <!channel> inert."""
    s = str(text or '')
    s = s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    return s


_CODE = re.compile(r'```[^\n`]*\n?(.*?)```|`([^`\n]+)`', re.S)
_MENTION = re.compile(
    r'<(@[A-Z0-9]+|#[A-Z0-9]+|!subteam\^[A-Z0-9]+|(?:https?://|mailto:)[^\s<>|]+)(\|[^<>|]*)?>'
)
_BROADCAST = re.compile(r'(?<![\w.])@(channel|here|everyone)\b')
# A Markdown bullet (`-`, `*`, `+`); an indented one is a nested item. Slack draws neither.
_BULLET = re.compile(r'^([ \t]*)[-*+][ \t]+(?=\S)', re.M)
_ITALIC = re.compile(r'(?<![*\w])\*(?![\s*])([^*\n]+?)(?<![\s*])\*(?![*\w])')


def to_mrkdwn(text: str, mentions: bool = False) -> str:
    """Convert an LLM's Markdown answer into Slack `mrkdwn`, escape-safe.

    LLMs emit CommonMark (`**bold**`, `# headers`, `[t](url)`); Slack's text field
    wants `*bold*`, has no headers, and links as `<url|text>`. We also escape the raw
    content's control chars first (neutralizing `<!channel>` broadcasts), protecting
    real Markdown links from the escape so they can become Slack links. Slack draws no
    tables, so a Markdown table becomes an aligned code block (`slack_tables`), and no
    list markers, so `- item` becomes `• item`; `*x*` (Markdown italic) becomes `_x_`.
    """
    from .slack_tables import render

    s = render(str(text or ''))
    esc = lambda x: x.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')  # noqa: E731
    stash = []

    def _keep(piece):
        stash.append(piece)
        return f'\x00K{len(stash) - 1}\x00'

    s = _CODE.sub(
        lambda m: _keep(f'```\n{esc(m[1])}```' if m[1] is not None else f'`{esc(m[2])}`'), s
    )
    # 1) protect Markdown links [text](url) before escaping mangles the ( ) [ ]
    links = []

    def _stash(m):
        links.append((m.group(1), m.group(2)))
        return f'\x00L{len(links) - 1}\x00'

    s = re.sub(r'\[([^\]]+)\]\((https?://[^)\s]+)\)', _stash, s)
    if mentions:
        s = _MENTION.sub(lambda m: _keep(m[0]), s)
    # 2) escape control chars on the remaining content (defuses <!channel> etc.)
    s = esc(s)
    s = _BROADCAST.sub(lambda m: f'@​{m[1]}', s)
    # 3) Markdown → mrkdwn
    s = re.sub(r'^#{1,6}\s+(.+?)\s*$', r'**\1**', s, flags=re.M)  # headers → bold
    s = _BULLET.sub(lambda m: '    ◦ ' if m[1] else '• ', s)  # - item → • item
    s = _ITALIC.sub(r'_\1_', s)  # *italic* → _italic_ (Slack reads *x* as bold)
    s = re.sub(r'~~(.+?)~~', r'~\1~', s)  # ~~strike~~ → ~strike~
    s = re.sub(r'\*\*(.+?)\*\*', r'*\1*', s)  # **bold** → *bold*
    s = re.sub(r'__(.+?)__', r'*\1*', s)  # __bold__ → *bold*
    s = re.sub(r'^\s*([-*_])\1{2,}\s*$', '', s, flags=re.M)  # --- rules → gone
    # 4) re-insert links as <url|text> (escape the visible text, keep the url raw)
    for i, (txt, url) in enumerate(links):
        etxt = txt.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        s = s.replace(f'\x00L{i}\x00', f'<{url}|{etxt}>')
    return re.sub(r'\x00K(\d+)\x00', lambda m: stash[int(m[1])], s)


def oauth_configured() -> bool:
    """Whether "Add to Slack" can start here: the server holds Varic's Slack app."""
    from django.conf import settings

    return bool(
        settings.SLACK_CLIENT_ID
        and settings.SLACK_CLIENT_SECRET
        and settings.SLACK_OAUTH_REDIRECT_URI
        and settings.SLACK_OAUTH_SUCCESS_URL
    )


def oauth_authorize_url(state: str) -> str:
    """The Slack 'Add to Slack' consent URL for the bot-token install."""
    from urllib.parse import urlencode

    from django.conf import settings

    user_scope = {'user_scope': 'search:read'} if settings.SLACK_SEARCH_OAUTH else {}
    q = urlencode(
        {
            **user_scope,
            'client_id': settings.SLACK_CLIENT_ID,
            'scope': settings.SLACK_BOT_SCOPES,
            'redirect_uri': settings.SLACK_OAUTH_REDIRECT_URI,
            'state': state,
        }
    )
    return f'https://slack.com/oauth/v2/authorize?{q}'


def oauth_exchange(code: str) -> dict:
    """Exchange the OAuth `code` for a bot token via oauth.v2.access. Returns the
    raw response (access_token, team, bot_user_id, …). Raises SlackError on failure.
    redirect_uri MUST match the authorize call and the app's registered value."""
    from django.conf import settings

    resp = requests.post(
        f'{_API}/oauth.v2.access',
        data={
            'client_id': settings.SLACK_CLIENT_ID,
            'client_secret': settings.SLACK_CLIENT_SECRET,
            'code': code,
            'redirect_uri': settings.SLACK_OAUTH_REDIRECT_URI,
        },
        timeout=_TIMEOUT,
    )
    data = resp.json()
    if not data.get('ok'):
        raise SlackError(data.get('error', 'oauth_failed'))
    return data


class SlackClient:
    def __init__(self, bot_token: str):
        self.token = bot_token

    def _headers(self, json_body: bool = False):
        h = {'Authorization': f'Bearer {self.token}'}
        if json_body:
            h['Content-Type'] = 'application/json; charset=utf-8'
        return h

    def auth_test(self) -> dict:
        """Who this bot token is: `team_id`, `team`, `user_id`. Raises SlackError if refused,
        a 502 when Slack could not be asked."""
        from ninja.errors import HttpError

        try:
            resp = requests.post(f'{_API}/auth.test', headers=self._headers(), timeout=_TIMEOUT)
            data = resp.json()
        except (requests.RequestException, ValueError):
            raise HttpError(
                502, 'Could not reach Slack to check the bot token. Try again.'
            ) from None
        if not data.get('ok'):
            raise SlackError(data.get('error', 'unknown_error'))
        # The bot's granted scopes ride a header, not the body.
        scopes = resp.headers.get('x-oauth-scopes')
        return {**data, 'scopes': scopes} if isinstance(scopes, str) else data

    def display_name(self, user_id: str) -> str:
        """The name people type to mention `user_id` (its profile's display name), or '' when
        Slack will not say. `auth.test`'s `user` is the username, which drops the punctuation a
        manifest's display name has (`varic-local` becomes `variclocal`)."""
        try:
            data = requests.get(
                f'{_API}/users.info',
                headers=self._headers(),
                params={'user': user_id},
                timeout=_TIMEOUT,
            ).json()
        except (requests.RequestException, ValueError):
            return ''
        profile = (data.get('user') or {}).get('profile') or {} if data.get('ok') else {}
        return profile.get('display_name') or profile.get('real_name') or ''

    def post_message(
        self, channel: str, text: str, thread_ts: str = None, blocks: list = None
    ) -> dict:
        payload = {'channel': channel, 'text': text}  # text = notification fallback
        if thread_ts:
            payload['thread_ts'] = thread_ts
        if blocks:
            payload['blocks'] = blocks
        resp = requests.post(
            f'{_API}/chat.postMessage', headers=self._headers(True), json=payload, timeout=_TIMEOUT
        )
        data = resp.json()
        if not data.get('ok'):
            raise SlackError(data.get('error', 'unknown_error'))
        return data

    def add_reaction(self, channel: str, timestamp: str, name: str) -> dict:
        """`reactions.add` — needs the `reactions:write` scope, which installs older than
        that scope do not have; Slack answers `missing_scope` and the caller degrades.

        `already_reacted` is SUCCESS. A Slack redelivery, or a second run in the same
        thread, must not read as a failure and turn into a posted message the channel did
        not need."""
        resp = requests.post(
            f'{_API}/reactions.add',
            headers=self._headers(True),
            json={'channel': channel, 'timestamp': timestamp, 'name': name},
            timeout=_TIMEOUT,
        )
        data = resp.json()
        if not data.get('ok') and data.get('error') != 'already_reacted':
            raise SlackError(data.get('error', 'unknown_error'))
        return data

    def download(self, url_private: str, max_bytes: int = 5_000_000) -> bytes:
        from urllib.parse import urlsplit

        url = urlsplit(url_private)
        if url.scheme != 'https' or url.netloc != 'files.slack.com':
            raise SlackError('unrecognized private file host')
        with requests.get(
            url_private,
            headers=self._headers(),
            timeout=_TIMEOUT,
            stream=True,
            allow_redirects=False,
        ) as resp:
            if resp.status_code != 200:
                raise SlackError('private download unavailable')
            data = bytearray()
            for chunk in resp.iter_content(65536):
                if len(data) + len(chunk) > max_bytes:
                    raise SlackError('file too large')
                data.extend(chunk)
        return bytes(data)

    def replies(self, channel: str, thread_ts: str, limit: int = 200, oldest: str = '') -> list:
        params = {'channel': channel, 'ts': thread_ts, 'limit': limit}
        if oldest:
            params['oldest'] = oldest
        return web_api(self.token, 'conversations.replies', params).get('messages') or []


def web_api(token, method, params):
    import time

    post = method in ('chat.postMessage', 'reactions.add', 'reactions.remove')
    form = method.startswith('files.') and method != 'files.info'  # Slack: POST, form body
    for attempt in range(2):
        try:
            response = requests.request(
                'POST' if post or form else 'GET',
                f'{_API}/{method}',
                timeout=15,
                headers={'Authorization': f'Bearer {token}'},
                **({'json': params} if post else {'data': params} if form else {'params': params}),
            )
            if response.status_code != 429:
                data = response.json()
                if not data.get('ok'):
                    error = SlackError(data.get('error', 'unknown_error'))
                    error.needed = data.get('needed') or ''
                    raise error
                return data
            retry = int(response.headers.get('Retry-After', '1'))
        except (requests.RequestException, ValueError) as exc:
            raise SlackError('Slack API unavailable') from exc
        if attempt or retry > 3:
            raise SlackError(f'rate limited; retry after {retry} seconds')
        time.sleep(max(0, retry))
