"""The cloud machine: what it would run, and what it refuses before it runs anything.

READ THIS BEFORE QUOTING A GREEN RUN HERE. Every test in this file is STRUCTURAL — it reads an
argv, or a refusal, without a container anywhere near it. The Phase 5 council refused to accept
exactly this as evidence that the cage works, because every real cage defect on record was
found by running it. These tests pin the contract so a live run starts from a known shape; they
are not the live run.

What they do earn: the seam. If `CageMachine` and `LocalMachine` answer the same six methods
the same way, the agent above them cannot tell the planes apart — and that is checkable here.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_cage -v
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from unittest import mock

from setup_core import flag
from setup_engine import cage as setup_cage
from setup_engine import cage_net
from setup_engine import local as setup_machine
from setup_engine import shell as setup_shell
from setup_engine.home_harness import isolate_module_home

#: Every test in this module runs with a temp HOME (`home_harness`).
setUpModule = isolate_module_home

#: Every knob cleared, so a test reads the defaults and not this machine's environment.
_CLEAR = {
    flag.ENABLED_ENV: '1',
    flag.RUNTIME_ENV: '',
    flag.OCI_RUNTIME_ENV: '',
    flag.NETWORK_ENV: '',
    flag.PROXY_ENV: '',
}


def _enabled(**over):
    return mock.patch.dict(os.environ, {**_CLEAR, **over})


def _cage(checkout='/tmp/checkout', **kw):
    kw.setdefault('image', 'node:22')
    kw.setdefault('name', 'varic-setup-test')
    return setup_cage.CageMachine(checkout, **kw)


def _env_pairs(argv):
    """`--env NAME` and `--env NAME=value` pairs, as (name, value-or-None)."""
    out = []
    for i, tok in enumerate(argv[:-1]):
        if tok == '--env':
            name, _, value = argv[i + 1].partition('=')
            out.append((name, value if _ else None))
    return out


class KillSwitchTest(unittest.TestCase):
    def test_a_box_that_says_off_cannot_build_a_container_at_all(self):
        # The refusal is at CONSTRUCTION, not at run: a half-built machine that only fails
        # when a command arrives has already been handed to the agent.
        for raw in ('0', 'false', 'No', 'OFF'):
            with mock.patch.dict(os.environ, {setup_cage.ENABLED_ENV: raw}):
                with self.assertRaises(setup_cage.SetupCageDisabled):
                    _cage()

    def test_an_absent_switch_means_on(self):
        """Self-hosters get the cage by default: their repositories, their box."""
        env = {k: v for k, v in os.environ.items() if k != setup_cage.ENABLED_ENV}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(_cage().image, 'node:22')

    def test_this_plane_reads_the_same_constant_django_reads(self):
        """One parser, both planes. Django's twin asserts the same name from its side."""
        self.assertIs(setup_cage.ENABLED_ENV, flag.ENABLED_ENV)
        self.assertEqual(setup_cage.ENABLED_ENV, 'VARIC_SETUP_CAGE_ENABLED')
        with mock.patch.dict(os.environ, {flag.ENABLED_ENV: 'off'}):
            self.assertFalse(flag.cage_enabled())
            with self.assertRaises(setup_cage.SetupCageDisabled):
                setup_cage.require_enabled()


