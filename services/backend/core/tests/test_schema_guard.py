"""An installed app's database, before `migrate`: data from a newer app is refused
untouched, and a database about to be migrated is copied first.

    infra/scripts/backend_tests_sqlite.sh core.tests.test_schema_guard

Every database here is a real SQLite FILE in a temp folder, in WAL mode like the app's, and
never the test database. `known` is what this checkout's migration files really are. The
whole boot (`manage.py desktop_migrate`, then the server) is `infra/scripts/e2e_desktop_upgrade.py`.
"""

import hashlib
import os
import sqlite3
import tempfile

from django.db.migrations.loader import MigrationLoader
from django.test import SimpleTestCase, tag

from core import schema_guard


def _sha(path):
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


class _Files(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name
        self.db = os.path.join(tmp.name, 'varic.sqlite3')
        self.known = set(MigrationLoader(None, ignore_no_migrations=True).disk_migrations)

    def make(self, rows):
        conn = sqlite3.connect(self.db)
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('CREATE TABLE django_migrations (id INTEGER PRIMARY KEY, app TEXT, name TEXT)')
        conn.execute('CREATE TABLE note (body TEXT)')
        conn.executemany('INSERT INTO django_migrations (app, name) VALUES (?, ?)', rows)
        conn.commit()
        conn.close()

    def names(self):
        return sorted(os.listdir(self.folder))


@tag('desktop')
class DataFromANewerApp(_Files):
    def test_a_migration_numbered_above_everything_this_code_has_is_refused_and_nothing_is_written(
        self,
    ):
        self.make([*self.known, ('devtools', '9999_from_a_newer_app')])
        before, listing = _sha(self.db), self.names()
        asked = []
        with self.assertRaises(schema_guard.Refused) as refusal:
            schema_guard.before_migrate(self.db, self.known, lambda: asked.append(1) or True)
        self.assertEqual(str(refusal.exception), schema_guard.DOWNGRADE)
        self.assertEqual(str(refusal.exception).count('.'), 1)  # one sentence
        self.assertEqual(_sha(self.db), before)
        self.assertEqual(self.names(), listing)  # no backup, no journal left behind
        self.assertEqual(asked, [])  # the database was never opened for writing

    def test_what_a_crash_left_in_the_wal_is_read_too(self):
        self.make(list(self.known))
        writer = sqlite3.connect(self.db)
        self.addCleanup(writer.close)
        writer.execute('PRAGMA wal_autocheckpoint=0')
        writer.execute("INSERT INTO django_migrations (app, name) VALUES ('core', '9000_later')")
        writer.commit()
        before = _sha(self.db)
        self.assertEqual(schema_guard.ahead_of_code(self.db, self.known), [('core', '9000_later')])
        self.assertEqual(_sha(self.db), before)

    def test_it_is_named(self):
        self.make([*self.known, ('devtools', '9999_from_a_newer_app'), ('core', '9000_later')])
        self.assertEqual(
            schema_guard.ahead_of_code(self.db, self.known),
            [('core', '9000_later'), ('devtools', '9999_from_a_newer_app')],
        )

    def test_a_migration_this_code_once_had_and_an_app_it_no_longer_has_are_an_upgrade(self):
        # `devtools.0075_pr_fix_harness` was applied by installs and then deleted from the tree.
        self.make(
            [*self.known, ('devtools', '0075_pr_fix_harness'), ('verticals', '0007_the_last_one')]
        )
        self.assertEqual(schema_guard.ahead_of_code(self.db, self.known), [])
        self.assertIsNone(schema_guard.before_migrate(self.db, self.known, lambda: False))

    def test_a_new_install_is_not_looked_at(self):
        self.assertIsNone(schema_guard.before_migrate(self.db, self.known, lambda: True))
        sqlite3.connect(self.db).close()  # the file exists and has no table yet
        self.assertIsNone(schema_guard.before_migrate(self.db, self.known, lambda: True))
        self.assertEqual(schema_guard.backups(self.db), [])


@tag('desktop')
class BackupBeforeMigrate(_Files):
    def test_a_pending_migration_copies_the_database_first_with_what_is_still_in_the_wal(self):
        self.make([('core', '0001_initial')])
        writer = sqlite3.connect(self.db)  # held open: its commit stays in the -wal file
        writer.execute('PRAGMA wal_autocheckpoint=0')
        writer.execute("INSERT INTO note VALUES ('written and not checkpointed')")
        writer.commit()
        self.assertGreater(os.path.getsize(self.db + '-wal'), 0)
        made = schema_guard.before_migrate(self.db, self.known, lambda: True)
        writer.close()
        self.assertEqual(os.path.dirname(made), self.folder)
        self.assertRegex(os.path.basename(made), r'^varic\.sqlite3\.backup-\d{8}T\d{6}Z$')
        self.assertFalse(os.path.exists(made + '-wal'))  # one whole file
        copy = sqlite3.connect(made)
        self.addCleanup(copy.close)
        self.assertEqual(
            copy.execute('SELECT body FROM note').fetchall(), [('written and not checkpointed',)]
        )
        self.assertEqual(copy.execute('PRAGMA integrity_check').fetchone(), ('ok',))

    def test_nothing_pending_makes_no_copy(self):
        self.make([('core', '0001_initial')])
        self.assertIsNone(schema_guard.before_migrate(self.db, self.known, lambda: False))
        self.assertEqual(schema_guard.backups(self.db), [])

    def test_the_newest_three_are_kept(self):
        self.make([('core', '0001_initial')])
        made = [schema_guard.backup(self.db, now=1_800_000_000 + day * 86400) for day in range(5)]
        self.assertEqual(schema_guard.backups(self.db), made[-3:])
        self.assertEqual(len([n for n in self.names() if '.backup-' in n]), 3)

    def test_a_copy_that_cannot_be_made_refuses_and_leaves_no_half_copy(self):
        with open(self.db, 'wb') as f:
            f.write(b'not a database at all' * 100)
        with self.assertRaises(schema_guard.Refused) as refusal:
            schema_guard.backup(self.db)
        self.assertIn('could not make a safety copy', str(refusal.exception))
        self.assertEqual([n for n in self.names() if '.backup-' in n], [])
