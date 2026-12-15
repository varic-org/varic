"""The container runtime seam: docker and podman are both first class, and the four
things that are cheap to get right now and expensive to get right later.

Every assertion here is backed by a LIVE measurement, not by a preference:

  * **equivalent hardening** -- the one place a divergence between the two runtimes is a
    silently weaker cage. Nothing may be dropped for docker because "podman does it by
    default"; the argv is the contract.
  * **the workspace is keyed by WORK ID** (`worker-architecture-plan.md` §5 trap 1). Keyed
    by project instead, a second worktree of the same repo overwrites the first and every
    path in the engine has to be rewritten to unpick it. N>1 stays a config change only
    while this holds.
  * **`--user <uid>:<gid>`** -- measured on an Ubuntu 22.04 worker box 2026-09-24: rootful docker writes
    `node_modules` into the bind-mounted workspace as ROOT. The non-root agent then cannot
    delete the worktree and the next run cannot write into it. It presents as a permissions
    bug days later. The Hetzner proof got away with it by luck (node:18's default uid).
  * **`npm_config_cache` off the read-only root** -- measured on both boxes: the default is
    `$HOME/.npm`, and with `--read-only` the install fails in a way that reads like a broken
    sandbox rather than a missing env var.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_container -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from setup_core import cage_argv
from setup_engine import container
from setup_engine.home_harness import isolate_home


def _argv(bin_name, **over):
    kw = {
        'image': 'node:22',
        'name': 'varic-setup-7',
        'workspace': '/srv/ws',
        'user': '1001:1001',
    }
    kw.update(over)
    return container.run_argv(container.Runtime(bin=bin_name), **kw)


class TestRuntime(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_docker_and_podman_emit_equivalent_hardening(self):
        """Same inputs, same cage. Only argv[0] -- the binary -- may differ."""
        docker, podman = _argv('docker'), _argv('podman')
        self.assertEqual(docker[0], 'docker')
        self.assertEqual(podman[0], 'podman')
        self.assertEqual(docker[1:], podman[1:], 'the two runtimes built different cages')

        for token in cage_argv.hardening_args(
            pids=container.PIDS,
            mem_mb=container.MEMORY_MB,
            cpus=container.CPUS,
            tmp_mb=container.TMP_MB,
        ):
            self.assertIn(token, docker)
            self.assertIn(token, podman)

    def test_the_one_documented_divergence_is_dns_none_and_only_that(self):
        """`--dns=none` is podman-only: docker has no equivalent, so it is dropped rather
        than passed and rejected. It is an OPTIONAL knob -- the default path (no egress
        network) is byte-identical on both, which is what the test above pins."""
        docker = _argv('docker', network='varic-egress')
        podman = _argv('podman', network='varic-egress')
        self.assertIn('--dns=none', podman)
        self.assertNotIn('--dns=none', docker)
        self.assertEqual([t for t in podman if t != '--dns=none'][1:], docker[1:])
        # The network itself is NOT dropped: docker supports `--internal` on a user-defined
        # bridge, so the wall still exists -- only the DNS switch is missing.
        self.assertIn('varic-egress', docker)

    def test_gvisor_is_optional_and_absent_by_default(self):
        """A plain-docker box must work. gVisor is a deployment's choice, never a floor."""
        self.assertNotIn('--runtime', _argv('docker'))
        self.assertIn('--runtime', _argv('podman', oci_runtime='runsc'))
        self.assertIn('runsc', _argv('podman', oci_runtime='runsc'))

    def test_workspace_path_is_keyed_by_work_id_not_project_id(self):
        a = container.workspace_path('/var/lib/varic', project_id=12, work_id=100)
        b = container.workspace_path('/var/lib/varic', project_id=12, work_id=101)
        self.assertNotEqual(a, b, 'two units of one project share a workspace')
        self.assertIn('100', a)
        self.assertIn('101', b)
        # Same repo, so the mirror they fetch from IS shared -- that is the point of the
        # project segment. Only the worktree is per unit.
        self.assertEqual(os.path.dirname(os.path.dirname(a)), os.path.dirname(os.path.dirname(b)))
        self.assertTrue(container.mirror_path('/var/lib/varic', project_id=12).endswith('.git'))

    def test_container_name_is_keyed_by_work_id_too(self):
        """`<runtime> rm --force <name>` on the second unit would kill the first."""
        a = container.container_name('setup', project_id=12, work_id=100)
        b = container.container_name('setup', project_id=12, work_id=101)
        self.assertNotEqual(a, b)
        self.assertTrue(a.startswith('varic-setup-'))

    def test_argv_pins_the_container_user_to_the_agent_uid(self):
        argv = _argv('docker', user='1001:1001')
        self.assertIn('--user', argv)
        self.assertEqual(argv[argv.index('--user') + 1], '1001:1001')

    def test_no_user_means_no_flag_rather_than_a_guess(self):
        """The desktop never containerises (D4) and a deployment may run rootless podman,
        where the userns already maps the host user. An empty value emits nothing rather
        than inventing a uid."""
        self.assertNotIn('--user', _argv('docker', user=''))

    def test_npm_cache_is_redirected_off_the_read_only_root(self):
        argv = _argv('docker')
        self.assertIn('--read-only', argv)
        cache = dict(
            tok.split('=', 1)
            for tok in argv
            if tok.startswith(('npm_config_cache=', 'HOME=', 'YARN_CACHE_FOLDER='))
        )
        self.assertEqual(cache['npm_config_cache'], container.NPM_CACHE)
        # Under a tmpfs, so it is writable AND leaves nothing on the box afterwards.
        tmpfs = [argv[i + 1] for i, tok in enumerate(argv) if tok == '--tmpfs']
        self.assertTrue(
            any(container.NPM_CACHE.startswith(m.split(':', 1)[0]) for m in tmpfs),
            f'{container.NPM_CACHE} is not under any tmpfs: {tmpfs}',
        )
        self.assertTrue(
            any(cache['HOME'].startswith(m.split(':', 1)[0]) for m in tmpfs),
            f'HOME {cache["HOME"]} is not under any tmpfs: {tmpfs}',
        )

    def test_the_workspace_is_the_only_bind_mount(self):
        argv = _argv('docker')
        mounts = [argv[i + 1] for i, tok in enumerate(argv) if tok == '--volume']
        self.assertEqual(mounts, [f'/srv/ws:{container.WORKDIR}:rw'])


