"""A database the project needs, installed INSIDE the setup container (`varic_service.sh`).

The owner's feedback (2026-09-28): asked "dummy DATABASE_URL or a connection string?" in a
container with no docker, there should be a third answer -- install it into the container --
and it should be the recommended one. On a laptop it is never offered: a database server
there is a machine-wide install.

What these pin: the question and its options per plane, that the classifier lets the helper
and local clients run in the cage unasked, that every cage gets the helper on its PATH, and
the helper's argument checks. That postgres, redis and mysql really install and answer as the
cage's unnamed uid was proven by running it in a container with the cage's exact flags (see
`varic_service.sh`); it needs the internet, so it is not a unit test.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_varic_service -v
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from setup_core.classify import classify
from setup_core.vocab import RUN
from setup_engine import container
from setup_engine.agent_prompt import task_prompt
from setup_engine.home_harness import isolate_home

INSTALL = 'Install <it> inside the setup container'
GIVEN = 'Use a connection string I give you'
PLACEHOLDER = "Skip it with a placeholder (features using it won't work)"


def _flat(text: str) -> str:
    return ' '.join(text.split())


class TheQuestionTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_the_container_offers_three_answers_with_install_recommended(self):
        prompt = _flat(task_prompt('/work/app', contained=True))
        for option in (INSTALL, GIVEN, PLACEHOLDER):
            self.assertIn(option, prompt)
        self.assertIn(f'"{INSTALL}" (recommended)', prompt)
        self.assertIn('`ask_user` before you invent a URL', prompt)

    def test_the_container_says_how_to_install_and_that_the_url_is_real(self):
        prompt = _flat(task_prompt('/work/app', contained=True))
        self.assertIn('varic-service up postgres --db NAME --user NAME --password PW', prompt)
        self.assertIn('a REAL value', prompt)
        self.assertIn('not in `invented`', prompt)
        self.assertIn('migrations and seeds', prompt)
        self.assertIn('how to do the same by hand', prompt)

    def test_a_laptop_is_never_offered_an_install(self):
        prompt = _flat(task_prompt('/repo', contained=False))
        self.assertNotIn('varic-service', prompt)
        self.assertNotIn('inside the setup container', prompt)
        for option in (GIVEN, PLACEHOLDER, 'already running on this Mac'):
            self.assertIn(option, prompt)
        self.assertIn('never without their yes', prompt)


class TheCageRunsItUnaskedTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    COMMANDS = [
        ['varic-service', 'up', 'postgres', '--db', 'app', '--user', 'app', '--password', 'pw'],
        ['varic-service', 'up', 'redis'],
        ['varic-service', 'url', 'postgres'],
        ['psql', 'postgresql://app:pw@127.0.0.1:5432/app', '-c', 'select 1'],
        ['pg_isready', '-h', '127.0.0.1', '-p', '5432'],
        ['redis-cli', '-u', 'redis://127.0.0.1:6379', 'ping'],
    ]

    def test_guarded_or_not(self):
        """It downloads from the internet, and it is ours: no ask even without the guard."""
        for argv in self.COMMANDS:
            for guarded in (True, False):
                verdict, why = classify(argv, disposable=True, guarded=guarded)
                self.assertEqual(verdict, RUN, f'{argv} guarded={guarded}: {why}')


class EveryCageHasTheHelperTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_it_is_written_onto_the_path_when_the_container_starts(self):
        ran = []

        def run(argv, **_kw):
            ran.append(argv)
            return subprocess.CompletedProcess(argv, 0, '/usr/bin:/bin', '')

        with mock.patch.object(container.subprocess, 'run', side_effect=run):
            path = container.exec_path('docker', 'c1')
        with open(container.SERVICE_SH, encoding='utf-8') as fh:
            helper = fh.read()
        argv = ran[0]
        self.assertEqual(argv[argv.index(container.BIN_DIR) + 1], helper)
        self.assertIn('"$1/varic-service"', argv[argv.index('-c') + 1])
        self.assertTrue(path.startswith(container.BIN_DIR + ':'))

    def test_home_has_room_for_a_database(self):
        self.assertGreaterEqual(container.HOME_MB, 1024)


@unittest.skipUnless(shutil.which('sh'), 'no sh')
class HelperArgumentsTest(unittest.TestCase):
    """Everything here is refused before anything is downloaded."""

    def setUp(self):
        isolate_home(self)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)

    def sh(self, *args):
        env = {**os.environ, 'HOME': self.dir, 'VARIC_SERVICES_DIR': self.dir}
        return subprocess.run(
            ['sh', container.SERVICE_SH, *args], capture_output=True, text=True, env=env
        )

    def test_it_parses(self):
        self.assertEqual(subprocess.run(['sh', '-n', container.SERVICE_SH]).returncode, 0)

    def test_no_arguments_prints_usage(self):
        done = self.sh()
        self.assertEqual(done.returncode, 2)
        self.assertIn('varic-service up <postgres|redis|mysql>', done.stderr)

    def test_an_unknown_database_is_named_back(self):
        done = self.sh('up', 'mongodb')
        self.assertEqual(done.returncode, 1)
        self.assertIn('postgres, redis or mysql', done.stderr)

    def test_url_before_up_says_to_start_it(self):
        done = self.sh('url', 'postgres')
        self.assertEqual(done.returncode, 1)
        self.assertIn('varic-service up postgres', done.stderr)

    def test_url_prints_what_up_recorded(self):
        with open(os.path.join(self.dir, 'redis.url'), 'w') as fh:
            fh.write('redis://127.0.0.1:6379\n')
        self.assertEqual(self.sh('url', 'redis').stdout, 'redis://127.0.0.1:6379\n')

    def test_names_and_passwords_that_would_break_the_sql_are_refused(self):
        for args in (
            ('--db', 'app;drop'),
            ('--user', "a'b"),
            ('--password', "it's"),
            ('--password', 'a b'),
            ('--port', '54x'),
            ('--version', 'latest'),
        ):
            done = self.sh('up', 'postgres', *args)
            self.assertEqual(done.returncode, 1, args)
            self.assertFalse(os.path.exists(os.path.join(self.dir, 'bin', 'micromamba')))


def _only(tmp, *programs):
    """A PATH holding just these programs: what a slim image without curl, wget or node has."""
    bin_ = os.path.join(tmp, 'onlybin')
    os.makedirs(bin_, exist_ok=True)
    for p in programs:
        os.symlink(shutil.which(p), os.path.join(bin_, p))
    return bin_


class DownloadWithPython3Test(unittest.TestCase):
    """python:3.11-slim has no curl, wget or node; python3 is its downloader (2026-12-13)."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.src = os.path.join(self.dir, 'src')
        with open(self.src, 'w') as fh:
            fh.write('payload')

    def fetch(self, path):
        fns = subprocess.run(
            ['sed', '-n', '/^die()/p;/^fetch()/,/^}/p', container.SERVICE_SH],
            capture_output=True, text=True,
        ).stdout  # fmt: skip
        script = f'{fns}\nfetch "file://{self.src}" "{self.dir}/dst"'
        return subprocess.run(['/bin/sh', '-c', script], capture_output=True, text=True,
                              env={'PATH': path})  # fmt: skip

    def test_python3_downloads_when_nothing_else_can(self):
        done = self.fetch(_only(self.dir, 'python3'))
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(os.path.join(self.dir, 'dst')) as fh:
            self.assertEqual(fh.read(), 'payload')

    def test_with_no_downloader_at_all_it_names_all_four(self):
        done = self.fetch(_only(self.dir))
        self.assertEqual(done.returncode, 1)
        self.assertIn('curl, wget, node or python3', done.stderr)

    def test_the_image_probe_counts_python3_as_a_downloader(self):
        from setup_engine import image_build

        path = _only(self.dir, 'python3', 'sleep', 'ls', 'id')
        done = subprocess.run(['/bin/sh', '-c', image_build.PROBE_SH, 'sh', '/nowhere'],
                              capture_output=True, text=True, env={'PATH': path})  # fmt: skip
        self.assertIn('fetch=1', done.stdout)
        self.assertIn('missing=\n', done.stdout)


