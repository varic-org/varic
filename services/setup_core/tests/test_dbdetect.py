"""The database a project expects, read from the repository (R439 §7): engine, where, name,
how it migrates and seeds -- and whether it is local, which decides whether any of that runs.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_dbdetect -v
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

from setup_core.dbdetect import detect, facts_block, is_local

COMPOSE = """\
services:
  db:
    image: postgres:16-alpine
    environment:
      POSTGRES_DB: shop
      POSTGRES_USER: shop
      POSTGRES_PASSWORD: shop
    ports:
      - "5432:5432"
  backend:
    build: ./backend
    command: python manage.py runserver 0.0.0.0:8000
    depends_on: [db]
  frontend:
    build: ./frontend
volumes:
  pgdata:
"""

SETTINGS = """\
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.environ.get('POSTGRES_DB', 'shop'),
        'HOST': 'db',
    }
}
"""


class _Repo:
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def put(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as fh:
            fh.write(text)


class DetectTest(_Repo, unittest.TestCase):
    def test_the_owners_django_compose_project(self):
        self.put('docker-compose.yml', COMPOSE)
        self.put('backend/manage.py', '')
        self.put('backend/shop/settings.py', SETTINGS)
        self.put('backend/shop/management/commands/seed.py', '')
        f = detect(self.root)
        self.assertEqual(f['engine'], 'postgres')
        self.assertEqual(
            (f['host'], f['port'], f['name'], f['user']), ('localhost', 5432, 'shop', 'shop')
        )
        self.assertEqual(f['service'], 'db')
        self.assertTrue(f['local'])
        self.assertEqual(f['migrate'], [['python', 'backend/manage.py', 'migrate']])
        self.assertEqual(f['seed'], [['python', 'backend/manage.py', 'seed']])
        self.assertIn('docker-compose.yml', f['source'])

    def test_a_dotenv_url_names_everything_but_the_password(self):
        self.put('.env.example', 'DATABASE_URL=postgresql://app:hunter22@localhost:5433/appdb\n')
        self.put('prisma/schema.prisma', 'datasource db {\n  provider = "postgresql"\n}\n')
        self.put('package.json', '{"prisma": {"seed": "tsx prisma/seed.ts"}, "scripts": {}}')
        f = detect(self.root)
        self.assertEqual((f['port'], f['name'], f['user']), (5433, 'appdb', 'app'))
        self.assertEqual(f['migrate'], [['npx', 'prisma', 'migrate', 'deploy']])
        self.assertEqual(f['seed'], [['npx', 'prisma', 'db', 'seed']])
        self.assertNotIn('hunter22', repr(f) + facts_block(f))

    def test_a_remote_database_is_not_local_and_the_agent_is_told_not_to_touch_it(self):
        self.put('.env.example', 'DATABASE_URL=postgres://app@db.prod.example.com:5432/app\n')
        f = detect(self.root)
        self.assertFalse(f['local'])
        block = facts_block(f)
        self.assertIn('is NOT this machine', block)
        self.assertIn('Do not', block)
        self.assertNotIn('Make the database work', block)

    def test_rails_database_yml(self):
        self.put(
            'config/database.yml',
            'development:\n  adapter: postgresql\n  database: blog_development\n',
        )
        self.put('bin/rails', '')
        f = detect(self.root)
        self.assertEqual((f['engine'], f['name']), ('postgres', 'blog_development'))
        self.assertEqual(f['migrate'], [['bin/rails', 'db:prepare']])

    def test_no_database_is_none(self):
        self.put('package.json', '{"scripts": {"dev": "vite"}}')
        self.assertIsNone(detect(self.root))

    def test_the_local_block_says_the_ladder(self):
        self.put('docker-compose.yml', COMPOSE)
        block = facts_block(detect(self.root))
        self.assertIn('bring it up', block)
        self.assertIn('create the database and its user if they are missing', block)
        self.assertIn('run the migrations, then the seed', block)


class RealTargetTest(_Repo, unittest.TestCase):
    def test_the_real_env_file_outranks_the_example(self):
        self.put('.env.example', 'DATABASE_URL=postgres://app@localhost/app\n')
        self.put('.env', 'DATABASE_URL=postgres://app@db.prod.example.com/app\n')
        self.assertFalse(detect(self.root)['local'])

    def test_the_project_environment_outranks_the_files(self):
        self.put('.env.example', 'DATABASE_URL=postgres://app@localhost/app\n')
        f = detect(self.root, {'DATABASE_URL': 'postgres://u:pw@rds.amazonaws.com/app'})
        self.assertFalse(f['local'])
        self.assertIn('the project environment', f['source'])

    def test_django_with_no_host_is_the_local_socket(self):
        self.put(
            'app/settings.py',
            "DATABASES = {'default': {'ENGINE': 'django.db.backends.postgresql', 'NAME': 'x'}}",
        )
        self.assertTrue(detect(self.root)['local'])


class IsLocalTest(unittest.TestCase):
    def test_hosts(self):
        for host in ('localhost', '127.0.0.1', '::1', '/var/run/postgresql', 'db'):
            with self.subTest(host=host):
                self.assertTrue(is_local(host, services=['db']))
        # Unknown is remote; 0.0.0.0 and host.docker.internal reach the owner's own database.
        for host in (
            'db.prod.example.com',
            '10.0.0.5',
            'db',
            '',
            '0.0.0.0',
            'host.docker.internal',
        ):
            with self.subTest(host=host):
                self.assertFalse(is_local(host))


if __name__ == '__main__':
    unittest.main()
