"""PodmanCageExecutor: the COMMAND we build, before any of it runs (docs/CAGE_DESIGN.md
§2.3, §2.5, §3.1). The live Podman boot and the actual netns egress block are deferred to
the Linux+Podman hard gate; here subprocess is mocked and the argv IS the assertion.

Every §2.5 hardening flag on both phases, the RO checkout, the work volume writable in both
phases (never `:ro`, never `:O` — a rootless overlay under runsc presented an EMPTY /work on
the box and hid phase 1's install from phase 2), the scrubbed env passed as -e flags rather
than inherited from os.environ, and the two-phase network policy: phase 1 on the proxy
netns with --dns=none so it cannot resolve its way around the proxy, phase 2 on the ISOLATED
internal network — not `--network=none`, which under runsc leaves no usable loopback for the
dev server to bind to at all.

`RunPodmanCwdTest` is the smallest and most expensive lesson in the family: rootless podman
re-execs in a user namespace and dies with 'cannot chdir' when the INHERITED cwd is
unreadable to the mapped user, so every boot launched from /root failed as an opaque
cage_error until _run_podman started pinning a world-readable cwd.

The two-phase FLOW is test_podman_flow; the copy-out is test_podman_copyout.
"""

import os
from unittest import mock

from django.test import SimpleTestCase

from .. import podman
from ..podman import PodmanCageExecutor, TwoPhaseNetworkPolicy
from ..scrubbed_env import build_scrubbed_env
from ..types import CageLimits


def _argv(phase='capture', **kw):
    ex = PodmanCageExecutor(image='varic-cage:test')
    env = build_scrubbed_env(None)
    return ex.build_podman_argv(
        phase, '/checkout', '/out', '/work', '/out/_spec.json', env, CageLimits(**kw)
    ), env


class ArgvHardeningTest(SimpleTestCase):
    def test_all_section_2_5_flags_present_both_phases(self):
        for phase in ('install', 'capture'):
            argv, _ = _argv(phase)
            s = ' '.join(argv)
            for flag in (
                '--cap-drop=ALL',
                '--security-opt=no-new-privileges',
                '--read-only',
                '--pids-limit',
                '--memory',
                '--memory-swap',
                '--cpus',
                '--tmpfs',
                '--stop-timeout',
                '--timeout',
            ):
                self.assertIn(flag, s, f'{phase}: missing hardening flag {flag}')

    def test_runtime_flag_only_for_nondefault(self):
        # gVisor (boot box) → --runtime runsc is emitted.
        for phase in ('install', 'capture'):
            argv, _ = _argv(phase, runtime='runsc')
            self.assertEqual(argv[argv.index('--runtime') + 1], 'runsc')
        # Default/runc/crun/'' → NO --runtime: the podman-remote client used by `podman
        # machine` (dev-grade) rejects the flag, and the host's configured default is correct.
        for rt in ('', 'runc', 'crun', 'default'):
            for phase in ('install', 'capture'):
                argv, _ = _argv(phase, runtime=rt)
                self.assertNotIn('--runtime', argv, f'{phase} runtime={rt!r} must omit --runtime')

    def test_resource_caps_wire_limits(self):
        argv, _ = _argv('install', mem_mb=1024, cpus=1.5, pids=256)
        self.assertEqual(argv[argv.index('--memory') + 1], '1024m')
        self.assertEqual(argv[argv.index('--memory-swap') + 1], '1024m')  # swap off
        self.assertEqual(argv[argv.index('--cpus') + 1], '1.5')
        self.assertEqual(argv[argv.index('--pids-limit') + 1], '256')

    def test_checkout_mounted_read_only_both_phases(self):
        for phase in ('install', 'capture'):
            argv, _ = _argv(phase)
            self.assertIn('/checkout:/checkout:ro', argv)

    def test_work_volume_writable_both_phases_never_ro_or_overlay(self):
        # The SHARED per-boot work volume is WRITABLE in both phases: phase 1 writes
        # node_modules, phase 2 needs in-tree dev-server caches (.next/, .vite/deps) or the
        # boot EROFS's and looks like boot_timeout. NOT `:ro`, and NOT `:O` — a rootless
        # overlay under runsc presented an EMPTY /work on the box (2026-07-25), hiding phase
        # 1's install from phase 2. Isolation for phase 2 is `--network=none` + the per-boot
        # dir being destroyed after the boot, not the mount mode.
        self.assertIn('/work:/work:rw', _argv('install')[0])
        self.assertIn('/work:/work:rw', _argv('capture')[0])
        self.assertNotIn('/work:/work:O', _argv('capture')[0])
        self.assertNotIn('/work:/work:ro', _argv('capture')[0])

    def test_out_writable_both_phases(self):
        for phase in ('install', 'capture'):
            self.assertIn('/out:/out:rw', _argv(phase)[0])

    def test_no_privileged_or_device_or_env_host(self):
        for phase in ('install', 'capture'):
            s = ' '.join(_argv(phase)[0])
            self.assertNotIn('--privileged', s)
            self.assertNotIn('--device', s)
            self.assertNotIn('--env-host', s)

    def test_scrubbed_env_passed_as_e_flags_not_os_environ_both_phases(self):
        for phase in ('install', 'capture'):
            argv, env = _argv(phase)
            for k, v in env.items():
                self.assertIn(f'{k}={v}', argv)
        with mock.patch.dict(os.environ, {'VARIC_GIT_TOKEN': 'leak', 'POSTGRES_PASSWORD': 'pw'}):
            argv2, _ = _argv('install')
        joined = ' '.join(argv2)
        self.assertNotIn('VARIC_GIT_TOKEN', joined)
        self.assertNotIn('leak', joined)
        self.assertNotIn('POSTGRES_PASSWORD', joined)

    def test_entrypoint_carries_phase(self):
        self.assertEqual(
            _argv('install')[0][-5:],
            ['python', '-m', 'devtools.cage.cage_entrypoint', '--phase', 'install'],
        )
        self.assertEqual(
            _argv('capture')[0][-5:],
            ['python', '-m', 'devtools.cage.cage_entrypoint', '--phase', 'capture'],
        )


