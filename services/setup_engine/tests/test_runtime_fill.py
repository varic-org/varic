"""The fill container and the cage's view of the store, token by token. Structural, like
test_cage: the live proof is a real `docker run` (docs/SETUP_CAGE.md).

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_runtime_fill -v
"""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from unittest import mock

from setup_core import cage_argv
from setup_engine import cage as setup_cage
from setup_engine import container, runtime_fill
from setup_engine.runtime_prep import Prepared
from setup_engine.tests.test_cage import _cage, _enabled, _env_pairs, isolate_module_home

setUpModule = isolate_module_home


def _fill(**kw):
    kw.setdefault('image', 'node:22')
    kw.setdefault('store_dir', '/var/lib/varic-host/runtimes/node_22')
    kw.setdefault('mise_bin', '/opt/varic-host/mise/mise')
    kw.setdefault('build', '/var/lib/varic-host/runtimes/.build/fill-1')
    kw.setdefault('env', {'MISE_YES': '1'})
    kw.setdefault('argv', ['/opt/varic/mise', 'install', '--yes', 'core:node@18.20.8'])
    return runtime_fill.fill_argv(kw.pop('rt', 'docker'), **kw)


def _volumes(argv):
    return [argv[i + 1] for i, t in enumerate(argv) if t == '--volume']


class FillArgvTest(unittest.TestCase):
    def test_hardened_like_the_cage(self):
        argv = _fill()
        shared = cage_argv.hardening_args(pids=runtime_fill.PIDS, mem_mb=runtime_fill.MEMORY_MB,
                                          cpus=runtime_fill.CPUS, tmp_mb=runtime_fill.TMP_MB)  # fmt: skip
        start = argv.index(shared[0])
        self.assertEqual(argv[start : start + len(shared)], shared)
        self.assertEqual(argv[:3], ['docker', 'run', '--rm'])
        self.assertIn('--read-only', argv)

    def test_three_mounts_and_only_the_store_and_scratch_are_writable(self):
        self.assertEqual(
            _volumes(_fill()),
            [
                '/var/lib/varic-host/runtimes/node_22:/opt/varic/runtimes:rw',
                '/opt/varic-host/mise/mise:/opt/varic/mise:ro',
                '/var/lib/varic-host/runtimes/.build/fill-1:/build:rw',
            ],
        )

    def test_the_store_path_is_the_one_the_cage_mounts(self):
        self.assertEqual(
            runtime_fill.runtime_mount('/s/node_22'), ('/s/node_22', runtime_fill.STORE, 'ro')
        )

    def test_user_follows_the_cage_rule(self):
        self.assertEqual(
            _fill(user='998:998')[_fill(user='998:998').index('--user') + 1], '998:998'
        )
        self.assertNotIn('--user', _fill())

    def test_the_cages_network_and_its_dns_rule(self):
        argv = _fill(network='varic-setup-cage', proxy='http://10.0.0.1:8118')
        self.assertEqual(argv[argv.index('--network') + 1], 'varic-setup-cage')
        self.assertNotIn('--dns=none', argv)  # docker rejects it
        self.assertIn('--dns=none', _fill(rt='podman', network='n'))
        self.assertIn('HTTPS_PROXY=http://10.0.0.1:8118', argv)

    def test_the_images_entrypoint_never_runs(self):
        argv = _fill()
        self.assertEqual(argv[argv.index('--entrypoint') + 1], '/opt/varic/mise')
        self.assertEqual(argv[-4:], ['node:22', 'install', '--yes', 'core:node@18.20.8'])
        self.assertEqual(argv[argv.index('--workdir') + 1], '/build/neutral')

    def test_the_image_probe_mounts_nothing(self):
        argv = runtime_fill.probe_argv('docker', image='node:22', script='node -v 2>&1')
        self.assertEqual(_volumes(argv), [])
        self.assertEqual(argv[-3:], ['node:22', '-c', 'node -v 2>&1'])


