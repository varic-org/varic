"""`migrate` for the desktop install, with the two checks an installed app's data needs first.

    manage.py desktop_migrate

The app runs this before it starts the server (`apps/desktop/lib/backend/migrate.js`).
`core/schema_guard.py` holds the rules: data from a newer app is refused untouched, and a
database that is about to be migrated is copied first. A refusal is ONE SENTENCE on stderr
and exit status 3; the app shows that sentence as it is.
"""

import sys

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader

from core import schema_guard

REFUSED = 3


def _pending():
    executor = MigrationExecutor(connection)
    try:
        return bool(executor.migration_plan(executor.loader.graph.leaf_nodes()))
    finally:
        # The copy is taken next, by a connection of its own.
        connection.close()


class Command(BaseCommand):
    help = 'Apply migrations to the desktop database, guarded. Desktop profile only.'

    def handle(self, *args, **options):
        database = settings.DATABASES['default']
        if database['ENGINE'] != 'django.db.backends.sqlite3':
            raise CommandError(
                'desktop_migrate is for the desktop profile (config.settings_desktop).'
            )
        known = set(MigrationLoader(None, ignore_no_migrations=True).disk_migrations)
        try:
            made = schema_guard.before_migrate(str(database['NAME']), known, _pending)
        except schema_guard.Refused as refusal:
            self.stderr.write(str(refusal))
            sys.exit(REFUSED)
        if made:
            self.stdout.write(f'backup: {made}')
        call_command('migrate', interactive=False, verbosity=options['verbosity'])
