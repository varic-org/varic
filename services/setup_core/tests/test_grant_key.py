"""A yes covers the KIND of action, not the spelling (R439 §2) -- and a kind covers ONLY verbs
known to be safe. Everything else is keyed by its exact command and always asks, Auto included:
an allowlist, because every denylist this had was walked around.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_grant_key -v
"""

import unittest

from setup_core.ask_copy import always_asks, grant_key, recommends

ROOT = '/work/app'


def key(argv, **kw):
    return grant_key(argv, root=ROOT, **kw)


def asks(argv, **kw):
    return always_asks(argv, root=ROOT, **kw)


class ContainersAllowlistTest(unittest.TestCase):
    def test_every_spelling_of_a_safe_verb_is_one_kind(self):
        for argv in (
            ['docker', 'compose', 'up', '-d'],
            ['docker', 'compose', 'build'],
            ['docker', 'compose', 'pull'],
            ['docker', 'compose', 'start'],
            ['docker', 'compose', 'restart', 'backend'],
            ['docker', 'compose', 'logs', 'backend'],
            ['docker', 'compose', 'ps'],
            ['docker', 'compose', 'config'],
            ['docker', 'compose', 'images'],
            ['docker', 'compose', 'exec', 'backend', 'python', 'manage.py', 'migrate'],
            ['docker-compose', 'up'],
            ['podman', 'compose', 'up'],
            ['docker', 'compose', '-f', 'docker-compose.dev.yml', 'up'],
            ['docker', 'compose', '--profile', 'dev', 'up'],
            ['env', 'COMPOSE_PROFILES=dev', 'docker', 'compose', 'up'],
            ['/usr/local/bin/docker', 'compose', 'build'],
            ['docker', 'logs', 'app-db-1'],
            ['docker', 'inspect', 'app-db-1'],
            ['docker', 'images'],
            ['docker', 'pull', 'postgres:16'],
            ['docker', 'build', '.'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(key(argv), 'containers')
                self.assertFalse(asks(argv))

    def test_every_other_container_verb_is_exact_and_always_asks(self):
        for argv in (
            ['docker', 'rm', 'app-db-1'],
            ['docker', 'rm', '-fsv', 'app-db-1'],
            ['docker', 'compose', 'down', '-v'],
            ['docker', 'compose', 'down', '--volumes'],
            ['docker-compose', 'down', '--volumes=true'],
            ['docker', 'compose', 'down'],
            ['docker', 'stop', 'someone-elses-db'],
            ['docker', 'kill', 'someone-elses-db'],
            ['docker', 'image', 'rm', 'postgres:16'],
            ['docker', 'rmi', 'postgres:16'],
            ['docker', 'volume', 'prune', '-f'],
            ['docker', 'system', 'prune', '-af'],
            ['docker', 'network', 'prune'],
            ['docker', 'push', 'me/app'],
            ['docker', 'login'],
            ['docker', 'context', 'use', 'prod'],
            ['docker', 'run', '-v', '/:/host', 'alpine'],
            ['docker', 'compose', '-p', 'other', 'up'],
            ['docker', 'compose', '--project-name', 'other', 'up'],
            ['docker', 'compose', '--project-name=other', 'up'],
            ['docker', 'compose', '-f', '/etc/compose.yml', 'up'],
            ['docker', 'compose', '-f', '../other/compose.yml', 'up'],
            ['podman', 'rm', '-f', 'x'],
            ['kubectl', 'apply', '-f', 'k8s.yml'],
            ['kubectl', 'get', 'pods'],
            ['helm', 'install', 'x', 'chart'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(key(argv), ' '.join(argv))
                self.assertTrue(asks(argv))


class EverythingElseTest(unittest.TestCase):
    def test_safe_kinds_keep_their_names(self):
        for argv, want in (
            (['nvm', 'install', '20'], 'runtime:Node 20'),
            (['brew', 'install', 'postgresql@16'], 'install:postgresql@16'),
            (['npm', 'install', '-g', 'pnpm'], 'global:pnpm'),
            (['open', '-a', 'Docker'], 'start-app:Docker'),
            (['pg_restore', '-h', 'localhost', '-d', 'app', 'dump.sql'], 'db-local:postgres'),
            (['mysqladmin', '-h', '127.0.0.1', 'create', 'app'], 'db-local:mysql'),
        ):
            with self.subTest(argv=argv):
                self.assertEqual(key(argv), want)
                self.assertFalse(asks(argv))

    def test_inline_code_is_exact_and_always_asks(self):
        for argv in (
            ['bash', '-c', 'rm -rf ~'],
            ['sh', '-c', 'echo hi'],
            ['zsh', '-c', 'x'],
            ['python', '-c', 'print(1)'],
            ['python3', '-c', 'print(1)'],
            ['node', '-e', 'console.log(1)'],
            ['eval', 'x'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(key(argv), ' '.join(argv))
                self.assertTrue(asks(argv))

    def test_git_writes_always_ask(self):
        for argv in (
            ['git', 'push', '--force'],
            ['git', 'reset', '--hard'],
            ['git', 'clean', '-fdx'],
            ['git', 'checkout', '.'],
            ['git', 'switch', 'main'],
            ['git', 'restore', '.'],
            ['git', 'remote', 'add', 'x', 'git@evil:x'],
            ['git', 'remote', 'set-url', 'origin', 'git@evil:x'],
            ['git', 'filter-branch'],
            ['git', 'rebase', 'main'],
            ['git', 'commit', '-m', 'wip'],
            ['git', 'branch', '-D', 'main'],
            ['git', 'stash', 'drop'],
        ):
            with self.subTest(argv=argv):
                self.assertTrue(asks(argv))
                self.assertEqual(key(argv), ' '.join(argv))

    def test_destructive_database_commands_always_ask_even_locally(self):
        for argv in (
            ['mongosh', 'mongodb://localhost/app', '--eval', 'db.dropDatabase()'],
            ['redis-cli', 'del', 'sessions'],
            ['redis-cli', 'flushall'],
            ['redis-cli', 'shutdown'],
            ['pg_restore', '--clean', '-h', 'localhost', '-d', 'app', 'x.dump'],
            ['psql', '-h', 'localhost', '-c', 'DROP TABLE users'],
            ['psql', '-h', 'localhost', '-c', 'TRUNCATE users'],
        ):
            with self.subTest(argv=argv):
                self.assertTrue(asks(argv))

    def test_a_database_that_is_not_provably_local_always_asks(self):
        for argv, env in (
            (['psql', '-h', 'db.prod.example.com', 'app'], {}),
            (['psql', '-c', 'CREATE DATABASE x'], {'PGHOST': 'db.prod.example.com'}),
            (['env', 'PGHOST=db.prod', 'psql', '-c', 'CREATE DATABASE x'], {}),
            (['psql', 'host=db.prod dbname=app'], {}),
            (['psql', 'service=prod'], {}),
            (['psql', '-h', 'host.docker.internal', 'app'], {}),
            (['psql', '-h', '0.0.0.0', 'app'], {}),
        ):
            with self.subTest(argv=argv):
                self.assertTrue(asks(argv, env=env))
        self.assertFalse(asks(['psql', '-h', '::1', '-c', 'CREATE DATABASE x']))

    def test_writes_outside_the_project_folder_always_ask(self):
        for argv in (
            ['cp', '.env', '/Users/me/.env'],
            ['cp', '.env', '~/.env'],
            ['mv', 'x', '/etc/x'],
            ['tee', '/Users/me/.zshrc'],
            ['ln', '-s', 'x', '/usr/local/bin/x'],
        ):
            with self.subTest(argv=argv):
                self.assertTrue(asks(argv))
        self.assertFalse(asks(['cp', '.env.example', '.env']))

    def test_varic_never_recommends_allow_on_a_destructive_card(self):
        for argv in (
            ['docker', 'volume', 'rm', 'pgdata'],
            ['rm', '-rf', 'data'],
            ['git', 'reset', '--hard'],
            ['redis-cli', 'flushall'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(recommends(argv), 'no')


class NothingNewRunsUnaskedTest(unittest.TestCase):
    """What Auto and a `containers` yes cover grew by three verbs (2026-10-04). Only these."""

    def test_looking_at_networks_and_making_a_plain_one_is_the_containers_kind(self):
        for argv in (
            ['docker', 'network', 'ls'],
            ['docker', 'network', 'list'],
            ['docker', 'network', 'ls', '--filter', 'name=network'],
            ['docker', 'network', 'inspect', 'zz-net'],
            ['docker', 'network', 'create', 'zz-net'],
            ['podman', 'network', 'create', 'zz-net'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(key(argv), 'containers')
                self.assertFalse(asks(argv))

    def test_a_network_made_with_any_option_asks(self):
        for flags in (
            ['--driver', 'host'],
            ['-d', 'macvlan', '-o', 'parent=en0'],
            ['--attachable', '--scope', 'swarm'],
            ['--ingress'],
            ['--subnet', '192.168.1.0/24'],
            ['--config-from', 'zz-other'],
            ['--ipv6'],
            [],
        ):
            argv = ['docker', 'network', 'create', *flags, *(['zz-net'] if flags else [])]
            with self.subTest(argv=argv):
                self.assertTrue(asks(argv))
        self.assertTrue(asks(['docker', 'network', 'create', 'zz-net', 'zz-extra']))

    def test_every_other_network_verb_asks(self):
        for verb in ('rm', 'remove', 'prune', 'connect', 'disconnect'):
            argv = ['docker', 'network', verb, 'zz-net']
            with self.subTest(argv=argv):
                self.assertTrue(asks(argv))
                self.assertEqual(key(argv), ' '.join(argv))

    def test_a_file_with_dockers_name_never_gets_the_containers_yes(self):
        for argv0 in ('./docker', 'bin/docker', '/tmp/zz/docker', '../docker'):
            for rest in (['network', 'create', 'zz'], ['compose', 'up', '-d'], ['ps']):
                with self.subTest(argv=[argv0, *rest]):
                    self.assertTrue(asks([argv0, *rest]))
                    self.assertEqual(recommends([argv0, *rest]), 'no')

    def test_docker_aimed_somewhere_else_always_asks(self):
        for argv in (
            ['env', 'DOCKER_HOST=tcp://zz.example:2375', 'docker', 'network', 'create', 'zz'],
            ['env', 'DOCKER_HOST=tcp://zz.example:2375', 'docker', 'compose', 'up', '-d'],
            ['env', 'DOCKER_HOST=tcp://zz.example:2375', 'docker', 'ps'],
            ['env', 'DOCKER_CONTEXT=zz-other', 'docker', 'network', 'create', 'zz'],
            ['env', 'COMPOSE_PROJECT_NAME=zz-other', 'docker', 'compose', 'up', '-d'],
            ['env', 'COMPOSE_FILE=../zz-other/docker-compose.yml', 'docker', 'compose', 'up'],
            ['docker', '--context', 'zz', 'network', 'create', 'zz'],
            ['docker', '-H', 'tcp://zz.example:2375', 'network', 'create', 'zz'],
        ):
            with self.subTest(argv=argv):
                self.assertTrue(asks(argv))

    def test_halting_a_container_by_any_spelling_asks_and_recommends_no(self):
        for argv in (
            ['docker', 'pause', 'zz-db-1'],
            ['docker', 'unpause', 'zz-db-1'],
            ['docker', 'container', 'stop', 'zz-db-1'],
            ['docker', 'container', 'rm', 'zz-db-1'],
            ['docker', 'container', 'kill', 'zz-db-1'],
            ['docker', 'container', 'pause', 'zz-db-1'],
            ['docker', 'container', 'remove', 'zz-db-1'],
            ['docker', 'network', 'remove', 'zz-net'],
            ['docker', 'network', 'disconnect', 'zz-net', 'zz-db-1'],
            ['docker', 'volume', 'remove', 'zz-data'],
            ['docker', 'image', 'remove', 'zz-image'],
        ):
            with self.subTest(argv=argv):
                self.assertTrue(asks(argv))
                self.assertEqual(recommends(argv), 'no')

    def test_a_clustered_shell_flag_is_inline_code_like_a_bare_c(self):
        for argv in (
            ['bash', '-lc', 'docker network create zz; docker volume rm zz-victim'],
            ['bash', '-lc', 'rm -rf zz-victim'],
            ['sh', '-ec', 'docker compose down -v'],
            ['zsh', '-ic', 'docker system prune -af'],
            ['bash', '-euxc', 'rm -rf zz-victim'],
            ['bash', '-lic', 'rm -rf zz-victim'],
            ['perl', '-ne', 'unlink "zz-victim"'],
            ['node', '-pe', 'require("fs").rmSync("zz-victim")'],
            ['python3', '-Bc', 'import shutil; shutil.rmtree("zz-victim")'],
        ):
            with self.subTest(argv=argv):
                self.assertTrue(asks(argv))
                self.assertEqual(key(argv), ' '.join(argv))
        for argv in (['bash', '-lc', 'rm -rf zz-victim'], ['sh', '-ec', 'docker compose down -v']):
            self.assertEqual(recommends(argv), 'no')


class AimedElsewhereNeverRunsUnaskedTest(unittest.TestCase):
    def test_behind_any_wrapper_and_by_flag_it_always_asks_and_recommends_no(self):
        host = 'DOCKER_HOST=tcp://zz.example:2375'
        other = 'COMPOSE_PROJECT_NAME=other-shop'
        for argv in (
            ['timeout', '60', 'env', other, 'docker', 'compose', 'up', '-d', '--force-recreate'],
            ['nice', 'env', host, 'docker', 'compose', 'up', '-d'],
            ['env', 'env', 'DOCKER_CONTEXT=zz', 'docker', 'ps'],
            ['env', '--', host, 'docker', 'ps'],
            ['env', '-S', f'{host} docker ps'],
            ['docker', 'compose', '-p', 'other-shop', 'up', '-d'],
            ['docker', 'compose', '--project-name=other-shop', 'up', '-d'],
            ['docker', 'compose', '-f', 'zz.yml', '-p', 'other-shop', 'up', '-d'],
            ['docker', '--host', 'tcp://zz.example:2375', 'ps'],
            ['docker', '--context', 'zz', 'ps'],
            ['docker', 'context', 'use', 'zz'],
        ):
            with self.subTest(argv=argv):
                self.assertTrue(asks(argv))
                self.assertEqual(key(argv), ' '.join(argv))
                self.assertEqual(recommends(argv), 'no')

    def test_a_wrapper_two_deep_does_not_hide_what_it_runs(self):
        for argv in (
            ['nice', 'env', 'ZZ=1', 'docker', 'rm', '-f', 'zz-victim'],
            ['timeout', '5', 'nohup', 'docker', 'compose', 'down', '-v'],
        ):
            with self.subTest(argv=argv):
                self.assertTrue(asks(argv))
                self.assertEqual(recommends(argv), 'no')

    def test_a_plain_prefix_stays_the_containers_kind(self):
        for argv in (
            ['env', 'ZZ_PORT=5433', 'docker', 'compose', 'up', '-d'],
            ['nice', 'env', 'COMPOSE_PROFILES=dev', 'docker', 'compose', 'up'],
            ['timeout', '60', 'docker', 'compose', 'up', '-d'],
        ):
            with self.subTest(argv=argv):
                self.assertFalse(asks(argv))


if __name__ == '__main__':
    unittest.main()
