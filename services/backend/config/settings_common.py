"""Settings both profiles share. Never the settings module itself: hosted is
`config.settings` (Postgres, Redis, celery), desktop is `config.settings_desktop`
(one SQLite file, nothing else running). Each star-imports this and adds what differs."""

import os
import sys
from pathlib import Path

from . import plugins  # the plugin hook: absent capability unless VARIC_PLUGIN_PATH is set
from .env import config

BASE_DIR = Path(__file__).resolve().parent.parent

#: A vendor key in this process's environment is never spent on anyone's behalf: every key is a
#: user's, read from the database. Dropped here, before any SDK or CLI child can read one.
VENDOR_KEY_ENV = (
    'ANTHROPIC_API_KEY',
    'ANTHROPIC_AUTH_TOKEN',
    'CLAUDE_CODE_OAUTH_TOKEN',
    'OPENAI_API_KEY',
    'GEMINI_API_KEY',
    'GOOGLE_API_KEY',
    'OPENROUTER_API_KEY',
)
for _name in VENDOR_KEY_ENV:
    os.environ.pop(_name, None)

# Shared-library import bootstrap:
# lessons_core (docs/MEMORY_LOCAL_SPEC.md §S4.1) and knowledge_core (the product-intent KB
# renderer + caps). All live at services/<name> — SIBLINGS
# of this backend package — so in the repo layout (manage.py / gunicorn / celery run from
# services/backend) they aren't importable without help. Settings load first on every
# Django entrypoint, so this is the single chokepoint: append the repo-layout parent
# (services/) when a lib isn't already resolvable. GUARDED so the Docker
# layout needs no path tricks — the images copy each lib to /app/<name>,
# next to this config package, where it already resolves. Guard on the PACKAGE MARKER
# (__init__.py), not the bare dir: docker-compose's `./services/<core>:/app/<core>`
# bind mount leaves an empty ghost `services/backend/<core>/` dir on the host after
# containers run (invisible to git), and an empty dir would satisfy is_dir() while resolving
# as a broken namespace package — crashing every host-side Django entrypoint.
for _shared_lib in (
    'integrations',
    'llm_core',
    'rulebook_core',
    'lessons_core',
    'knowledge_core',
    'plans_core',
    'resolver_core',
    'setup_core',
    'setup_engine',
):
    if (BASE_DIR / _shared_lib / '__init__.py').is_file():
        continue
    _services_dir = str(BASE_DIR.parent)
    if (BASE_DIR.parent / _shared_lib / '__init__.py').is_file() and _services_dir not in sys.path:
        sys.path.append(_services_dir)

# D2 run gate. When True, a run can only start if the project has VALID GitHub +
# Anthropic credentials; when False (default), runs fall back to the ambient server
# credentials. Ship False, have the operator set creds via the UI, THEN flip True.
CREDENTIAL_RUN_GATE_ENFORCED = config('CREDENTIAL_RUN_GATE_ENFORCED', default=False, cast=bool)

# Who may create an account. `open` (varic.ai): anyone. `invite` (self-host): only the
# address an unexpired, unredeemed WorkspaceInvite was sent to (`devtools/api/auth.py`).
# A typo must not quietly fall back to open signup on a box that meant to be closed.
VARIC_SIGNUP = config('VARIC_SIGNUP', default='open')
if VARIC_SIGNUP not in ('open', 'invite'):
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured(f"VARIC_SIGNUP must be 'open' or 'invite', not {VARIC_SIGNUP!r}.")

# R797: the private-network hosts this server may reach (`credentials_core.private_reach`) and
# the public IP it connects out from (Settings › About), the operator's alone -- nothing in the
# app sets them. A bad entry stops the server naming it. The database and Redis hosts are never
# allowable.
from credentials_core import private_reach as _reach  # noqa: E402

try:
    VARIC_PUBLIC_IP = _reach.public_ip(config(_reach.PUBLIC_IP_ENV, default=''))
    _reach.install(
        _reach.load(
            config('VARIC_PRIVATE_ALLOW', default=''),
            hosts=(config('POSTGRES_HOST', default=''), config('REDIS_HOST', default='')),
        )
    )
except _reach.BadEntry as _exc:
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured(str(_exc)) from None

# Boxes run a workspace's tickets and scans (`devtools/host_demand.py`). OFF: a box serves
# setup only, and with the fleet gone nothing in the cloud runs a ticket.
VARIC_BOX_EXECUTION = config('VARIC_BOX_EXECUTION', default=False, cast=bool)
# Box jobs reach their model through boxlink's /llm/ proxy with a per-job token, so no model
# key ever lands on a box (`devtools/llm_tokens.py`). OFF = the rollback: H6 and a box's
# runner are served the project's key again.
VARIC_BOX_LLM_PROXY = config('VARIC_BOX_LLM_PROXY', default=True, cast=bool)

