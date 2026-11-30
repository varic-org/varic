"""The hosted profile: Postgres, Redis, celery. Everything profile-neutral is in
`settings_common`; the desktop profile is `settings_desktop`."""

from .env import config
from .settings_common import *  # noqa: F403
from .settings_common import CREDENTIAL_RUN_GATE_ENFORCED

SECRET_KEY = config('DJANGO_SECRET_KEY')

# Keys this repository ships, which therefore protect nothing. `.env.example` carries a
# working local default and docs/LOCAL_DEV.md's Configuration section lists DJANGO_SECRET_KEY among
# the values to replace "for production" — so the copy-and-forget path ends with a live
# deployment signing every session cookie and password-reset token with a string anyone
# can read here. Dockerfile.prod's is the build-time value `collectstatic` needs; it is
# inline on that RUN and generated per build, so it cannot reach a container, but a stale
# image or a future build that reintroduces an ENV would put it back.
# Refuse to serve on any of them rather than boot and look healthy. DEBUG gates it because
# `.env.example` ships DJANGO_DEBUG=True: local development is unaffected.
_SHIPPED_SECRET_KEYS = frozenset({'build-time-placeholder', 'change-me-in-production'})

# Encryption key(s) for per-project credentials (ProjectCredential), SEPARATE from
# SECRET_KEY. Comma-separated list of Fernet keys, primary (encrypting) key first;
# any key in the list can decrypt (MultiFernet → key rotation without a migration).
# Generate: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# Empty by default; devtools.crypto fails fast with a clear error if used while unset.
CREDENTIAL_ENCRYPTION_KEY = config('CREDENTIAL_ENCRYPTION_KEY', default='')

# Fail at startup, not on the first credential save, if the gate is enforced but no
# encryption key is configured (enforcement is the production path).
if CREDENTIAL_RUN_GATE_ENFORCED and not CREDENTIAL_ENCRYPTION_KEY:
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured(
        'CREDENTIAL_RUN_GATE_ENFORCED=True requires CREDENTIAL_ENCRYPTION_KEY to be set.'
    )

DEBUG = config('DJANGO_DEBUG', default=False, cast=bool)

# Whether this server stores a project's Claude SUBSCRIPTION token and hands it to that
# project's runner. Off here: holding a customer's subscription token server-side is a
# vendor-terms question nobody has signed off, so hosted answers exactly as it did before
# `Project.model_access` existed (no token accepted, none served). The owner flips this to
# True when that is settled. On in `settings_desktop`, where the token never leaves the
# user's own machine.
MODEL_ACCESS_SUBSCRIPTION_STORE = False
# Whether this server keeps a person's ChatGPT sign-in. Off here: like the subscription it is
# "just me, on this computer", so only the desktop app stores it.
PERSONAL_LOGINS_STORE = False

if SECRET_KEY in _SHIPPED_SECRET_KEYS and not DEBUG:
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured(
        f'DJANGO_SECRET_KEY is still {SECRET_KEY!r}, a value that ships in this '
        'repository. Set a real one — generate it with: python -c "from '
        'django.core.management.utils import get_random_secret_key; '
        'print(get_random_secret_key())"'
    )

ALLOWED_HOSTS = config('DJANGO_ALLOWED_HOSTS', default='localhost').split(',')

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': config('POSTGRES_DB'),
        'USER': config('POSTGRES_USER'),
        'PASSWORD': config('POSTGRES_PASSWORD'),
        'HOST': config('POSTGRES_HOST', default='db'),
        'PORT': config('POSTGRES_PORT', default='5432'),
    }
}

# Celery — REDIS_PASSWORD is the single source of the broker secret; the broker
# URL is DERIVED from it so rotating one can't silently desync the other (redis
# would AUTH-reject celery). Set CELERY_BROKER_URL explicitly only to override
# host/port/db.
REDIS_PASSWORD = config('REDIS_PASSWORD', default='')
REDIS_HOST = config('REDIS_HOST', default='redis')
REDIS_PORT = config('REDIS_PORT', default='6379')
REDIS_DB = config('REDIS_DB', default='0')
_redis_auth = f':{REDIS_PASSWORD}@' if REDIS_PASSWORD else ''
REDIS_URL = f'redis://{_redis_auth}{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}'
CELERY_BROKER_URL = config('CELERY_BROKER_URL', default=REDIS_URL)
CELERY_RESULT_BACKEND = config('CELERY_RESULT_BACKEND')
CELERY_TIMEZONE = 'Asia/Kolkata'
CELERY_BEAT_SCHEDULER = 'django_celery_beat.schedulers:DatabaseScheduler'
# The default queue is 'default' (NOT Celery's built-in 'celery') so it matches the
# prod worker's `-Q default,provisioning`. Without this, unrouted tasks (workflow
# scheduler/runner, reap_expired_runs) land on 'celery' which no prod worker consumes.
CELERY_TASK_DEFAULT_QUEUE = 'default'
# Provisioning tasks land on a dedicated 'provisioning' queue. The single worker
# MUST consume both: `celery -A config worker -Q default,provisioning`. reap_expired_runs
# stays on the default queue.
CELERY_TASK_ROUTES = {
    'devtools.tasks.reclaim_stale_scans': {'queue': 'provisioning'},
    # The worker-box lease reclaim. Same queue and same reason as the scan reclaim: it
    # runs on the control plane, which is the one place with a broker.
    'devtools.tasks.reclaim_stale_work': {'queue': 'provisioning'},
    # Test server: up to ten minutes of waiting on someone's model server per press. Its own
    # queue and worker (`celery-checks`, threads pool) so a test never holds one of the two
    # slots workflows run on.
    'devtools.tasks.run_endpoint_checks': {'queue': 'checks'},
}
# EVERY QUEUE NAMED ABOVE HAS A READER, and `infra/scripts/tests/test_celery_queues.py`
# is what keeps that true. A `setup` queue lived here for three months with nothing
# consuming it: the press returned 200, the row said `running`, and the person watched a
# spinner until the lease expired. Setup is not celery work any more -- a box claims it
# over outbound HTTPS (`devtools/host_work.py`), because a user's own server cannot reach
# a compose-internal broker at all.

# CORS — allow React dev server in local, production value set via env
CORS_ALLOWED_ORIGINS = config('CORS_ALLOWED_ORIGINS', default='http://localhost:5173').split(',')

CSRF_TRUSTED_ORIGINS = config('CSRF_TRUSTED_ORIGINS', default='http://localhost:8000').split(',')
