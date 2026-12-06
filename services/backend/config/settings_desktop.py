"""The desktop profile: this backend inside the desktop app, on one SQLite file, with no
Postgres, Redis, celery worker or Docker beside it. `DJANGO_SETTINGS_MODULE=config.settings_desktop`.

The app hands over exactly four values (`VARIC_DATA_DIR`, `VARIC_PORT`,
`VARIC_INSTALL_SECRET`, `VARIC_HOST_TOKEN`) and nothing is read from any `.env`.
"""

import base64
import os
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf import hkdf
from django.core.exceptions import ImproperlyConfigured

from . import env

env.use_process_env_only()
# Everything this profile writes (the SQLite file and its `-wal`/`-shm`, job logs,
# attachments) is this user's alone. `config/gunicorn_desktop.py` sets the same mask for
# the server and tightens a folder made before it; this covers `manage.py`.
os.umask(0o077)

from .settings_common import *  # noqa: E402, F403

_DATA_DIR = Path(os.environ['VARIC_DATA_DIR'])
_PORT = int(os.environ['VARIC_PORT'])
_INSTALL_SECRET = os.environ['VARIC_INSTALL_SECRET']
if not _INSTALL_SECRET:
    raise ImproperlyConfigured('VARIC_INSTALL_SECRET is empty; every key below derives from it.')
# What the app that started this server sends to be signed in (`POST
# /api/devtools/auth/local-session/`, header `X-Varic-Host-Token`). Only the app has
# it, so another program on this machine that finds the port gets nothing. Only this
# profile defines the setting; without it that route does not exist.
# It arrives in the process environment, which this user's other processes can read
# (`ps eww`, /proc). That comes with passing a secret by environment and is not defended
# here: the boundary this token draws is other users and other machines, not this user.
VARIC_HOST_TOKEN = os.environ['VARIC_HOST_TOKEN']
if not VARIC_HOST_TOKEN.isascii() or len(VARIC_HOST_TOKEN) < 32:
    raise ImproperlyConfigured('VARIC_HOST_TOKEN must be at least 32 ASCII characters.')


def _derive(purpose: str) -> bytes:
    # One install secret, one independent 32-byte key per purpose: a leak of the session
    # signing key says nothing about the key that encrypts stored credentials.
    # (`hkdf.HKDF`, not `HKDF`: an upper-case module global is a Django setting.)
    kdf = hkdf.HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=purpose.encode())
    return kdf.derive(_INSTALL_SECRET.encode())


SECRET_KEY = _derive('django').hex()
CREDENTIAL_ENCRYPTION_KEY = base64.urlsafe_b64encode(_derive('fernet')).decode()

DEBUG = False
# One fixed user per install (`manage.py ensure_local_user`), signed in by the app with
# `VARIC_HOST_TOKEN`. No invite can exist here, so 'invite' is "sign-up is closed": the
# sign-up route answers 403 `invite_required` before it looks at anything.
VARIC_SIGNUP = 'invite'
ALLOWED_HOSTS = ['127.0.0.1', 'localhost']
CORS_ALLOWED_ORIGINS = [f'http://127.0.0.1:{_PORT}']
CSRF_TRUSTED_ORIGINS = [f'http://127.0.0.1:{_PORT}']

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': _DATA_DIR / 'varic.sqlite3',
        'OPTIONS': {
            # IMMEDIATE takes the write lock at BEGIN, so every `transaction.atomic()` is
            # serialised against every other writer: it stands in for the Postgres advisory
            # locks (`core/dblock.py`) and removes the deferred-upgrade SQLITE_BUSY.
            # `core/apps.py` refuses to boot without it.
            'transaction_mode': 'IMMEDIATE',
            'timeout': 30,
            # WAL lets readers run while the one writer holds its lock. synchronous=NORMAL
            # is the documented pairing: the file cannot corrupt, and what a power cut can
            # lose is the last commits, not the database — for an fsync saved on every
            # commit made while all other writers wait.
            'init_command': 'PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;',
        },
        # Without a name the test runner uses a shared in-memory database, which is not the
        # engine configuration above: no file, no WAL, and no second thread's connection.
        'TEST': {'NAME': _DATA_DIR / 'test_varic.sqlite3'},
    }
}