class ContainerArgvTest(unittest.TestCase):
    """The argv, token by token. What the docstrings promise is what this emits."""

    def test_the_default_argv_is_hardened_and_nothing_else(self):
        with _enabled():
            argv = _cage('/srv/checkout').create_argv()
        self.assertEqual(
            argv,
            [
                'podman',
                'run',
                '--detach',
                '--name',
                'varic-setup-test',
                '--rm',
                '--cap-drop=ALL',
                '--security-opt=no-new-privileges',
                '--read-only',
                '--tmpfs',
                f'/tmp:rw,size={setup_cage.TMP_MB}m,mode=1777',
                '--pids-limit',
                str(setup_cage.PIDS),
                '--memory',
                f'{setup_cage.MEMORY_MB}m',
                '--memory-swap',
                f'{setup_cage.MEMORY_MB}m',
                '--cpus',
                setup_cage.CPUS,
                '--tmpfs',
                f'{setup_cage.HOME_DIR}:rw,exec,size={setup_cage.HOME_MB}m,mode=1777',
                '--env',
                f'HOME={setup_cage.HOME_DIR}',
                # corepack's pnpm/yarn: no y/N prompt with nobody at the keyboard.
                '--env',
                'COREPACK_ENABLE_DOWNLOAD_PROMPT=0',
                # MEASURED on both boxes 2026-09-24: npm's default cache is `$HOME/.npm`, and
                # a `--read-only` root turns that into an install failure that reads like a
                # broken sandbox. It goes on the /tmp tmpfs, so it is writable during the run
                # and gone the instant the container stops.
                '--env',
                f'npm_config_cache={setup_cage.NPM_CACHE}',
                '--env',
                f'YARN_CACHE_FOLDER={setup_cage.NPM_CACHE}',
                '--workdir',
                setup_cage.WORKDIR,
                '--volume',
                f'/srv/checkout:{setup_cage.WORKDIR}:rw',
                'node:22',
                'sleep',
                str(setup_cage.CONTAINER_WALL_S),
            ],
        )

    def test_gvisor_is_selected_only_when_the_deployment_names_it(self):
        with _enabled():
            self.assertNotIn('--runtime', _cage().create_argv())
        with _enabled(**{flag.OCI_RUNTIME_ENV: 'runsc'}):
            argv = _cage().create_argv()
        self.assertEqual(argv[argv.index('--runtime') + 1], 'runsc')

    def test_an_egress_network_brings_no_dns_and_the_proxy_hint(self):
        with _enabled(
            **{flag.NETWORK_ENV: 'varic-cage-egress', flag.PROXY_ENV: 'http://10.89.0.10:8118'}
        ):
            argv = _cage().create_argv()
        self.assertEqual(argv[argv.index('--network') + 1], 'varic-cage-egress')
        self.assertIn('--dns=none', argv)
        pairs = dict(_env_pairs(argv))
        self.assertEqual(pairs['HTTP_PROXY'], 'http://10.89.0.10:8118')
        self.assertEqual(pairs['HTTPS_PROXY'], 'http://10.89.0.10:8118')
        self.assertEqual(pairs['NO_PROXY'], 'localhost,127.0.0.1,::1')

    def test_no_network_means_no_dns_flag_and_no_proxy_hint(self):
        with _enabled(**{flag.PROXY_ENV: 'http://10.89.0.10:8118'}):
            argv = _cage().create_argv()
        self.assertNotIn('--network', argv)
        self.assertNotIn('--dns=none', argv)
        self.assertNotIn('HTTP_PROXY', dict(_env_pairs(argv)))

    def test_the_cli_is_selectable(self):
        with (
            _enabled(**{flag.RUNTIME_ENV: 'docker'}),
            mock.patch.object(cage_net, 'network', return_value=''),
        ):
            machine = _cage()
            self.assertEqual(machine.create_argv()[0], 'docker')
            self.assertEqual(machine._exec_argv(['ls'], cwd='/work/app')[0], 'docker')

    def test_a_published_port_is_bound_to_loopback_only(self):
        # A setup container serves the box it runs on. Publishing to 0.0.0.0 would put a
        # customer's half-configured dev server on the internet.
        with _enabled():
            argv = _cage(publish=((4000, 3000),)).create_argv()
        self.assertIn('127.0.0.1:4000:3000', argv)

    def test_the_checkout_is_mounted_at_the_path_the_agent_is_told(self):
        with _enabled():
            machine = _cage('/srv/checkout')
            argv = machine.create_argv()
        self.assertIn(f'/srv/checkout:{setup_cage.WORKDIR}:rw', argv)
        self.assertEqual(machine.root, setup_cage.WORKDIR)

    def test_env_reaches_the_container_and_the_exec(self):
        # By NAME. This test used to assert `DATABASE_URL=postgres://x` was in argv -- it
        # pinned the leak it should have caught, because the value in the host command line
        # is exactly what `ps aux` publishes. See SecretsNeverReachTheHostCommandLineTest.
        with _enabled():
            machine = _cage(env={'DATABASE_URL': 'postgres://x'})
            self.assertIn('DATABASE_URL', machine.create_argv())
            self.assertIn('DATABASE_URL', machine._exec_argv(['ls'], cwd='/work/app'))
            self.assertEqual(machine._spawn_env()['DATABASE_URL'], 'postgres://x')

    def test_pnpm_and_yarn_are_on_the_path_of_every_command(self):
        """node:22 ships corepack but no pnpm, and the read-only root refuses `corepack
        enable` (exit 127 on samvaad, 2026-09-28). The shims go in HOME's bin, which leads the
        image's own PATH on every exec, so a package script that calls `pnpm` finds it too."""
        ran = []

        def run(argv, **_kw):
            ran.append(argv)
            out = '/usr/local/bin:/usr/bin:/bin' if 'corepack' in ' '.join(argv) else 'x'
            return subprocess.CompletedProcess(argv, 0, out, '')

        with _enabled():
            machine = _cage(tempfile.mkdtemp())
            with mock.patch.object(setup_cage.subprocess, 'run', side_effect=run):
                machine.start_container()
        self.assertTrue(any('--install-directory' in ' '.join(a) for a in ran))
        argv = machine._exec_argv(['pnpm', 'install'], cwd='/work/app')
        path = f'PATH={setup_cage.container.BIN_DIR}:/usr/local/bin:/usr/bin:/bin'
        self.assertEqual(argv[argv.index(path) - 1], '--env')

    def test_the_preview_cage_builds_from_the_same_fragments(self):
        """One description of the hardening, imported by both cages."""
        from setup_core import cage_argv

        with _enabled():
            argv = _cage().create_argv()
        shared = cage_argv.hardening_args(
            pids=setup_cage.PIDS,
            mem_mb=setup_cage.MEMORY_MB,
            cpus=setup_cage.CPUS,
            tmp_mb=setup_cage.TMP_MB,
        )
        start = argv.index(shared[0])
        self.assertEqual(argv[start : start + len(shared)], shared)