class CageMountTest(unittest.TestCase):
    """The agent's cage: the store read-only, never writable, by construction."""

    RT = container.Runtime(bin='docker')

    def _argv(self, **kw):
        return container.run_argv(self.RT, image='node:22', name='n', workspace='/w', **kw)

    def test_the_store_is_mounted_read_only_and_the_workspace_is_the_only_rw(self):
        argv = self._argv(mounts=(('/s/node_22', '/opt/varic/runtimes', 'ro'),),
                          extra_env=(('JAVA_HOME', '/opt/varic/runtimes/x'),))  # fmt: skip
        vols = _volumes(argv)
        self.assertEqual(vols, ['/w:/work/app:rw', '/s/node_22:/opt/varic/runtimes:ro'])
        self.assertEqual([v for v in vols if not v.endswith(':ro')], ['/w:/work/app:rw'])
        self.assertIn('JAVA_HOME=/opt/varic/runtimes/x', argv)
        self.assertEqual(
            argv[-4:], ['--entrypoint', 'sleep', 'node:22', str(container.CONTAINER_WALL_S)]
        )

    def test_a_writable_extra_mount_is_refused(self):
        for mode in ('rw', 'z', ''):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self._argv(mounts=(('/s', '/opt/varic/runtimes', mode),))

    def test_no_runtimes_means_todays_argv(self):
        self.assertEqual(self._argv(mounts=(), extra_env=()), self._argv())
        self.assertEqual(Prepared().mounts, [])


class CageRuntimesTest(unittest.TestCase):
    def test_the_runtime_store_is_read_only_and_first_on_every_path(self):
        """R743: the store's runtimes reach the cage read-only, their bin dirs leading every
        command's PATH (after HOME's shims), and no mount but the workspace is writable."""

        prep = Prepared(
            path_prefix=['/opt/varic/runtimes/mise/installs/node/18.20.8/bin'],
            env={'GOTOOLCHAIN': 'local'},
            mounts=[('/var/lib/varic-host/runtimes/node_22', '/opt/varic/runtimes', 'ro')],
        )
        ran = []

        def run(argv, **_kw):
            ran.append(argv)
            out = (
                '/opt/varic/runtimes/mise/installs/node/18.20.8/bin:/usr/local/bin:/usr/bin'
                if 'corepack' in ' '.join(argv)
                else 'x'
            )
            return subprocess.CompletedProcess(argv, 0, out, '')

        with _enabled():
            machine = _cage(tempfile.mkdtemp(), runtimes=prep)
            argv = machine.create_argv()
            with mock.patch.object(setup_cage.subprocess, 'run', side_effect=run):
                machine.start_container()
        vols = [argv[i + 1] for i, t in enumerate(argv) if t == '--volume']
        self.assertEqual(vols[1], '/var/lib/varic-host/runtimes/node_22:/opt/varic/runtimes:ro')
        self.assertEqual([v for v in vols if not v.endswith(':ro')], [vols[0]])
        self.assertTrue(vols[0].endswith(f':{setup_cage.WORKDIR}:rw'))
        self.assertIn(('GOTOOLCHAIN', 'local'), _env_pairs(argv))
        path_sh = next(a for a in ran if 'corepack' in ' '.join(a))
        self.assertTrue(
            path_sh[5].startswith(
                'PATH="/opt/varic/runtimes/mise/installs/node/18.20.8/bin:'
                f'{setup_cage.WORKDIR}/.varic-scratch/py/bin:$PATH"; '
            )
        )
        exec_argv = machine._exec_argv(['node', '-v'], cwd='/work/app')
        self.assertIn(
            f'PATH={setup_cage.container.BIN_DIR}:/opt/varic/runtimes/mise/installs/node/18.20.8/bin:/usr/local/bin:/usr/bin',
            exec_argv,
        )


if __name__ == '__main__':
    unittest.main()
