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
import json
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


APPROVE_ACTION = 'slack_gate_approve'
REJECT_ACTION = 'slack_gate_reject'
#: One Approve per issue key the thread wrote, plus "Create a new issue": `<prefix>_<n>`, as
#: Slack wants every action id in a block distinct. The value is `<run id>|<choice>` — the key,
#: or NEW_ISSUE.
APPROVE_ISSUE_ACTION = 'slack_gate_approve_issue'
NEW_ISSUE = '+'
MAX_KEY_BUTTONS = 5


def approve_choice(value) -> tuple[int, str] | None:
    """`(run id, choice)` off an Approve button's value; choice '' = no issue was picked."""
    run, _, choice = str(value or '').partition('|')
    try:
        return int(run), choice
    except ValueError:
        return None


def approval_blocks(objective: str, run_id, keys=(), can_create=False) -> list:
    """Block Kit for the in-thread approval prompt: the drafted objective + Approve
    / Reject buttons carrying the run id. Slack section text caps at 3000 chars.

    `keys`: the ticket keys the thread wrote. Two or more and Approve becomes one button per
    key — which ticket the work implements — plus "Create a new ticket" when `can_create`."""
    body = to_mrkdwn(objective or 'this change')
    keys = list(keys)[:MAX_KEY_BUTTONS] if len(keys) > 1 else []
    choices = [*keys, *([NEW_ISSUE] if keys and can_create else [])]
    approve = [
        {
            'type': 'button',
            'text': {
                'type': 'plain_text',
                'text': f'Run on {c}' if c != NEW_ISSUE else 'Create a new ticket',
            },
            **({'style': 'primary'} if i == 0 else {}),
            'action_id': f'{APPROVE_ISSUE_ACTION}_{i}',
            'value': f'{run_id}|{c}',
        }
        for i, c in enumerate(choices)
    ] or [
        {
            'type': 'button',
            'text': {'type': 'plain_text', 'text': 'Approve & run'},
            'style': 'primary',
            'action_id': APPROVE_ACTION,
            'value': str(run_id),
        }
    ]
    return [
        {
            'type': 'section',
            'text': {'type': 'mrkdwn', 'text': f'*Ready to build:*\n{body[:2800]}'},
        },
        *(
            [
                {
                    'type': 'context',
                    'elements': [{'type': 'mrkdwn', 'text': 'Which ticket is this for?'}],
                }
            ]
            if keys
            else []
        ),
        {
            'type': 'actions',
            'elements': [
                *approve,
                {
                    'type': 'button',
                    'text': {'type': 'plain_text', 'text': 'Reject'},
                    'style': 'danger',
                    'action_id': REJECT_ACTION,
                    'value': str(run_id),
                },
            ],
        },
    ]


#: Slack's section block caps at 3000 characters. Everything posted is clipped to the same
#: figure, on EVERY branch, because the alternative shipped: only the branch that drew a
#: button clipped, so the model's second field silently decided whether its first one
#: arrived whole. The marker is the other half — a message cut off mid-sentence with nothing
#: saying so is a message a reader trusts as complete.
POST_LIMIT = 2900


def clip(text: str, limit: int = POST_LIMIT) -> str:
    """`text`, cut to `limit` and SAYING it was cut. Never silently."""
    s = str(text or '')
    if len(s) <= limit:
        return s
    return (
        s[:limit].rstrip()
        + f'\n…[truncated {len(s) - limit} characters — open the run for the rest]'
    )


SHOW_DETAILS_ACTION = 'slack_show_technical'
SHOW_DETAILS_LABEL = 'Show technical details'


def answer_blocks(text: str, run_id, node_id: str) -> list:
    """Block Kit for an answer written for everyone, with the engineering version one click
    away.

    THE BUTTON CARRIES A POINTER, NEVER THE TEXT — `<run id>|<node id>`, naming the reply
    step that published the detail. Slack caps a button `value` at 2000 bytes and a real
    diagnosis clears that on its own; the text is already durable on that step's NodeRun, so
    the click reads it back from there. That is also what lets the detail be revealed to ONE
    person, which is the whole reason it is a button rather than a second paragraph.
    """
    return [
        {'type': 'section', 'text': {'type': 'mrkdwn', 'text': to_mrkdwn(clip(text))}},
        {
            'type': 'actions',
            'elements': [
                {
                    'type': 'button',
                    'text': {'type': 'plain_text', 'text': SHOW_DETAILS_LABEL},
                    'action_id': SHOW_DETAILS_ACTION,
                    'value': f'{run_id}|{node_id}',
                }
            ],
        },
    ]


def parse_details_value(value):
    """(run_id, node_id) from a Show-technical-details button, or None if the value is not
    one this build wrote. Refusing beats guessing: the value arrives over the interactions
    webhook and everything downstream of it is a database lookup."""
    run_id, _, node_id = str(value or '').partition('|')
    if not (run_id.isdigit() and node_id and '.' not in node_id):
        return None
    return int(run_id), node_id


def post_to_response_url(response_url: str, payload: dict) -> bool:
    """Post to an interactive message's `response_url`. True when Slack accepted it.

    Best-effort — a failed update must not crash the settle task — but the ANSWER matters
    now that one caller has somewhere else to go: the url is valid 30 minutes and 5 posts,
    and a click on an older message is an ordinary thing a person does, not an error. Slack
    answers `expired_url` for those, so a caller that can fall back to a thread reply needs
    to be told rather than left thinking it posted.
    """
    if not response_url:
        return False
    try:
        resp = requests.post(response_url, json=payload, timeout=_TIMEOUT)
    except requests.RequestException as exc:  # pragma: no cover
        print(f'[slack] response_url post failed: {exc}', flush=True)
        return False
    if resp.status_code >= 400:
        print(f'[slack] response_url refused: {resp.status_code} {resp.text[:120]}', flush=True)
        return False
    body = (resp.text or '').strip()
    try:
        return json.loads(body).get('ok', True) is not False
    except ValueError:
        # Slack's happy path here is the literal body `ok`; anything else that still
        # carried a 200 is only refused when it says so in words.
        return 'expired' not in body.lower()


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