if __name__ == '__main__':
    unittest.main()


class InstallSaysWhyTest(unittest.TestCase):
    """A conda-forge install that fails says what it printed, and gets one more try: ttyu's
    run (2026-12-16) said "installing postgresql failed (above)" six times with nothing above
    it, and the same install worked the next minute."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        os.makedirs(os.path.join(self.dir, 'bin'))
        self.mm = os.path.join(self.dir, 'bin', 'micromamba')

    def install(self, body):
        with open(self.mm, 'w') as fh:
            fh.write('#!/bin/sh\n' + body)
        os.chmod(self.mm, 0o755)
        fns = subprocess.run(
            ['sed', '-n', '/^die()/p;/^say()/p;/^arch()/,/^}/p;/^install_pkg()/,/^}/p',
             container.SERVICE_SH], capture_output=True, text=True,
        ).stdout  # fmt: skip
        script = f'ROOT={self.dir}; MM={self.mm}\n{fns}\ninstall_pkg pg postgresql'
        return subprocess.run(['/bin/sh', '-c', script], capture_output=True, text=True)

    def test_a_failure_names_what_the_install_said(self):
        done = self.install(
            'echo "critical libmamba Download error (28) Timeout was reached"\nexit 1\n'
        )
        self.assertEqual(done.returncode, 1)
        self.assertIn('Timeout was reached', done.stderr)
        self.assertIn('trying once more', done.stderr)

    def test_a_second_try_that_works_is_a_success(self):
        flag = os.path.join(self.dir, 'tried')
        done = self.install(
            f'[ -f {flag} ] || {{ touch {flag}; echo flaky; exit 1; }}\n'
            'while [ "$1" != -p ]; do shift; done; mkdir -p "$2/lib"\n'
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.dir, 'pg', '.varic-ok')))

    def test_the_package_cache_is_never_on_the_project_disk(self):
        """$TMPDIR is the project's bind mount in the cage; a Mac's disk there cannot hold
        ncurses' case-twin terminfo files, so linking postgres failed every time."""
        with open(container.SERVICE_SH) as fh:
            self.assertIn('cache="/tmp/varic-mamba"', fh.read())