LOG_STORE_ROOT = str(_DATA_DIR / 'joblogs')
CHAT_ATTACHMENTS_ROOT = str(_DATA_DIR / 'chat-attachments')
EXTENSION_ASSETS_ROOT = str(_DATA_DIR / 'extension_assets')
# Voice input's speech model (`devtools/api/attachments.py`): fetched here on first use,
# not into the person's `~/.cache/huggingface`.
WHISPER_MODEL_DIR = str(_DATA_DIR / 'whisper')
# `devtools/logstore.py` and `devtools/extension/asset_store.py` read these from the
# environment at call time, ahead of the settings above (a hosted operator repoints them
# without a restart). Here the data dir is the answer, so a value inherited from the shell
# that launched the app is dropped: a stray one would put job logs outside the data dir.
for _inherited in ('LOG_STORE_ROOT', 'LOG_STORE_BACKEND', 'VARIC_EXTENSION_ASSET_ROOT'):
    os.environ.pop(_inherited, None)

# This server also serves the app's interface (`core/desktop_spa.py`); hosted leaves that
# to nginx. Both locations are optional: with neither, the dist beside the code is served.
ROOT_URLCONF = 'config.urls_desktop'
VARIC_FRONTEND_DIST = os.environ.get('VARIC_FRONTEND_DIST', '')
VARIC_UI_CACHE_DIR = os.environ.get('VARIC_UI_CACHE_DIR', '')
# The version of the app that started this server. A cached UI bundle is served only when
# it is this version; unset, none is.
VARIC_SHELL_VERSION = os.environ.get('VARIC_SHELL_VERSION', '')


# In-app feedback is kept in this database AND sent on to the hosted server the app was
# built for (`devtools/feedback_forward.py`); with no `VARIC_URL` it stays here only. The
# shared token is taken OUT of the environment: it opens the hosted feedback route, and
# left in place it would open this server's own to anything that can reach the port
# (`devtools.api._voice_token_auth` reads the environment).
# The token is the app's default server's (`VOICE_TOKEN_ORIGIN`): pointed at any other server
# (a company's own), the feedback goes without it, or that server would hold Varic's token.
def _origin(url: str) -> str:
    """`scheme://host[:port]`, lowercased, default port dropped; '' when it is not one."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return ''
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        return ''
    default = {'http': 80, 'https': 443}[parts.scheme]
    return f'{parts.scheme}://{parts.hostname}' + (f':{port}' if port and port != default else '')


_HOSTED = os.environ.get('VARIC_URL', '').rstrip('/')
FEEDBACK_FORWARD_URL = f'{_HOSTED}/api/devtools/feedback/' if _HOSTED else ''
_VOICE_TOKEN = os.environ.pop('VOICE_TOKEN', '')
_VOICE_TOKEN_ORIGIN = _origin(os.environ.pop('VOICE_TOKEN_ORIGIN', ''))
FEEDBACK_FORWARD_TOKEN = (
    _VOICE_TOKEN if _VOICE_TOKEN_ORIGIN and _origin(_HOSTED) == _VOICE_TOKEN_ORIGIN else ''
)

# The model vendors this server may call over HTTP, and the surfaces that may call them
# (`llm_core/providers/registry.py` reads both from the environment at call time). Hosted
# gets them from its compose files; the app passes no such variable (`serverEnv` in
# `apps/desktop/lib/backend/launch.js` is an allowlist), so the profile states them — the
# same two values hosted ships, plus `openrouter`: run on this profile 2026-12-05, dark on
# hosted until a run is recorded there (R272; `test_plane_parity.PROVEN_ON_DESKTOP_ONLY`).
# Held to exactly that by `devtools/tests/test_chat_all_models.py`. Without them a project
# on this computer whose AI is ChatGPT, Gemini, OpenRouter or its own server is refused in chat.
os.environ['VARIC_HTTP_PROVIDERS'] = 'openai,google,endpoint,openrouter'
os.environ['VARIC_HTTP_SURFACES'] = 'extract,classify,chat,agent,consul,plan-review,premap'

BACKGROUND_BACKEND = 'threads'
# The user's Claude subscription token is kept in this machine's own database and given
# only to the runner on this machine. (Off on hosted; see `settings.py`.)
MODEL_ACCESS_SUBSCRIPTION_STORE = True
PERSONAL_LOGINS_STORE = True
PER_RUN_DATABASES = False
BOX_RPC_TRANSPORT = 'inproc'

# SQLite has one writer. `core.desktop_http` answers a request that timed out waiting for
# it with 503 JSON; it IS the session middleware (see that module for why it must be).
MIDDLEWARE = [
    'core.desktop_http.BusySessionMiddleware'
    if m == 'django.contrib.sessions.middleware.SessionMiddleware'
    else m
    for m in MIDDLEWARE  # noqa: F405
]
# Hosted rewrites the session row on every request to slide its expiry. Here that made
# every READ a writer: during a long write each GET waited 30 seconds and then failed on
# the session save alone. The app signs in again at every launch, so nothing needs the
# slide; a session is written when it changes.
SESSION_SAVE_EVERY_REQUEST = False