class RunPodmanCwdTest(SimpleTestCase):
    """LIVE-FOUND (2026-07-25, uat box): rootless podman re-execs in a user namespace and
    dies with 'cannot chdir to <cwd>: Permission denied' when the INHERITED cwd is
    unreadable to the mapped user — every boot launched from /root (celery under systemd,
    an ssh shell) failed as an opaque cage_error. _run_podman must therefore pin a
    world-readable cwd; every path in argv is absolute, so the cwd carries no meaning."""

    def test_run_podman_pins_a_readable_cwd(self):
        ex = PodmanCageExecutor(image='varic-cage:test')
        with mock.patch('devtools.cage.podman.subprocess.run') as run:
            run.return_value = mock.Mock(returncode=0, stdout='', stderr='')
            ex._run_podman([ex.podman_bin, 'version'], timeout=5)
        cwd = run.call_args.kwargs.get('cwd')
        self.assertTrue(cwd, 'cwd must be pinned (rootless podman chdir trap)')
        self.assertTrue(os.path.isdir(cwd))
        self.assertTrue(os.access(cwd, os.R_OK | os.X_OK))


class NetworkPolicyTest(SimpleTestCase):
    """§2.3/§3.1: phase 1 = proxy-only netns (no default route, no own DNS); phase 2 = network=none."""

    def test_phase1_on_egress_network_no_dns_not_network_none(self):
        argv = _argv('install')[0]
        self.assertIn('--network', argv)
        self.assertEqual(argv[argv.index('--network') + 1], podman.EGRESS_NETWORK)
        self.assertIn('--dns=none', argv)  # can't resolve → can't bypass the proxy
        self.assertNotIn('--network=none', argv)  # phase 1 DOES have (restricted) egress

    def test_phase2_is_the_isolated_internal_network(self):
        # NOT --network=none: under runsc a none-netns has no usable loopback, so the dev
        # server can't bind at all (live 2026-07-25). An --internal network gives a real
        # stack with loopback but no default route + no DNS ⇒ egress still impossible.
        argv = _argv('capture')[0]
        self.assertEqual(argv[argv.index('--network') + 1], podman.ISOLATED_NETWORK)
        self.assertIn('--dns=none', argv)  # can't resolve ⇒ can't route out
        self.assertNotIn('--network=none', argv)
        self.assertNotIn(podman.EGRESS_NETWORK, ' '.join(argv))  # never the proxy net

    def test_policy_methods(self):
        p = TwoPhaseNetworkPolicy(egress_network='custom-net')
        self.assertEqual(p.install_args(), ['--network', 'custom-net', '--dns=none'])
        self.assertEqual(p.capture_args(), ['--network', podman.ISOLATED_NETWORK, '--dns=none'])

    def test_default_policy_is_two_phase(self):
        self.assertIsInstance(PodmanCageExecutor().network_policy, TwoPhaseNetworkPolicy)
