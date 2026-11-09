"""Data resets and file destruction always ask and are never recommended, on the host and
inside a container -- including behind a package script or a Makefile target that runs them
(R439, round 3). A migrate/seed behind a script is refused against a remote database like the
direct form; the card says the real danger.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_resets -v
"""

import json
import os
import shutil
import tempfile
import unittest

from setup_core.ask_copy import always_asks, grant_key, permission_question, recommends
from setup_core.classify import classify
from setup_core.dbdetect import refusal

REMOTE = {'engine': 'postgres', 'host': 'db.prod.example.com', 'local': False}

RESETS = (
    ['python', 'manage.py', 'migrate', 'orders', 'zero'],
    ['python', 'manage.py', 'flush', '--noinput'],
    ['python', 'manage.py', 'reset_db'],
    ['npx', 'prisma', 'migrate', 'reset', '--force'],
    ['npx', 'prisma', 'db', 'push', '--force-reset'],
    ['npx', 'prisma', 'db', 'push', '--accept-data-loss'],
    ['bin/rails', 'db:drop'],
    ['bin/rails', 'db:reset'],
    ['rails', 'db:schema:load'],
    ['rake', 'db:drop'],
    ['bundle', 'exec', 'rake', 'db:reset'],
    ['npx', 'knex', 'migrate:rollback', '--all'],
    ['npx', 'sequelize', 'db:drop'],
    ['npx', 'sequelize-cli', 'db:migrate:undo:all'],
    ['npx', 'typeorm', 'schema:drop'],
)
FILES = (
    ['find', '.', '-name', '*.pyc', '-delete'],
    ['find', '/data', '-exec', 'rm', '{}', ';'],
    ['shred', '-u', 'db.sqlite3'],
    ['truncate', '-s', '0', 'db.sqlite3'],
    ['dd', 'if=/dev/zero', 'of=/dev/disk2'],
    ['chmod', '-R', '000', '/'],
    ['chown', '-R', 'nobody', '/var/lib/postgresql'],
    ['mv', '/var/lib/postgresql/data', '/tmp/x'],
)


class ResetTest(unittest.TestCase):
    def test_every_reset_always_asks_and_is_recommended_no_on_the_host_and_inside(self):
        for argv in RESETS + FILES:
            for wrapped in (argv, ['docker', 'compose', 'exec', 'backend', *argv]):
                with self.subTest(argv=wrapped):
                    self.assertTrue(always_asks(wrapped, root='/work/app'))
                    self.assertEqual(recommends(wrapped), 'no')
                    self.assertEqual(grant_key(wrapped, root='/work/app'), ' '.join(wrapped))

    def test_an_ordinary_migrate_is_not_a_reset(self):
        self.assertFalse(always_asks(['python', 'manage.py', 'migrate'], root='/work/app'))
        self.assertFalse(always_asks(['find', '.', '-name', '*.py'], root='/work/app'))


class ProjectScriptTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        with open(os.path.join(self.root, 'package.json'), 'w') as fh:
            json.dump(
                {
                    'scripts': {
                        'db:fresh': 'prisma migrate reset --force',
                        'setup': 'prisma migrate deploy',
                        'dev': 'vite',
                    }
                },
                fh,
            )
        with open(os.path.join(self.root, 'Makefile'), 'w') as fh:
            fh.write(
                '.PHONY: bootstrap nuke\nbootstrap:\n\tpython manage.py migrate\n'
                'nuke:\n\tpython manage.py flush --noinput\n'
            )

    def test_a_script_or_target_that_resets_always_asks(self):
        for argv in (
            ['npm', 'run', 'db:fresh'],
            ['yarn', 'db:fresh'],
            ['pnpm', 'db:fresh'],
            ['make', 'nuke'],
        ):
            with self.subTest(argv=argv):
                self.assertTrue(always_asks(argv, root=self.root))
                self.assertEqual(recommends(argv, root=self.root), 'no')
        self.assertFalse(always_asks(['npm', 'run', 'dev'], root=self.root))

    def test_a_script_or_target_that_migrates_is_refused_on_a_remote_database(self):
        for argv in (['npm', 'run', 'setup'], ['make', 'bootstrap']):
            with self.subTest(argv=argv):
                self.assertIn('not on this machine', refusal(argv, REMOTE, root=self.root))
        self.assertEqual(refusal(['npm', 'run', 'dev'], REMOTE, root=self.root), '')


class DangerCopyTest(unittest.TestCase):
    def test_recreating_says_it_throws_volumes_away(self):
        self.assertEqual(
            permission_question(['docker', 'compose', 'up', '-V']),
            'Recreate containers and throw away their anonymous volumes with docker compose on '
            'this Mac? It deletes data.',
        )

    def test_a_host_mount_is_named(self):
        self.assertEqual(
            permission_question(['docker', 'run', '-v', '/:/h', 'alpine']),
            'Give a container your Mac’s `/` — it can read and change everything there. Start it '
            'with docker on this Mac?',
        )

    def test_stop_is_never_called_starting(self):
        _, why = classify(['docker', 'stop', 'app-db-1'], repo_root='/r')
        self.assertNotIn('starts containers', why)
        self.assertIn('stop', why)


if __name__ == '__main__':
    unittest.main()
