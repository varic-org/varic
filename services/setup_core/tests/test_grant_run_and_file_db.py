"""`docker run` joins the `containers` kind when it cannot reach past its container, and a file
database never blocks migrations, seeds or a test login (R439 §2, §7).

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_grant_run_and_file_db -v
"""

import os
import shutil
import tempfile
import unittest

from setup_core.ask_copy import always_asks, grant_key
from setup_core.dbdetect import detect, refusal

ROOT = '/work/app'
MIGRATE = ['python', 'manage.py', 'migrate']


class DockerRunTest(unittest.TestCase):
    def test_a_contained_run_is_a_container_start(self):
        for argv in (
            [
                'docker',
                'run',
                '-d',
                '--rm',
                '--name',
                'db',
                '-p',
                '5432:5432',
                '-e',
                'POSTGRES_PASSWORD=pw',
                'postgres:16',
            ],
            ['docker', 'run', '-v', 'pgdata:/var/lib/postgresql/data', 'postgres:16'],
            ['docker', 'run', '-v', './data:/data', 'redis'],
            ['docker', 'run', '--mount', 'type=volume,source=pg,target=/data', 'postgres'],
            ['podman', 'run', '-d', 'redis'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(grant_key(argv, root=ROOT), 'containers')
                self.assertFalse(always_asks(argv, root=ROOT))

    def test_a_run_that_reaches_past_its_container_always_asks(self):
        for argv in (
            ['docker', 'run', '--privileged', 'alpine'],
            ['docker', 'run', '--pid', 'host', 'alpine'],
            ['docker', 'run', '--network=host', 'alpine'],
            ['docker', 'run', '--net', 'host', 'alpine'],
            ['docker', 'run', '--ipc=host', 'alpine'],
            ['docker', 'run', '--uts', 'host', 'alpine'],
            ['docker', 'run', '--cap-add', 'SYS_ADMIN', 'alpine'],
            ['docker', 'run', '--device', '/dev/sda', 'alpine'],
            ['docker', 'run', '-v', '/:/host', 'alpine'],
            ['docker', 'run', '-v', '/Users/me:/home', 'alpine'],
            ['docker', 'run', '-v', '~/.ssh:/root/.ssh', 'alpine'],
            ['docker', 'run', '--volume=/etc:/etc', 'alpine'],
            ['docker', 'run', '-v', '/var/run/docker.sock:/var/run/docker.sock', 'alpine'],
            ['docker', 'run', '--mount', 'type=bind,source=/,target=/host', 'alpine'],
        ):
            with self.subTest(argv=argv):
                self.assertTrue(always_asks(argv, root=ROOT))
                self.assertEqual(grant_key(argv, root=ROOT), ' '.join(argv))


class FileDatabaseTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def put(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as fh:
            fh.write(text)

    def test_no_database_detected_does_not_block_a_framework_migration(self):
        self.assertIsNone(detect(self.root))
        self.assertEqual(refusal(MIGRATE, None), '')

    def test_sqlite_in_every_spelling_is_local(self):
        for rel, text in (
            (
                'app/settings.py',
                "DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3'}}",
            ),
            (
                'config/database.yml',
                'development:\n  adapter: sqlite3\n  database: db/dev.sqlite3\n',
            ),
            ('.env', 'DATABASE_URL=file:./dev.db\n'),
            ('.env', 'DATABASE_URL=sqlite:///db.sqlite3\n'),
        ):
            with self.subTest(text=text):
                shutil.rmtree(self.root)
                os.makedirs(self.root)
                self.put(rel, text)
                facts = detect(self.root)
                self.assertTrue(facts['local'], facts)
                self.assertEqual(refusal(MIGRATE, facts), '')

    def test_prisma_file_url_is_local(self):
        self.put(
            'prisma/schema.prisma',
            'datasource db {\n  provider = "sqlite"\n  url = "file:./dev.db"\n}\n',
        )
        self.assertTrue(detect(self.root)['local'])

    def test_a_database_url_varic_cannot_read_is_refused(self):
        self.put('.env', 'DATABASE_URL=${SECRET_DB}\n')
        facts = detect(self.root)
        self.assertFalse(facts['local'])
        self.assertIn('varic will not run this', refusal(MIGRATE, facts))

    def test_a_remote_network_database_is_still_refused(self):
        self.put('.env', 'DATABASE_URL=postgres://app@db.prod.example.com/app\n')
        self.assertIn('not on this machine', refusal(MIGRATE, detect(self.root)))


if __name__ == '__main__':
    unittest.main()