# Fallback GitHub identity for posting workflow reviews/comments. Preference is
# always the project's OWN GitHub credential (the review then posts under that
# user's GitHub username); this varic-bot token is used ONLY when a project has
# no GitHub credential. Leave empty to require a per-project credential instead.
VARIC_GITHUB_BOT_TOKEN = config('VARIC_GITHUB_BOT_TOKEN', default='')

# Slack "Add to Slack" OAuth (client_id/secret from the Slack app's Basic Information;
# empty = OAuth disabled, the manual token-paste form still works). Scopes are
# env-tunable for staged rollout. The redirect URI must EXACTLY match the one
# registered in the Slack app's OAuth & Permissions → Redirect URLs.
SLACK_CLIENT_ID = config('SLACK_CLIENT_ID', default='')
SLACK_CLIENT_SECRET = config('SLACK_CLIENT_SECRET', default='')
SLACK_SEARCH_OAUTH = config('SLACK_SEARCH_OAUTH', default=False, cast=bool)
SLACK_BOT_SCOPES = config(
    'SLACK_BOT_SCOPES',
    # `reactions:write` is the newest, and the one that is not load-bearing: a mention
    # is acknowledged with 👀 the moment it arrives, and a workspace whose token predates
    # the scope posts a short message instead (`exec_action_slack._slack_react`). An
    # existing install keeps working; a re-install starts reacting.
    #
    # `files:read` was DOCUMENTED and never requested. `tasks_slack._slack_images` needs it
    # and the Slack seed binds `{{ start.images }}`, so an OAuth install could not fetch a
    # screenshot anybody dropped in a thread and nothing said why. Added here rather than
    # removed from the doc, because the attachment path is shipped and tested; it rides the
    # same re-install `reactions:write` already needs.
    #
    # `files:write` uploads the data an agent answers with (a CSV, a long table) as a file
    # in the thread (`agents_slack_out`); without it the data is posted as a code block and
    # the Slack status names the scope. Not load-bearing either.
    #
    # Keep this list and the Slack app's documented scopes in step, in BOTH directions
    # — a permission we ask for and never document, and one we document and never ask for,
    # are the same drift.
    default='app_mentions:read,chat:write,channels:history,groups:history,users:read,'
    'files:read,files:write,reactions:write,im:history,mpim:history,channels:read,groups:read,im:read,mpim:read',
)
# No host defaults anywhere below: a callback URL is a deployment's own address, and a
# default here once sent every fresh install's OAuth round-trip to somebody else's
# staging host. Empty = the flow is not configured and its start endpoint 503s by name.
SLACK_OAUTH_REDIRECT_URI = config('SLACK_OAUTH_REDIRECT_URI', default='')
# Where to send the browser after the callback finishes — the projects page reads
# ?slack=connected|error and toasts it (the bare '/' route drops the query on its
# Navigate redirect, so land somewhere that keeps it).
SLACK_OAUTH_SUCCESS_URL = config('SLACK_OAUTH_SUCCESS_URL', default='')

# "Connect GitHub" — the GitHub App's OAuth (user-token) half. Empty client id/secret =
# the flow is disabled and `/github/oauth/start/` 503s; the manual token paste stays a
# peer, never a fallback. One App is registered PER
# ENVIRONMENT, so these differ between local, uat and prod; the redirect URI must match
# the App's registered Callback URL exactly.
#
# There is deliberately NO private key here: installation (bot) tokens are out of scope
# for v1, because the runner fetches credentials once per run and a 1-hour installation
# token would die mid-run.
GITHUB_APP_ID = config('GITHUB_APP_ID', default='')
GITHUB_APP_SLUG = config('GITHUB_APP_SLUG', default='')  # the /apps/<slug> in the install URL
GITHUB_CLIENT_ID = config('GITHUB_CLIENT_ID', default='')
GITHUB_CLIENT_SECRET = config('GITHUB_CLIENT_SECRET', default='')
GITHUB_OAUTH_REDIRECT_URI = config('GITHUB_OAUTH_REDIRECT_URI', default='')
# Where the callback returns the browser; the page reads ?github=connected|pending|error.
GITHUB_OAUTH_SUCCESS_URL = config('GITHUB_OAUTH_SUCCESS_URL', default='')

