"""The classifier against the ways round it a bughunt found (2026-09-28): a wrapper hiding the
command it runs, and an internal address spelled any way but the obvious one.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_classify_2 -v
"""

from __future__ import annotations

import unittest
from unittest import mock

from setup_core import netguard
from setup_core.classify import classify
from setup_core.vocab import ASK, RUN, STOP


class WrappedCommandTest(unittest.TestCase):
    """A wrapper runs the command after it, so the command after it is what is classified."""

    LAPTOP = [
        ['env', 'sudo', 'id'],
        ['xargs', 'sudo', 'id'],
        ['env', 'FOO=1', 'brew', 'install', 'x'],
        ['env', 'git', 'push', '--force'],
        ['env', 'rm', '-rf', '.git'],
        ['env', 'docker', 'run', 'x'],
        ['env', 'node', '-e', 'x'],
        ['nice', '-n', '10', 'brew', 'install', 'x'],
        ['nohup', 'docker', 'run', 'x'],
        ['timeout', '30', 'git', 'push'],
        ['timeout', '-s', 'KILL', '30', 'git', 'push'],
        ['command', 'brew', 'install', 'x'],
        ['exec', 'brew', 'install', 'x'],
        ['time', 'git', 'push'],
        ['stdbuf', '-oL', 'git', 'push'],
        ['ionice', '-c', '3', 'git', 'push'],
        ['env', '-S', 'git push'],
        ['env', 'nice', 'timeout', '5', 'git', 'push'],
        ['find', '.', '-exec', 'git', 'push', ';'],
        ['find', '.', '-execdir', 'brew', 'install', 'x', '+'],
    ]

    def test_the_wrapped_command_decides_on_a_laptop(self):
        for argv in self.LAPTOP:
            with self.subTest(argv=argv):
                self.assertNotEqual(classify(argv, repo_root='/repo')[0], RUN)

    def test_privilege_behind_a_wrapper_is_still_stop(self):
        for argv in (
            ['env', 'sudo', 'id'],
            ['xargs', 'sudo', 'id'],
            ['find', '.', '-exec', 'sudo', 'id', ';'],
            ['nohup', 'env', 'X=1', 'su', '-'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(classify(argv, repo_root='/repo')[0], STOP)
                self.assertEqual(
                    classify(argv, repo_root='/repo', disposable=True, guarded=True)[0], STOP
                )

    def test_a_harmless_wrapped_command_still_runs(self):
        for argv in (
            ['env', 'NODE_ENV=development', 'npm', 'run', 'dev'],
            ['timeout', '10', 'curl', 'http://localhost:3000/'],
            ['nice', 'pnpm', 'install'],
            ['find', '.', '-name', '*.py'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(classify(argv, repo_root='/repo')[0], RUN)

    def test_a_wrapped_internal_address_asks_in_the_cage(self):
        verdict, _ = classify(
            ['env', 'curl', 'http://10.0.0.5/'], repo_root='/repo', disposable=True, guarded=True
        )
        self.assertEqual(verdict, ASK)


class CageAddressFormTest(unittest.TestCase):
    """Every spelling a URL parser accepts for an internal address is that address."""

    def test_other_spellings_of_a_private_address_ask(self):
        for url in (
            'http://0x0a.0.0.5/',
            'http://012.0.0.5/',
            'http://10.5/',
            'http://167772165/',
            'http://[::ffff:10.0.0.5]/',
            'http://10.0.0.5.nip.io/',
            'http://10-0-0-5.sslip.io/',
        ):
            with self.subTest(url=url):
                self.assertEqual(classify(['curl', url], disposable=True, guarded=True)[0], ASK)

    def test_every_spelling_of_the_metadata_service_is_stop(self):
        for url in (
            'http://169.254.169.254/',
            'http://0251.0376.0251.0376/',
            'http://0xA9.0xFE.0xA9.0xFE/',
            'http://169.254.43518/',
            'http://2852039166/',
            'http://0xa9fea9fe/',
            'http://[::ffff:169.254.169.254]/',
            'http://169.254.169.254.nip.io/',
            'http://169-254-169-254.sslip.io/latest',
            'http://metadata.google.internal/',
        ):
            with self.subTest(url=url):
                verdict, reason = classify(['curl', url], disposable=True, guarded=True)
                self.assertEqual(verdict, STOP)
                self.assertIn('credentials', reason)

    def test_an_address_inside_inline_code_is_read(self):
        for argv in (
            ['node', '-e', "fetch('http://169.254.169.254/latest')"],
            ['python3', '-c', 'import urllib.request as u; u.urlopen("http://10.0.0.5/")'],
        ):
            with self.subTest(argv=argv):
                self.assertNotEqual(classify(argv, disposable=True, guarded=True)[0], RUN)

    def test_a_hostname_that_resolves_inside_asks(self):
        with mock.patch.object(netguard, 'resolve', return_value=['10.1.2.3']):
            self.assertEqual(
                classify(['curl', 'https://sneaky.example/x'], disposable=True, guarded=True)[0],
                ASK,
            )
        with mock.patch.object(netguard, 'resolve', return_value=['169.254.169.254']):
            self.assertEqual(
                classify(['curl', 'https://sneaky.example/x'], disposable=True, guarded=True)[0],
                STOP,
            )
        with mock.patch.object(netguard, 'resolve', return_value=['93.184.216.34']):
            self.assertEqual(
                classify(['curl', 'https://example.com/x'], disposable=True, guarded=True)[0], RUN
            )

    def test_public_hosts_and_version_strings_still_run(self):
        with mock.patch.object(netguard, 'resolve', return_value=[]):
            for argv in (
                ['curl', 'https://registry.npmjs.org/'],
                ['pnpm', 'dlx', 'react@18.2'],
                ['node', 'server.js', '--port', '3000'],
                ['node', 'build.js', '--target', '10.1'],
            ):
                with self.subTest(argv=argv):
                    self.assertEqual(classify(argv, disposable=True, guarded=True)[0], RUN)


class UnguardedCageTest(unittest.TestCase):
    """A cage with no egress guard around it (a podman box, a box not yet upgraded, a guard
    that failed to start) sits on the box's own network. It still runs installs -- it is still
    thrown away -- but a network client and a program handed over as a string are asked about,
    the way a laptop asks, instead of run."""

    def test_network_clients_and_inline_code_ask_without_the_guard(self):
        with mock.patch.object(netguard, 'resolve', return_value=['93.184.216.34']):
            for argv in (
                ['curl', 'https://example.com/x'],
                ['wget', 'https://example.com/x'],
                ['nc', 'example.com', '80'],
                ['node', '-e', 'fetch("https://example.com")'],
                ['python3', '-c', 'print(1)'],
                ['sh', '-c', 'echo hi'],
                ['env', 'curl', 'https://example.com/x'],
            ):
                with self.subTest(argv=argv):
                    verdict, reason = classify(argv, repo_root='/repo', disposable=True)
                    self.assertEqual(verdict, ASK)
                    self.assertIn('no egress guard', reason)
                    self.assertEqual(
                        classify(argv, repo_root='/repo', disposable=True, guarded=True)[0], RUN
                    )

    def test_installs_still_run_without_the_guard(self):
        for argv in (['npm', 'install', '-g', 'pnpm'], ['pnpm', 'install'], ['npm', 'run', 'dev']):
            with self.subTest(argv=argv):
                self.assertEqual(classify(argv, repo_root='/repo', disposable=True)[0], RUN)

    def test_the_metadata_service_is_still_stop(self):
        self.assertEqual(classify(['curl', 'http://169.254.169.254/'], disposable=True)[0], STOP)


class DependencyChangeTest(unittest.TestCase):
    """Setup installs what the lockfile pins. A command that edits the project's declared
    dependencies -- found live: `npm install @clerk/nextjs@latest` to get past an error the
    unlocked install itself caused -- asks, on BOTH planes."""

    CHANGES = [
        ['npm', 'install', '@clerk/nextjs@latest'],
        ['npm', 'install', '@clerk/nextjs@6', '--save'],
        ['npm', 'i', 'left-pad'],
        ['npm', 'update'],
        ['npm', 'uninstall', 'x'],
        ['pnpm', 'add', 'x'],
        ['pnpm', 'up', '--latest'],
        ['pnpm', '--filter', 'web', 'add', 'x'],
        ['yarn', 'add', 'x'],
        ['yarn', 'upgrade'],
        ['bun', 'add', 'x'],
        ['poetry', 'add', 'requests'],
        ['uv', 'add', 'requests'],
        ['pipenv', 'install', 'requests'],
        ['cargo', 'add', 'serde'],
        ['env', 'CI=1', 'npm', 'install', 'x'],
    ]
    INSTALLS = [
        ['npm', 'ci'],
        ['npm', 'install'],
        ['npm', 'install', '--prefix', 'web'],
        ['pnpm', 'install', '--frozen-lockfile'],
        ['pnpm', '--filter', 'web', 'install'],
        ['yarn', 'install', '--immutable'],
        ['bun', 'install', '--frozen-lockfile'],
        ['uv', 'sync'],
        ['poetry', 'install'],
        ['npm', 'run', 'dev'],
    ]

    def test_changing_declared_dependencies_asks_on_both_planes(self):
        for argv in self.CHANGES:
            for disposable in (False, True):
                with self.subTest(argv=argv, disposable=disposable):
                    verdict, reason = classify(
                        argv, repo_root='/repo', disposable=disposable, guarded=True
                    )
                    self.assertEqual(verdict, ASK)
                    self.assertIn('dependencies', reason)

    def test_installing_from_the_lockfile_does_not_ask(self):
        for argv in self.INSTALLS:
            for disposable in (False, True):
                with self.subTest(argv=argv, disposable=disposable):
                    verdict, _ = classify(
                        argv, repo_root='/repo', disposable=disposable, guarded=True
                    )
                    self.assertEqual(verdict, RUN)

    def test_a_global_install_is_still_a_machine_install(self):
        verdict, reason = classify(['npm', 'install', '-g', 'pnpm'], repo_root='/repo')
        self.assertEqual(verdict, ASK)
        self.assertIn('GLOBALLY', reason)
        self.assertEqual(
            classify(['npm', 'install', '-g', 'pnpm'], disposable=True, guarded=True)[0], RUN
        )


class ClusteredInlineFlagTest(unittest.TestCase):
    """`bash -lc 'rm -rf x'` ran with no card: only a bare `-c` was read as inline code."""

    def test_a_short_flag_cluster_holding_the_inline_flag_asks_like_the_bare_flag(self):
        want = classify(['bash', '-c', 'rm -rf zz-victim'], repo_root='/r')
        self.assertEqual(want[0], ASK)
        for argv in (
            ['bash', '-lc', 'rm -rf zz-victim'],
            ['bash', '-ec', 'docker rm -f zz-victim'],
            ['sh', '-ec', 'docker compose down -v'],
            ['zsh', '-ic', 'docker system prune -af'],
            ['bash', '-xc', 'echo hi'],
            ['bash', '-lic', 'echo hi'],
            ['bash', '-euxc', 'echo hi'],
            ['dash', '-ec', 'echo hi'],
            ['ksh', '-c', 'echo hi'],
            ['perl', '-ne', 'print'],
            ['ruby', '-ne', 'puts 1'],
            ['node', '-pe', '1'],
            ['python3', '-Bc', 'print(1)'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(classify(argv, repo_root='/r')[0], ASK)
        self.assertEqual(classify(['bash', '-lc', 'rm -rf zz-victim'], repo_root='/r'), want)

    def test_a_flag_that_is_not_the_inline_one_is_left_alone(self):
        for argv in (
            ['bash', '-x', 'zz-script.sh'],
            ['python3', '-m', 'unittest'],
            ['node', '-r', 'zz'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(classify(argv, repo_root='/r')[0], RUN)


class NotTheMachinesDockerTest(unittest.TestCase):
    def test_a_file_named_docker_asks_even_for_a_read(self):
        for argv in (['./docker', 'ps'], ['bin/docker', 'info'], ['/tmp/zz/docker', 'images']):
            with self.subTest(argv=argv):
                self.assertEqual(classify(argv, repo_root='/r')[0], ASK)
        self.assertEqual(classify(['docker', 'ps'], repo_root='/r')[0], RUN)
        self.assertEqual(classify(['/usr/local/bin/docker', 'ps'], repo_root='/r')[0], RUN)

    def test_a_read_aimed_at_another_daemon_asks(self):
        argv = ['env', 'DOCKER_HOST=tcp://zz.example:2375', 'docker', 'ps']
        verdict, why = classify(argv, repo_root='/r')
        self.assertEqual(verdict, ASK)
        self.assertIn('DOCKER_HOST=tcp://zz.example:2375', why)
        self.assertEqual(classify(['env', 'ZZ=1', 'docker', 'ps'], repo_root='/r')[0], RUN)


class InlineCodeInEveryFormTest(unittest.TestCase):
    """Code glued to its flag, or behind the long or capital form of it, is the same code."""

    def test_glued_long_and_capital_forms_ask_like_the_bare_flag(self):
        for argv in (
            ['perl', "-eunlink 'zz-victim'"],
            ['perl', '-E', "unlink 'zz-victim'"],
            ['perl', '-nE', 'say'],
            ['ruby', "-eFile.delete('zz-victim')"],
            ['node', "--eval=require('fs').rmSync('zz-victim')"],
            ['node', '--eval', '1'],
            ['node', '-p', '1'],
            ['node', '--print', '1'],
            ['node', '--print=1'],
            ['python3', "-cimport shutil;shutil.rmtree('zz-victim')"],
            ['python3', '-W', 'ignore', '-Bc', 'print(1)'],
            ['php', "-runlink('zz-victim');"],
            ['php', '-r', "unlink('zz-victim');"],
            ['bash', '-euxo', 'pipefail', '-lc', 'rm -rf zz-victim'],
            ['fish', '-C', 'rm -rf zz-victim'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(classify(argv, repo_root='/r')[0], ASK)

    def test_only_the_interpreters_own_options_are_read(self):
        for argv in (
            ['python3', '-m', 'pytest', '-xc', 'setup.cfg'],
            ['python3', 'manage.py', 'test', '-kc'],
            ['python3', '-Wignore::DeprecationWarning', 'zz.py'],
            ['perl', '-Ivendor', 'zz.pl'],
            ['node', 'zz.js', '-pe'],
            ['bash', 'zz.sh', '-lc'],
            ['bash', '--', '-lc'],
            ['ruby', '-Ilib', 'zz.rb', '-ne'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(classify(argv, repo_root='/r')[0], RUN)


class AimedBehindAWrapperTest(unittest.TestCase):
    def test_a_steering_prefix_is_read_at_any_depth_and_in_every_env_spelling(self):
        host = 'DOCKER_HOST=tcp://zz.example:2375'
        for argv in (
            ['nice', 'env', host, 'docker', 'compose', 'up', '-d'],
            ['timeout', '60', 'env', 'COMPOSE_PROJECT_NAME=zz-other', 'docker', 'compose', 'up'],
            ['env', 'env', 'DOCKER_CONTEXT=zz', 'docker', 'ps'],
            ['env', '--', host, 'docker', 'ps'],
            ['env', '-S', f'{host} docker ps'],
            ['nohup', 'time', 'env', host, 'docker', 'ps'],
        ):
            with self.subTest(argv=argv):
                verdict, why = classify(argv, repo_root='/r')
                self.assertEqual(verdict, ASK)
                self.assertIn('aims the container tool', why)
        self.assertEqual(classify(['env', '--', 'ZZ=1', 'docker', 'ps'], repo_root='/r')[0], RUN)


class AllowedHostRunsWithoutAsk(unittest.TestCase):
    """R797: an address on the worker's allowlist runs in the cage; metadata still never does."""

    def setUp(self):
        netguard.allow_private(lambda ip: ip.startswith('10.20.'))
        self.addCleanup(netguard.allow_private, None)

    def test_allowed_runs_unlisted_asks_metadata_stops(self):
        run = dict(disposable=True, guarded=True)
        self.assertEqual(classify(['psql', 'postgres://10.20.3.4/app'], **run)[0], RUN)
        self.assertEqual(classify(['curl', 'http://10.21.0.1/'], **run)[0], ASK)
        self.assertEqual(classify(['curl', 'http://169.254.169.254/'], **run)[0], STOP)