class SamePlaneRulesTest(unittest.TestCase):
    """The containment rule the agent was told about holds in the cage too."""

    def test_a_path_escaping_the_workdir_is_refused(self):
        with _enabled():
            machine = _cage()
            with self.assertRaises(ValueError):
                machine.resolve('../../etc/passwd')

    def test_a_path_inside_resolves_to_the_container_path(self):
        with _enabled():
            self.assertEqual(_cage().resolve('apps/web'), '/work/app/apps/web')

    def test_a_write_cannot_escape_the_mount_even_though_it_lands_on_the_host(self):
        # write() goes through the HOST side of the bind mount, so it gets its own containment
        # check — the container's rule alone would not protect the host filesystem.
        with _enabled(), tempfile.TemporaryDirectory() as checkout:
            machine = _cage(checkout)
            with self.assertRaises(ValueError):
                machine.write('../escape', 'x')
            self.assertFalse(os.path.exists(os.path.join(checkout, '..', 'escape')))

    def test_a_write_inside_lands_in_the_checkout(self):
        with _enabled(), tempfile.TemporaryDirectory() as checkout:
            _cage(checkout).write('.env', 'A=1\n')
            with open(os.path.join(checkout, '.env')) as fh:
                self.assertEqual(fh.read(), 'A=1\n')

    def test_a_write_makes_the_folders_on_the_way(self):
        with _enabled(), tempfile.TemporaryDirectory() as checkout:
            _cage(checkout).write('config/local/app.env', 'A=1\n')
            with open(os.path.join(checkout, 'config', 'local', 'app.env')) as fh:
                self.assertEqual(fh.read(), 'A=1\n')

    def test_both_machines_answer_the_same_six_methods(self):
        # The seam IS the feature: if these drift, the cloud plane grows a second copy of the
        # loop, which is how the two planes diverged everywhere else in this product.
        contract = ('resolve', 'display', 'run', 'start', 'tracked', 'write', 'isdir', 'close')
        with _enabled():
            cage = _cage()
        local = setup_machine.LocalMachine('/tmp')
        for name in contract:
            self.assertTrue(callable(getattr(cage, name, None)), f'cage lacks {name}')
            self.assertTrue(callable(getattr(local, name, None)), f'local lacks {name}')


