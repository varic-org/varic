"""A container command is judged by what it runs INSIDE the container too (R439 §1-§2), every
spelling of a mount is read (or the command asks), a recreate that throws volumes away is
destructive, and the card names the verb it asks about.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_container_inner -v
"""

import unittest

from setup_core.ask_copy import always_asks, grant_key, permission_question, recommends

ROOT = '/work/app'


def asks(argv):
    return always_asks(argv, root=ROOT)


class InnerCommandTest(unittest.TestCase):
    def test_what_runs_inside_is_judged_like_a_command_on_the_host(self):
        for argv in (
            ['docker', 'compose', 'exec', 'db', 'sh', '-c', 'rm -rf /var/lib/postgresql/data/*'],
            ['docker', 'compose', 'exec', 'db', 'bash', '-c', 'dropdb app'],
            ['docker', 'compose', 'exec', '-T', 'db', 'psql', '-f', 'wipe.sql'],
            ['docker', 'compose', 'exec', 'db', 'psql', '-c', 'DROP TABLE users'],
            ['docker', 'compose', 'exec', 'db', 'dropdb', 'app'],
            ['docker', 'compose', 'exec', 'backend', 'rm', '-rf', '/app'],
            ['docker', 'compose', 'run', '--rm', 'backend', 'sh', '-c', 'x'],
            ['docker', 'exec', '-it', 'app-db-1', 'bash', '-c', 'x'],
            ['docker', 'exec', 'app-db-1', 'redis-cli', 'flushall'],
            ['docker', 'run', '--rm', 'alpine', 'sh', '-c', 'x'],
            ['docker', 'compose', 'exec', 'backend', 'npm', 'install', 'lodash'],
        ):
            with self.subTest(argv=argv):
                self.assertTrue(asks(argv))
                self.assertEqual(grant_key(argv, root=ROOT), ' '.join(argv))

    def test_a_safe_inner_command_stays_under_the_containers_yes(self):
        for argv in (
            ['docker', 'compose', 'exec', 'backend', 'python', 'manage.py', 'migrate'],
            ['docker', 'compose', 'exec', '-T', 'backend', 'npm', 'install'],
            ['docker', 'compose', 'run', '--rm', 'backend', 'python', 'manage.py', 'migrate'],
            ['docker', 'compose', 'exec', 'db', 'psql', '-U', 'app', '-c', 'CREATE DATABASE x'],
            ['docker', 'exec', 'app-db-1', 'pg_isready'],
            ['docker', 'run', '--rm', '-d', 'redis', 'redis-server', '--appendonly', 'yes'],
        ):
            with self.subTest(argv=argv):
                self.assertFalse(asks(argv))
                self.assertEqual(grant_key(argv, root=ROOT), 'containers')

    def test_destroying_inside_a_container_is_never_the_recommended_answer(self):
        for argv in (
            ['docker', 'compose', 'exec', 'db', 'sh', '-c', 'rm -rf /var/lib/postgresql/data/*'],
            ['docker', 'compose', 'exec', 'db', 'bash', '-c', 'dropdb app'],
            ['docker', 'compose', 'up', '-V'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(recommends(argv), 'no')


class MountSpellingTest(unittest.TestCase):
    def test_every_spelling_of_a_host_root_mount_asks(self):
        for argv in (
            ['docker', 'run', '--rm', '-v/:/h', 'alpine', 'find', '/h/Users', '-delete'],
            ['docker', 'run', '-v=/:/h', 'alpine'],
            ['docker', 'run', '--volume=/:/h', 'alpine'],
            ['docker', 'run', '--volume', '/:/h', 'alpine'],
            ['docker', 'run', '--mount', 'type=bind,src=/,dst=/h', 'alpine'],
            ['docker', 'run', '--mount=type=bind,source=/,target=/h', 'alpine'],
            ['docker', 'run', '-itv', '/:/h', 'alpine'],
            ['docker', 'run', '-dv/:/h', 'alpine'],
            ['docker', 'compose', 'run', '-v', '/:/h', 'backend'],
            ['docker', 'run', '--some-new-flag', 'x', 'alpine'],
        ):
            with self.subTest(argv=argv):
                self.assertTrue(asks(argv))

    def test_named_volumes_and_project_paths_are_fine(self):
        for argv in (
            ['docker', 'run', '-dv', 'pgdata:/var/lib/postgresql/data', 'postgres:16'],
            ['docker', 'run', '--mount=type=volume,src=pg,dst=/data', 'postgres:16'],
            ['docker', 'run', '-v./data:/data', 'redis'],
        ):
            with self.subTest(argv=argv):
                self.assertFalse(asks(argv))


class RecreateTest(unittest.TestCase):
    def test_renewing_anonymous_volumes_is_destructive(self):
        for argv in (
            ['docker', 'compose', 'up', '-V'],
            ['docker', 'compose', 'up', '-dV'],
            ['docker', 'compose', 'up', '--renew-anon-volumes'],
            ['docker', 'compose', 'up', '--force-recreate', '--renew-anon-volumes'],
            ['docker-compose', 'up', '-d', '-V'],
        ):
            with self.subTest(argv=argv):
                self.assertTrue(asks(argv))


class CardNamesTheVerbTest(unittest.TestCase):
    def test_the_question_says_what_the_container_command_does(self):
        for argv, want in (
            (
                ['docker', 'compose', 'up', '-d'],
                'Start containers with docker compose on this Mac?',
            ),
            (
                ['docker', 'stop', 'app-db-1'],
                'Stop containers with `docker stop app-db-1` on this Mac?',
            ),
            (['docker', 'kill', 'x'], 'Stop containers with `docker kill x` on this Mac?'),
            (
                ['docker', 'compose', 'stop'],
                'Stop containers with `docker compose stop` on this Mac?',
            ),
            (
                ['docker', 'rm', 'x'],
                'Remove containers with `docker rm x` on this Mac? It deletes data.',
            ),
            (
                ['docker', 'compose', 'exec', 'backend', 'python', 'manage.py', 'migrate'],
                'Run `python manage.py migrate` inside a container on this Mac?',
            ),
            (['docker', 'compose', 'build'], 'Build images with docker compose on this Mac?'),
            (['docker', 'pull', 'postgres:16'], 'Pull images with docker on this Mac?'),
        ):
            with self.subTest(argv=argv):
                self.assertEqual(permission_question(argv), want)
        self.assertNotIn('Start', permission_question(['docker', 'stop', 'x']))


if __name__ == '__main__':
    unittest.main()
