"""Never against a database varic cannot prove is local (R439 §7): no migration, seed or test
account runs when the target is remote or unknown, and a test login is never passed by NAME
where a value belongs.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_db_guard -v
"""

from __future__ import annotations

import os
import unittest

from setup_core.dbdetect import refusal
from setup_engine.home_harness import RecordingMachine, isolate_home
from setup_engine.make_login import literal_login
from setup_engine.tests.test_conversation import _Harness

REMOTE = {'engine': 'postgres', 'host': 'db.prod.example.com', 'local': False}
LOCAL = {'engine': 'postgres', 'host': 'localhost', 'local': True}


class RefusalTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_migrations_seeds_and_accounts_refuse_a_remote_database(self):
        for argv in (
            ['python', 'manage.py', 'migrate'],
            ['python', 'backend/manage.py', 'createsuperuser', '--noinput'],
            ['docker', 'compose', 'exec', 'backend', 'python', 'manage.py', 'loaddata', 'x'],
            ['npx', 'prisma', 'migrate', 'deploy'],
            ['npx', 'prisma', 'db', 'seed'],
            ['bin/rails', 'db:prepare'],
            ['alembic', 'upgrade', 'head'],
            ['npm', 'run', 'db:seed'],
            ['django-admin', 'migrate'],
            ['django-admin', 'createsuperuser', '--noinput'],
            ['python', '-m', 'django', 'migrate', '--settings', 'app.settings'],
            ['python', 'manage.py', 'shell', '-c', 'User.objects.all().delete()'],
            ['python', 'manage.py', 'dbshell'],
            ['docker', 'compose', 'exec', 'backend', 'django-admin', 'loaddata', 'x'],
        ):
            with self.subTest(argv=argv):
                self.assertIn('not on this machine', refusal(argv, REMOTE))
                # Nothing declared is a framework's file database: not refused.
                self.assertEqual(refusal(argv, None), '')
                self.assertEqual(refusal(argv, LOCAL), '')

    def test_other_commands_are_not_its_business(self):
        self.assertEqual(refusal(['npm', 'ci'], REMOTE), '')
        self.assertEqual(refusal(['python', 'manage.py', 'runserver'], None), '')


class LiteralLoginTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_the_name_where_the_value_belongs_is_refused_with_the_fix(self):
        for argv in (
            ['env', 'DJANGO_SUPERUSER_USERNAME=SETUP_TEST_USER', 'python', 'manage.py', 'x'],
            ['env', 'DJANGO_SUPERUSER_PASSWORD=$SETUP_TEST_PASSWORD', 'python', 'manage.py', 'x'],
            ['python', 'manage.py', 'createsuperuser', '--username', 'SETUP_TEST_USER'],
        ):
            with self.subTest(argv=argv):
                why = literal_login(argv)
                self.assertIn('make_test_login', why)
                self.assertIn('`as`', why)
        self.assertEqual(literal_login(['python', 'manage.py', 'createsuperuser']), '')


class InTheShellTest(_Harness, unittest.TestCase):
    def test_a_migration_against_the_real_env_files_remote_database_is_refused(self):
        with open(os.path.join(self.repo, '.env'), 'w') as fh:
            fh.write('DATABASE_URL=postgres://app@db.prod.example.com:5432/app\n')
        replies = []

        def script(s, prompt):
            replies.append(s.shell.call('run', {'argv': ['python', 'manage.py', 'migrate']}))
            replies.append(s.shell.call('make_test_login', {}))
            return 'ok'

        # Verdict-only: a machine that records and never executes.
        conv = self._conv(script, machine=RecordingMachine)
        self._start(conv)
        self._wait('done')
        (migrate, m_err), (login, l_err) = replies
        self.assertTrue(m_err and l_err)
        self.assertIn('not on this machine', migrate)
        self.assertIn('will not make a test login', login)
        self.assertEqual(conv.shell.machine.ran, [])


if __name__ == '__main__':
    unittest.main()