# Days a soft-deleted project is recoverable before it is hard-deleted. Credentials and
# runner tokens are destroyed much earlier — once no box unit runs for it — so this
# window is recovery time, never secret-retention time. See tasks.purge_deleted_projects.
PROJECT_PURGE_GRACE_DAYS = config('PROJECT_PURGE_GRACE_DAYS', default=30, cast=int)

# Feedback "Send logs" attaches a base64(gzip) log bundle (hard-capped at ~2.8MB in
# create_feedback). Raise Django's default 2.5MiB body limit so the full JSON request
# parses instead of 400-ing at the middleware with RequestDataTooBig.
#
# RAISED AGAIN 2026-09-24 (GENERAL_CHAT_SPLIT Phase 5) to sit ABOVE the chat attachment
# contract instead of under it. A chat turn arrives as ONE JSON body carrying up to 6 × 5
# MiB of base64, which is 40 MB of body plus framing; at 4 MB this middleware answered 400
# before `devtools/api/chat_input.py` ever saw the request, so the cap the product states
# and the cap the wire enforces disagreed. This is the OUTER WALL, never the contract —
# `_MAX_ATTACHMENT_BYTES` there is what refuses an oversized file, by name, with the number
# in the sentence. The ceiling is deliberately above it so that refusal is always OURS.
DATA_UPLOAD_MAX_MEMORY_SIZE = 48 * 1024 * 1024  # 48MB — above 6 × 5 MiB base64'd + framing

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # third party
    'django_celery_beat',
    'django_celery_results',
    'corsheaders',
    # internal
    'core',
    'devtools',
    'opsconsole',
    'agentbuilder',
    # A plugin's app, when VARIC_PLUGIN_PATH names its checkout (config/plugins.py).
    # Empty otherwise.
    *plugins.installed_apps(),
]

MIDDLEWARE = [
    # First, so it strips cookies after every other middleware has set them.
    'config.middleware.Cookieless',
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    # Must sit AFTER CsrfViewMiddleware so its response phase still runs and
    # actually writes the cookie this marks as needed.
    'config.middleware.SeedCsrfCookieMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    # The desktop's viewed-vs-running workspace is per request (`devtools.this_computer`).
    'devtools.this_computer.Middleware',
    # Names on the response the harness a first connect chose (`devtools.harness.autopick`).
    'devtools.harness.autopick.Announce',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# ── Email verification ───────────────────────────────────────────────────────
# There is no mail provider yet. Rather than block local development on one, a
# fixed code is accepted when VARIC_DEV_EMAIL_CODE is set — the code is also
# returned in the signup response so a dev never has to read a log.
#
# This is a bypass of the control that keeps domain discovery from leaking which
# workspaces exist at a customer, so it is gated on being explicitly switched on
# AND on DEBUG. Two conditions, because one env var is one typo away from
# production accepting 000000 as proof of owning any address on earth.
VARIC_DEV_EMAIL_CODE = config('VARIC_DEV_EMAIL_CODE', default='')
# NOT precomputed here. The condition is evaluated at USE time (devtools/api/__init__.py
# _email_bypass) because a boolean snapshotted at import cannot be re-checked, and a
# safety property you cannot re-check is not one — Django's own test runner turns
# DEBUG off after settings load, and a stale True would have survived it.

# Transactional email: Resend (RESEND_API_KEY) or any SMTP provider (EMAIL_HOST). Neither
# set = no mail is sent and the code is logged, which is the local-dev path — a developer
# never needs a provider. Both set = Resend (devtools/mailer.py).
RESEND_API_KEY = config('RESEND_API_KEY', default='')
EMAIL_HOST = config('EMAIL_HOST', default='')
# Blank = default, like every other knob here; garbage still fails at boot.
EMAIL_PORT = int(config('EMAIL_PORT', default='') or 587)
EMAIL_HOST_USER = config('EMAIL_HOST_USER', default='')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD', default='')
# Only an explicit off turns TLS off: an empty or mistyped value must not send the login
# in the clear.
EMAIL_USE_TLS = config('EMAIL_USE_TLS', default='').strip().lower() not in {
    '0',
    'false',
    'no',
    'off',
}
# Blank = on for port 465 (implicit TLS), off otherwise.
EMAIL_USE_SSL = (
    config('EMAIL_USE_SSL', default='').strip().lower() or ('1' if EMAIL_PORT == 465 else '0')
) in {'1', 'true', 'yes', 'on'}
# A test run must NEVER reach the provider. Not merely to save quota: the suite signs
# up fixture addresses like new@acme.com, which a verified domain happily accepts and
# then hard-bounces — and bounce rate is what sender reputation is made of. Enforced
# here rather than per-test so no future test can opt back in by forgetting.
# mailer.py names Django's SMTP backend explicitly, which bypasses the test runner's switch
# to the in-memory one: this guard is what keeps tests off the network.
if 'test' in sys.argv:
    RESEND_API_KEY = ''
    EMAIL_HOST = ''
# Must be an address the provider is allowed to send from (a domain verified with it).
# The default, `onboarding@resend.dev`, is Resend's sandbox sender and only delivers to
# the Resend account owner's own address: fine for a smoke test, useless for signups.
# `or`: the env template ships the key empty, and decouple keeps an empty string.
DEFAULT_FROM_EMAIL = config('DEFAULT_FROM_EMAIL', default='') or 'varic <onboarding@resend.dev>'
# Where the "Confirm email" button points. Must match the environment the account was
# created in, or the link verifies a session that does not exist there.
PUBLIC_APP_URL = config('PUBLIC_APP_URL', default='http://localhost:5174').rstrip('/')

# Identity is the email address. EmailBackend resolves a user by case-insensitive
# email; ModelBackend stays second because /admin posts a username field and the
# handful of legacy accounts with no email at all can only be reached that way.
# Order matters: the email lookup refuses to guess when an address is ambiguous,
# and a username-first backend would have already answered by then.
AUTHENTICATION_BACKENDS = [
    'devtools.auth_backends.EmailBackend',
    'django.contrib.auth.backends.ModelBackend',
]

# Passwords. Django ships these validators commented out in new projects, so this
# codebase has had NONE — '1234' is a valid password today. That was survivable
# while accounts were minted by hand in admin; public signup makes it a front door.
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {'min_length': 10},
    },
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
    {'NAME': 'devtools.password_validators.NotBlankPasswordValidator'},
]

