from django.apps import AppConfig
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

_POSTGRES = 'django.db.backends.postgresql'
_SQLITE = 'django.db.backends.sqlite3'


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'

    def ready(self):
        # Registers the VERSION system check. A check, not a raise like the one below: the
        # web, celery and boxlink processes share this image, and only the web one answers it.
        from . import release  # noqa: F401

        # Here and not a system check: a WSGI boot runs no checks, and this must stop
        # gunicorn as surely as it stops `manage.py`. Settings only — no query, so it
        # also holds when the database is not reachable yet.
        for alias, db in settings.DATABASES.items():
            engine = db.get('ENGINE')
            if engine == _POSTGRES:
                continue
            if engine != _SQLITE:
                raise ImproperlyConfigured(
                    f'DATABASES[{alias!r}] uses {engine!r}. Claims are exclusive on Postgres '
                    '(advisory locks) and on SQLite (BEGIN IMMEDIATE) and nowhere else: '
                    'see core/dblock.py.'
                )
            if db.get('OPTIONS', {}).get('transaction_mode') != 'IMMEDIATE':
                raise ImproperlyConfigured(
                    f"DATABASES[{alias!r}] is SQLite without OPTIONS['transaction_mode'] = "
                    "'IMMEDIATE'. That option is the only thing keeping two claims from "
                    'taking the same job: see core/dblock.py.'
                )