class TheContainerOwnsTheMountTest(unittest.TestCase):
    """Two host-side reads of a directory the container has read-write.

    A git worktree's `.git` is a FILE naming the real gitdir; a `.git` DIRECTORY carrying
    `core.fsmonitor` is executed by whichever git reads it -- on the host, as this worker's
    user. And a symlink planted after `realpath` has checked a path is followed by a plain
    `open`. Both are closed here, and both tests plant the trap before the read.
    """

    def _repo(self):
        repo = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(repo, ignore_errors=True))
        subprocess.run(['git', 'init', '-q', repo], check=True)
        with open(os.path.join(repo, 'app.py'), 'w', encoding='utf-8') as fh:
            fh.write('x')
        subprocess.run(['git', '-C', repo, 'add', 'app.py'], check=True)
        return repo

    def test_tracked_is_answered_from_a_snapshot_taken_before_the_container(self):
        repo = self._repo()
        with _enabled():
            machine = _cage(repo)
            # The container now "replaces" .git with something git would execute. Nothing
            # here may run git in this directory again.
            with mock.patch.object(subprocess, 'run', side_effect=AssertionError('git ran')):
                self.assertTrue(machine.tracked('app.py'))
                self.assertTrue(machine.tracked('./app.py'))
                self.assertFalse(machine.tracked('untracked.py'))

    def test_a_folder_that_is_not_a_repo_tracks_nothing(self):
        with _enabled(), tempfile.TemporaryDirectory() as checkout:
            self.assertFalse(_cage(checkout).tracked('anything'))

    def test_a_symlink_planted_after_the_check_does_not_redirect_the_write(self):
        with (
            _enabled(),
            tempfile.TemporaryDirectory() as checkout,
            tempfile.TemporaryDirectory() as outside,
        ):
            machine = _cage(checkout)
            # The race, staged: `realpath` sees a plain directory; the open sees a symlink.
            os.symlink(outside, os.path.join(checkout, 'sub'))
            with mock.patch.object(os.path, 'realpath', side_effect=lambda p: p):
                with self.assertRaises(ValueError):
                    machine.write('sub/pwned', 'x')
            self.assertEqual(os.listdir(outside), [])

    def test_a_symlink_as_the_file_itself_is_refused_too(self):
        with (
            _enabled(),
            tempfile.TemporaryDirectory() as checkout,
            tempfile.TemporaryDirectory() as outside,
        ):
            machine = _cage(checkout)
            target = os.path.join(outside, 'victim')
            os.symlink(target, os.path.join(checkout, '.env'))
            with mock.patch.object(os.path, 'realpath', side_effect=lambda p: p):
                with self.assertRaises(ValueError):
                    machine.write('.env', 'x')
            self.assertFalse(os.path.exists(target))


class ShellOnTheCageTest(unittest.TestCase):
    """The shell gates a cage command exactly as it gates a local one."""

    def test_privilege_escalation_never_reaches_the_container(self):
        with _enabled():
            machine = _cage()
            with mock.patch.object(machine, 'run') as ran:
                shell = setup_shell.SetupShell(machine=machine)
                text, is_error = shell.call('run', {'argv': ['sudo', 'ls']})
        self.assertTrue(is_error)
        self.assertIn('will not ask', text)
        ran.assert_not_called()

    def test_a_tracked_file_is_refused_in_the_cage_too(self):
        with _enabled(), tempfile.TemporaryDirectory() as checkout:
            machine = _cage(checkout)
            with mock.patch.object(machine, 'tracked', return_value=True):
                shell = setup_shell.SetupShell(machine=machine)
                text, is_error = shell.call('write_file', {'path': 'app.py', 'content': 'x'})
        self.assertTrue(is_error)
        self.assertIn('tracks it', text)


class HonestyTest(unittest.TestCase):
    def test_a_cage_run_says_it_was_a_cage_run(self):
        # "Verified in a container" is a different claim from "verified on a machine", and a
        # teammate replaying it needs the runtime. Same discipline as PARTIAL.
        with _enabled():
            note = setup_cage.describe(_cage())
        self.assertIn('container', note)
        self.assertIn('needs a container runtime', note)

    def test_a_local_run_claims_only_the_machine_it_ran_on(self):
        note = setup_cage.describe(setup_machine.LocalMachine('/tmp'))
        self.assertIn('directly on the machine', note)

    def test_the_summary_records_where_and_with_what(self):
        with _enabled(**{flag.OCI_RUNTIME_ENV: 'runsc', flag.NETWORK_ENV: 'varic-cage-egress'}):
            where = setup_cage.summary(_cage())
        self.assertEqual(where['where'], 'cage')
        self.assertEqual(where['image'], 'node:22')
        self.assertEqual(where['runtime'], 'podman')
        self.assertEqual(where['oci_runtime'], 'runsc')
        self.assertEqual(where['network'], 'varic-cage-egress')

    def test_a_runbook_command_is_shown_the_way_a_person_would_type_it(self):
        with _enabled():
            line = setup_cage.cage_command(_cage(), ['npm', 'install'])
        self.assertIn('exec', line)
        self.assertIn('npm install', line)
        self.assertEqual(
            setup_cage.cage_command(setup_machine.LocalMachine('/tmp'), ['npm', 'install']),
            'npm install',
        )


class DisplayPathTest(unittest.TestCase):
    """What the cache records as a step's folder has to survive being read back."""

    def test_a_symlinked_root_still_yields_a_relative_path(self):
        # macOS: /var is a symlink to /private/var. resolve() returns the resolved path while
        # root is merely absolute, so relpath between them produced a ../../.. chain that was
        # written into every cache and refused on replay.
        with tempfile.TemporaryDirectory() as real:
            link = os.path.join(real, 'link')
            target = os.path.join(real, 'work')
            os.makedirs(os.path.join(target, 'apps'))
            os.symlink(target, link)
            machine = setup_machine.LocalMachine(link)
            self.assertEqual(machine.display(machine.resolve('apps')), 'apps')
            self.assertEqual(machine.display(machine.resolve('')), '.')