class TestDetect(unittest.TestCase):
    """Resolved by PROBING, never from a config string: a box reports what it measured."""

    def setUp(self):
        isolate_home(self)

    def _run(self, answers):
        class Done:
            def __init__(self, rc, out):
                self.returncode, self.stdout, self.stderr = rc, out, ''

        def run(argv, **_kw):
            key = os.path.basename(argv[0])
            if key not in answers:
                raise FileNotFoundError(key)
            return Done(0, answers[key])

        return run

    def test_podman_is_preferred_when_both_exist(self):
        rt = container.detect(run=self._run({'podman': 'podman version 4.9.3', 'docker': 'x'}))
        self.assertEqual(rt.bin, 'podman')
        self.assertIn('4.9.3', rt.version)
        self.assertTrue(rt.rootless, 'podman is rootless by default')

    def test_plain_docker_is_enough(self):
        rt = container.detect(run=self._run({'docker': 'Docker version 28.4.0, build abc'}))
        self.assertEqual(rt.bin, 'docker')
        self.assertIn('28.4.0', rt.version)
        self.assertFalse(rt.rootless)

    def test_no_runtime_is_none_rather_than_a_default(self):
        """A box with no runtime must refuse work and SAY so, not fail on the first argv."""
        self.assertIsNone(container.detect(run=self._run({})))


if __name__ == '__main__':
    unittest.main()
