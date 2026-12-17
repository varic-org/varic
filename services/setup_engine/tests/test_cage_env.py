"""What the cage's container is handed by `--env`: a project's secrets by NAME only, and
Varic's own settings (HOME, an exec TMPDIR) by value.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_cage_env -v
"""

from __future__ import annotations

import unittest

from setup_engine import container as setup_container
from setup_engine.home_harness import isolate_module_home
from setup_engine.tests.test_cage import _cage, _enabled, _env_pairs

setUpModule = isolate_module_home


class ExecTmpTest(unittest.TestCase):
    def test_every_command_builds_in_an_exec_tmp_not_the_noexec_slash_tmp(self):
        # A test box: /tmp is noexec, so pip build isolation's numpy .so and `go run` failed and
        # the agent improvised workarounds into the runbook. Then HOME's exec tmpfs (1 GB) was
        # filled by a big pip install (2026-12-10). TMPDIR/GOTMPDIR sit on the project's own
        # disk, in Varic's throwaway folder, and the PATH step makes it before any command runs.
        with _enabled():
            argv = _cage('/srv/checkout').create_argv()
        pairs = {k: v for k, v in _env_pairs(argv) if v is not None}
        self.assertEqual(pairs['TMPDIR'], '/work/app/.varic-scratch/tmp')
        self.assertEqual(pairs['GOTMPDIR'], '/work/app/.varic-scratch/tmp')
        self.assertEqual(pairs['PIP_CACHE_DIR'], '/work/app/.varic-scratch/cache/pip')
        self.assertIn('/srv/checkout:/work/app:rw', ' '.join(argv))
        self.assertIn('mkdir -p "$1" "$3"', setup_container.PATH_SH)
        self.assertEqual(setup_container.scratch('/work/app')[0], '/work/app/.varic-scratch/tmp')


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
            [
                'HOME',
                'TMPDIR',
                'GOTMPDIR',
                'PIP_CACHE_DIR',
                'PYTHONUSERBASE',
                'UV_CACHE_DIR',
                'COREPACK_ENABLE_DOWNLOAD_PROMPT',
                'npm_config_cache',
                'YARN_CACHE_FOLDER',
            ],
        )

    def test_the_value_is_handed_to_podman_through_its_own_environment(self):
        with _enabled():
            spawn = self._cage_with_secret()._spawn_env()
        self.assertEqual(spawn['DATABASE_URL'], 'postgres://app:hunter2@db/app')
        # And the host's own environment is still there, or podman itself would not run.
        self.assertIn('PATH', spawn)