class SecretsNeverReachTheHostCommandLineTest(unittest.TestCase):
    """A project's secrets have to get INTO the container; they must not get onto the box.

    `--env NAME=value` put every one of them in argv, which `ps aux` shows to every user on
    the machine and which the container runtime writes to its own logs. The module promised
    "Nothing secret enters it" and that was true of the container and false of the host, which
    is the half somebody actually reads. `--env NAME` carries the value through the spawning
    process's environment instead, so the name travels in argv and the value does not.
    """

    def _cage_with_secret(self):
        return _cage(env={'DATABASE_URL': 'postgres://app:hunter2@db/app', 'PORT': '3000'})

    def test_the_value_is_nowhere_in_the_create_argv(self):
        with _enabled():
            argv = self._cage_with_secret().create_argv()
        self.assertNotIn('hunter2', ' '.join(argv))
        self.assertIn('DATABASE_URL', argv)
        self.assertNotIn('DATABASE_URL=postgres://app:hunter2@db/app', argv)

    def test_the_value_is_nowhere_in_an_exec_argv(self):
        with _enabled():
            argv = self._cage_with_secret()._exec_argv(['npm', 'run', 'dev'], cwd='/work/app')
        self.assertNotIn('hunter2', ' '.join(argv))
        self.assertIn('DATABASE_URL', argv)

    def test_the_name_still_travels_so_the_container_can_read_it(self):
        # Dropping the flag entirely would also pass the test above, and would break every
        # project that needs a variable to boot. The NAME must be there. The only `--env`
        # pairs that carry a VALUE are the cage's own constants (HOME, the two cache
        # redirections, the proxy hint).
        with _enabled():
            argv = self._cage_with_secret().create_argv()
        by_name = [name for name, value in _env_pairs(argv) if value is None]
        self.assertEqual(sorted(by_name), ['DATABASE_URL', 'PORT'])
        with_value = [name for name, value in _env_pairs(argv) if value is not None]
        self.assertEqual(
            with_value,
            ['HOME', 'COREPACK_ENABLE_DOWNLOAD_PROMPT', 'npm_config_cache', 'YARN_CACHE_FOLDER'],
        )

    def test_the_value_is_handed_to_podman_through_its_own_environment(self):
        with _enabled():
            spawn = self._cage_with_secret()._spawn_env()
        self.assertEqual(spawn['DATABASE_URL'], 'postgres://app:hunter2@db/app')
        # And the host's own environment is still there, or podman itself would not run.
        self.assertIn('PATH', spawn)


class TheCageDoesNotInheritThisLaptopTest(unittest.TestCase):
    """A Linux container must not be handed a macOS PATH, HOME, TMPDIR or NVM_DIR.

    Those are facts about the machine the orchestrator runs on. Sent into an image they name
    directories that do not exist: every binary the image supplies is lost, and anything that
    honours TMPDIR -- npm, pip, mktemp, most bundlers -- fails ENOENT. The passthrough now
    belongs to `LocalMachine`, which is the only plane it is true of.
    """

    def test_local_still_gets_what_a_subprocess_here_needs(self):
        with mock.patch.dict(os.environ, {'PATH': '/usr/bin:/bin', 'HOME': '/Users/someone'}):
            machine = setup_machine.LocalMachine('/tmp/ws', env={'PORT': '3000'})
        self.assertEqual(machine.env['PATH'], '/usr/bin:/bin')
        self.assertEqual(machine.env['HOME'], '/Users/someone')
        self.assertEqual(machine.env['PORT'], '3000')

    def test_the_cage_gets_the_project_env_and_nothing_of_this_machine(self):
        with _enabled(NVM_DIR='/Users/someone/.nvm', HOME='/Users/someone'):
            cage = _cage(env={'PORT': '3000'})
            argv = cage.create_argv()
        self.assertEqual(sorted(cage.env), ['PORT'])
        self.assertNotIn('NVM_DIR', argv)
        self.assertNotIn('/Users/someone', ' '.join(argv))

    def test_the_shell_no_longer_pushes_this_machines_env_into_a_supplied_machine(self):
        # The regression that made it possible: the shell merged the host passthrough into
        # whatever machine it was given, cage included.
        with _enabled():
            cage = _cage()
            setup_shell.SetupShell(machine=cage, env={'PORT': '3000'})
        self.assertEqual(sorted(cage.env), ['PORT'])


if __name__ == '__main__':
    unittest.main()