# Sessions. Django's defaults are 14 days and NON-rolling: the clock starts at login
# and never resets, so a user of every single day is signed out on day 14 regardless
# of activity. That was invisible while the desktop threw its cookie away at quit;
# now that the session is sealed and survives a relaunch, this is what actually
# decides how often anyone sees a login screen. 30 days, rolling.
SESSION_COOKIE_AGE = 60 * 60 * 24 * 30
SESSION_SAVE_EVERY_REQUEST = True

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Asia/Kolkata'
USE_I18N = True
USE_TZ = True

# Where a chat attachment's BYTES live — the ONE place this location is named
# (`devtools/chat_store.py::root` reads it, nothing else). A setting rather than a bare
# env read because it has to be overridable per test (`override_settings`), and it takes
# its default from the environment because dev and prod mount the volume in the same
# place but a box may not (compose: `chat_attachments:/opt/chat-attachments`).
CHAT_ATTACHMENTS_ROOT = config('CHAT_ATTACHMENTS_ROOT', default='/opt/chat-attachments')

# The render sidecar's unix socket (compose `renderer`, mounted read-only into backend and
# celery): how a chat turn on this plane renders a PDF (`devtools/browser_renderer.py`).
# Empty means there is no sidecar here and the backend is not registered at all.
VARIC_RENDERER_SOCKET = config('VARIC_RENDERER_SOCKET', default='')

# The SearXNG sidecar (compose `searxng`, internal network only): where chat and agents on this
# plane search the web (`devtools/web_tools.py`). Empty means no web search here; a desktop
# then searches through its Varic server, on the team pass (`devtools/team_web.py`).
VARIC_SEARXNG_URL = config('VARIC_SEARXNG_URL', default='').rstrip('/')

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Where job logs and extension assets land. Read from the process environment with the
# defaults `devtools/logstore.py` and `devtools/extension/asset_store.py` have always
# used, so hosted resolves to exactly the directory it does today.
LOG_STORE_ROOT = os.environ.get('LOG_STORE_ROOT', '/app/joblogs')
EXTENSION_ASSETS_ROOT = os.environ.get('VARIC_EXTENSION_ASSET_ROOT') or '/app/extension_assets'

# What differs by profile and is not a location. Hosted values; desktop overrides all three.
BACKGROUND_BACKEND = 'celery'  # how a task leaves the request: celery | threads
PER_RUN_DATABASES = True  # a run gets its own Postgres database, dropped by the reaper
BOX_RPC_TRANSPORT = 'redis'  # how the backend reaches a box's agent: redis | inproc

# Logging
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '[{asctime}] {levelname} {name}: {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
    },
    'loggers': {
        'varic': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': False,
        },
        # With DEBUG off Django sends a 500's traceback to `mail_admins` only, which is
        # nowhere: a box's report failed every minute for days and no log said why.
        'django.request': {'handlers': ['console'], 'level': 'ERROR', 'propagate': False},
    },
}

CORS_ALLOW_CREDENTIALS = True
