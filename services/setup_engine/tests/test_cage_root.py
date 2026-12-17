"""In the repository's own image the project lives where its code path is, once.

`root` is the agent's project folder in the container: the workdir, the one writable bind of
the workspace, and what every containment check is made against. Unset, it is `/work/app` and
the argv is the one every other test pins.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_cage_root -v
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from unittest import mock

from setup_core.tests.test_compose_app import DJANGO
from setup_engine import cage, container
from setup_engine.home_harness import isolate_module_home
from setup_engine.tests.test_cage import _cage, _enabled, _env_pairs
from setup_engine.tests.test_cage_layout import _volumes

setUpModule = isolate_module_home


class RunArgvRootTest(unittest.TestCase):
    def test_root_is_the_workdir_the_bind_and_the_scratch(self):
        argv = container.run_argv(
            container.Runtime(bin='docker'), image='varic-repo/p1:abc', name='n',
            workspace='/w/1', root='/app', volumes=('/app/node_modules',),
        )  # fmt: skip
        self.assertEqual(argv[argv.index('--workdir') + 1], '/app')
        self.assertEqual(_volumes(argv), ['/w/1:/app:rw', '/app/node_modules'])
        pairs = {k: v for k, v in _env_pairs(argv) if v is not None}
        self.assertEqual(pairs['TMPDIR'], '/app/.varic-scratch/tmp')
        self.assertEqual(pairs['PIP_CACHE_DIR'], '/app/.varic-scratch/cache/pip')
        self.assertNotIn('/work/app', ' '.join(argv))

    def test_every_image_starts_on_sleep_not_its_own_entrypoint(self):
        argv = container.run_argv(
            container.Runtime(bin='podman'), image='i', name='n', workspace='/w'
        )
        self.assertEqual(argv[-4:], ['--entrypoint', 'sleep', 'i', str(container.CONTAINER_WALL_S)])


class CageRootTest(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        with open(os.path.join(self.root, 'docker-compose.yml'), 'w') as fh:
            fh.write(DJANGO)

    def machine(self, **kw):
        with _enabled():
            return _cage(self.root, image='varic-repo/p1:abc', root='/app', **kw)

    def test_mounted_once_at_the_code_path_never_aliased_at_work_app(self):
        m = self.machine(volumes=('/app/node_modules',))
        with _enabled():
            argv = m.create_argv()
        self.assertEqual([v for v in _volumes(argv) if v.endswith(':rw')], [f'{self.root}:/app:rw'])
        self.assertIn('/app/node_modules', _volumes(argv))
        self.assertNotIn('/work/app', ' '.join(argv))

    def test_containment_and_paths_are_against_the_root(self):
        m = self.machine()
        self.assertEqual(m.root, '/app')
        self.assertEqual(m.resolve('staticfiles/x'), '/app/staticfiles/x')
        self.assertEqual(m.display('/app/a/b'), 'a/b')
        with self.assertRaises(ValueError):
            m.resolve('../etc/passwd')
        self.assertEqual(m._exec_argv(['ls'], cwd='')[3], '/app')
        m.write('notes.txt', 'hi')
        with open(os.path.join(self.root, 'notes.txt')) as fh:
            self.assertEqual(fh.read(), 'hi')
        self.assertTrue(m.isdir('.'))
        self.assertEqual(cage.summary(m)['workdir'], '/app')

    def test_where_is_said_as_given(self):
        self.assertEqual(
            self.machine(where="this repository's own image").where, "this repository's own image"
        )
        with _enabled():
            self.assertEqual(_cage(self.root).where, 'the cloud sandbox')

    def test_the_default_cage_is_unchanged(self):
        with _enabled():
            m = _cage(self.root)
            argv = m.create_argv()
        self.assertEqual(m.root, container.WORKDIR)
        self.assertIn(f'{self.root}:/work/app:rw', _volumes(argv))
        self.assertIn(f'{self.root}:/app:rw', _volumes(argv))

    def test_the_started_check_and_path_step_look_at_the_root(self):
        m = self.machine()
        calls = []

        def run(argv, **_kw):
            calls.append(argv)
            return mock.Mock(returncode=0, stdout='x\n', stderr='')

        with mock.patch.object(cage.subprocess, 'run', side_effect=run), _enabled():
            m.start_container()
        ls = next(c for c in calls if 'ls' in c)
        self.assertEqual(ls[-1], '/app')
        path = next(c for c in calls if '-c' in c)
        self.assertEqual(path[-1], '/app/.varic-scratch/tmp')


if __name__ == '__main__':
    unittest.main()


class WallOutlastsAConversationTest(unittest.TestCase):
    def test_the_container_outlives_a_full_message_and_the_idle_wait_after_it(self):
        """At 1800 s the container died at minute 30 while #1211 lets a message run 60: ttyu's
        services and its end check went with it (2026-12-16)."""
        from setup_engine import budget, conversation

        self.assertGreaterEqual(
            container.CONTAINER_WALL_S, 2 * budget.RUN_BUDGET_S + conversation.IDLE_S
        )
