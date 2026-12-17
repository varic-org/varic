"""A workspace's own Slack app: its manifest, the checks a paste of its two tokens passes, and
whether its listener is really listening.

TWO KINDS, one code path: which backend holds the row decides. A server's row is the Cloud
connection (always on, the `slack-socket` service listens); the desktop app's is This
computer's (its own process listens while the app is open). They are two Slack apps, so one
Slack workspace may be connected on both.
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from agentbuilder.slack_team import BOT_REFUSED, Refused  # noqa: F401 -- the refusal's owner

from . import this_computer

CLOUD, COMPUTER = 'cloud', 'computer'
#: The bot's handle per kind: `/invite @varic` for the team's, `@varic-local` for this computer's.
HANDLE = {CLOUD: 'varic', COMPUTER: 'varic-local'}
NAME = {CLOUD: 'Varic', COMPUTER: 'Varic (this computer)'}
READ_SCOPES = (
    'channels:history',
    'groups:history',
    'im:history',
    'mpim:history',
    'channels:read',
    'groups:read',
    'im:read',
    'mpim:read',
    'users:read',
    'files:read',
)
SCOPES = [
    'app_mentions:read', 'channels:history', 'groups:history', 'channels:read', 'groups:read',
    'chat:write', 'chat:write.customize', 'users:read', 'reactions:write', 'files:read',
    'im:history', 'mpim:history', 'im:read', 'mpim:read', 'files:write',
]  # fmt: skip
#: Asked for, never required: a token without one connects and that one thing degrades
#: (`files:write`: data is posted as a code block instead of a file, `agents_slack_out`).
OPTIONAL = frozenset({'files:write'})
#: A listener beats every `agents_socket.EVERY_S`; three missed beats is a listener gone.
STALE = timedelta(seconds=90)

APP_REFUSED = 'This app-level token can’t open a connection.'
MISSING = 'Your Slack app is missing permissions Varic needs.'
NOT_YET = 'Connecting to Slack — this takes up to 30 seconds.'
STOPPED = 'Varic’s Slack listener isn’t running.'
NO_SECRET = 'Slack events can’t reach this server: its Slack signing secret is not set.'
APP_TAKEN = ('This Slack app is already connected to another Varic workspace — create a separate '
             'Slack app for this one.')  # fmt: skip
APP_TAKEN_CLOUD = ('This Slack app is already connected to cloud Varic — create a separate Slack '
                   'app for this computer.')  # fmt: skip
BOT_ONLY = ('Only a bot token is saved, so nothing hears Slack. Connect again with both tokens, '
            'or with Add to Slack.')  # fmt: skip


def kind() -> str:
    return COMPUTER if this_computer.desktop() else CLOUD


def manifest(k: str | None = None) -> dict:
    from django.conf import settings

    scopes = {'bot': list(SCOPES)}
    if settings.SLACK_SEARCH_OAUTH:
        scopes['user'] = ['search:read']
    k = k or kind()
    return {
        'display_information': {'name': NAME[k], 'description': 'Your Varic agents in Slack'},
        'features': {'bot_user': {'display_name': HANDLE[k], 'always_online': True},
                     'app_home': {'messages_tab_enabled': True,
                                  'messages_tab_read_only_enabled': False}},
        'oauth_config': {'scopes': scopes},
        'settings': {
            'event_subscriptions': {'bot_events': [
                'app_mention', 'message.channels', 'message.groups', 'message.im',
                'app_uninstalled', 'tokens_revoked',
            ]},
            'interactivity': {'is_enabled': True},
            'socket_mode_enabled': True, 'org_deploy_enabled': False,
            'token_rotation_enabled': False,
        },
    }  # fmt: skip


def check_shapes(bot: str, app: str) -> None:
    if not bot.startswith('xoxb-'):
        what = ('That’s a user token — copy the Bot User OAuth Token instead.'
                if bot.startswith('xoxp-') else 'A bot token starts with xoxb-.')  # fmt: skip
        raise Refused('bot_token', what)
    if not app.startswith('xapp-'):
        raise Refused('app_token', 'An app-level token starts with xapp-.')


def check_app_token(app: str) -> None:
    """Slack opens a Socket Mode connection for `app` (`apps.connections.open`), or Refused.
    The URL it hands back is never used: it expires unopened."""
    import requests

    try:
        said = requests.post('https://slack.com/api/apps.connections.open', timeout=15,
                             headers={'Authorization': f'Bearer {app}'}).json()  # fmt: skip
    except (requests.RequestException, ValueError):
        raise ValueError('Could not reach Slack to check the app-level token. Try again.') from None
    if not said.get('ok'):
        raise Refused('app_token', APP_REFUSED, said.get('error', 'unknown_error'))


def app_id_of(bot: str, bot_id: str) -> str:
    """The Slack app a bot token belongs to (`bots.info`), '' when Slack does not say: two
    listeners on one app token would split its events between them."""
    import requests

    if not bot_id:
        return ''
    try:
        said = requests.get('https://slack.com/api/bots.info', timeout=15, params={'bot': bot_id},
                            headers={'Authorization': f'Bearer {bot}'}).json()  # fmt: skip
    except (requests.RequestException, ValueError):
        return ''
    return str((said.get('bot') or {}).get('app_id') or '') if said.get('ok') else ''


def check_app_unique(app_id: str, conn, cloud_app_id: str = '') -> None:
    """One Slack app, one listener: refused when another row here holds `app_id`, or (this
    computer) when the cloud connection is the same app (`cloud_app_id`, read by the page)."""
    from agentbuilder.models import Connection

    if not app_id:
        return
    if cloud_app_id and cloud_app_id == app_id:
        raise Refused('app_taken', APP_TAKEN_CLOUD, 'app_already_connected')
    others = Connection.objects.filter(integration='slack', public_config__app_id=app_id)
    if conn is not None and conn.pk:
        others = others.exclude(pk=conn.pk)
    if others.exists():
        raise Refused('app_taken', APP_TAKEN, 'app_already_connected')


def check_scopes(granted) -> None:
    """`granted`: the scopes Slack named for the bot token (auth.test's `x-oauth-scopes`).
    None when Slack did not say: nothing to compare."""
    if not isinstance(granted, str):
        return
    have = {s.strip() for s in granted.split(',') if s.strip()}
    if missing := [s for s in SCOPES if s not in have and s not in OPTIONAL]:
        raise Refused('scopes', MISSING, 'missing_scope: ' + ', '.join(missing), missing)


def approvers(text) -> list:
    raw = text if isinstance(text, list) else str(text or '').replace(',', ' ').split()
    return [str(u).strip() for u in raw if str(u).strip()]


def own_app(conn) -> bool:
    return bool((conn.secret_config or {}).get('app_token'))


def via(conn) -> str:
    """`own` (its own app, Socket Mode), `varic` (Add to Slack, the webhook) or `bot_only`:
    a bot token pasted with no app-level token, which no listener can hear for."""
    if own_app(conn):
        return 'own'
    return 'varic' if (conn.public_config or {}).get('installed_by') else 'bot_only'


def listening(conn, now=None) -> tuple[bool, str]:
    """Whether Slack's events reach this row's agents now, and if not, why -- in words.
    An own app: its listener's last beat (`agents_socket.beat`). Varic's app: the webhook,
    which needs the server's signing secret."""
    import os

    from credentials_core import VALIDATION_ERROR, row_state, usable

    from .connection_scope import mode_of

    pub = conn.public_config or {}
    if not usable(row_state(pub, 'slack', mode_of(None))):
        return False, pub.get(VALIDATION_ERROR) or 'Slack ended Varic’s access.'
    # A row with no app-level token is heard over the signed webhook on a server however its
    # bot token came: Add to Slack, a pasted bot token of Varic's app (a server without OAuth),
    # or an Add to Slack row whose `installed_by` an older form save dropped. Only this
    # computer, which no webhook reaches, cannot hear a bot token alone.
    if via(conn) == 'bot_only' and kind() == COMPUTER:
        return False, BOT_ONLY
    if not own_app(conn):
        secret = os.environ.get('VARIC_SLACK_SIGNING_SECRET')
        return (True, '') if secret else (False, NO_SECRET)
    if conn.listen_error:
        return False, conn.listen_error
    now = now or timezone.now()
    if conn.listened_at is None:
        # Never heard from: still connecting, or no listener picked the row up at all (a
        # server whose `slack-socket` service is not running) -- that one must not read as
        # "connecting" for ever. `beat` writes with `.update()`, which leaves `updated_at`.
        saved = conn.updated_at
        return False, (STOPPED if saved and now - saved > STALE else NOT_YET)
    if now - conn.listened_at > STALE:
        return False, STOPPED
    return True, ''
