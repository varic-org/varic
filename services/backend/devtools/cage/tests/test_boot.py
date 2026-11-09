"""boot.py kernel tests (docs/CAGE_DESIGN.md §1.2, §5) — dev-cmd detection, install
command selection, and the honest-fail reason_code classification. No DB, no playwright."""

import json
import os
import socket
import sys
import tempfile
import time
from unittest import mock

from django.test import SimpleTestCase

from .. import boot
from ..boot import PORT
from ..types import (
    REASON_BOOT_TIMEOUT,
    REASON_INSTALL_EGRESS_BLOCKED,
    REASON_INSTALL_FAILED,
    REASON_LOGIN_WALL,
    REASON_NEEDS_BACKEND,
    REASON_NO_DEV_SERVER,
    REASON_OK,
    CageLimits,
    ScreenSpec,
)


def _write(d, name, content):
    with open(os.path.join(d, name), 'w') as f:
        f.write(content)


class DetectDevCmdTest(SimpleTestCase):
    def _pkg(self, d, scripts, deps=None):
        _write(d, 'package.json', json.dumps({'scripts': scripts, 'dependencies': deps or {}}))

    def test_override_wins_and_is_shlex_split(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(
                boot.detect_dev_cmd(d, 'yarn run "start me"', PORT), ['yarn', 'run', 'start me']
            )

    def test_no_package_json_returns_none(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(boot.detect_dev_cmd(d, None, PORT))

    def test_no_dev_or_start_script_returns_none(self):
        with tempfile.TemporaryDirectory() as d:
            self._pkg(d, {'build': 'x'})
            self.assertIsNone(boot.detect_dev_cmd(d, None, PORT))

    def test_vite_gets_port_flags(self):
        with tempfile.TemporaryDirectory() as d:
            self._pkg(d, {'dev': 'vite'}, {'vite': '^5'})
            self.assertEqual(
                boot.detect_dev_cmd(d, None, PORT),
                [
                    'npm',
                    'run',
                    'dev',
                    '--',
                    '--host',
                    '127.0.0.1',
                    '--port',
                    str(PORT),
                    '--strictPort',
                ],
            )

    def test_next_gets_p_flag(self):
        with tempfile.TemporaryDirectory() as d:
            self._pkg(d, {'dev': 'next dev'}, {'next': '^14'})
            self.assertEqual(
                boot.detect_dev_cmd(d, None, PORT),
                ['npm', 'run', 'dev', '--', '-H', '127.0.0.1', '-p', str(PORT)],
            )

    def test_bare_stack_no_port_flags(self):
        with tempfile.TemporaryDirectory() as d:
            self._pkg(d, {'start': 'react-scripts start'}, {'react-scripts': '^5'})
            self.assertEqual(boot.detect_dev_cmd(d, None, PORT), ['npm', 'run', 'start'])


class InstallCmdTest(SimpleTestCase):
    def test_none_without_package_json(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(boot.install_cmd(d))

    def test_pnpm_lock(self):
        with tempfile.TemporaryDirectory() as d:
            _write(d, 'package.json', '{}')
            _write(d, 'pnpm-lock.yaml', '')
            self.assertEqual(
                boot.install_cmd(d), ['corepack', 'pnpm', 'install', '--frozen-lockfile']
            )

    def test_yarn_lock(self):
        with tempfile.TemporaryDirectory() as d:
            _write(d, 'package.json', '{}')
            _write(d, 'yarn.lock', '')
            self.assertEqual(
                boot.install_cmd(d), ['corepack', 'yarn', 'install', '--frozen-lockfile']
            )

    def test_npm_ci_with_lockfile(self):
        with tempfile.TemporaryDirectory() as d:
            _write(d, 'package.json', '{}')
            _write(d, 'package-lock.json', '{}')
            self.assertEqual(boot.install_cmd(d), ['npm', 'ci'])

    def test_npm_install_without_lockfile(self):
        with tempfile.TemporaryDirectory() as d:
            _write(d, 'package.json', '{}')
            self.assertEqual(boot.install_cmd(d), ['npm', 'install'])


class ReasonCopyTest(SimpleTestCase):
    """Was ClassifyDumpTest. Its other four cases pinned `classify_dump` — ok /
    needs_backend on an empty or absent DOM / login_wall on a password field. That
    verdict read the computed-style DOM walk, which only the design twin's capture
    produced, and it died with it (see the note at boot.py's classify_dump site). The
    two codes themselves survive in the §5 taxonomy and still have copy, which is what
    is left to pin here."""

    def test_reason_copy_maps_codes(self):
        self.assertIn('backend', boot.reason_copy(REASON_NEEDS_BACKEND).lower())
        self.assertIn('sign-in', boot.reason_copy(REASON_LOGIN_WALL).lower())
        self.assertTrue(boot.reason_copy('nonsense', 'fallback text'))


class BootServerRingTest(SimpleTestCase):
    """The output ring end-to-end against REAL child processes (hermetic, sys.executable
    only, <2s): the evidence for a dev server that dies instantly must ride the raise."""

    def _boot(self, code):
        with socket.socket() as s:  # an ephemeral free port — nothing may answer the probe
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        with tempfile.TemporaryDirectory() as d:
            srv = boot.BootServer(
                d, [sys.executable, '-c', code], os.environ.copy(), port=port, startup_s=2
            )
            with self.assertRaises(RuntimeError) as ctx:
                srv.__enter__()
        return srv, str(ctx.exception)

    def test_instant_death_raises_rc_and_output(self):
        srv, msg = self._boot('import sys; print("boom: EADDRNOTAVAIL fake"); sys.exit(3)')
        self.assertIn('rc=3', msg)
        self.assertIn('boom: EADDRNOTAVAIL fake', msg)

    def test_ring_bounded_at_200_and_tail_newest(self):
        srv, msg = self._boot('import sys\nfor i in range(250): print(f"line-{i}")\nsys.exit(1)')
        self.assertEqual(len(srv._output), 200)  # oldest 50 evicted
        self.assertNotIn('line-0', srv._output)
        tail = srv.tail(12).splitlines()
        self.assertEqual(len(tail), 12)
        self.assertEqual(tail[-1], 'line-249')  # newest last

    def test_best_error_line_skips_boilerplate(self):
        srv, _ = self._boot(
            'import sys\n'
            'print("Invalid rewrites found in next.config.js")\n'
            'print("ERROR run failed: command exited (1)")\n'
            'sys.exit(1)'
        )
        self.assertEqual(srv.best_error_line(), 'Invalid rewrites found in next.config.js')


def _mock_bootserver():
    srv = mock.MagicMock()
    srv.__enter__.return_value = mock.Mock(url=f'http://localhost:{PORT}/')
    srv.__exit__.return_value = False
    return mock.Mock(return_value=srv)


class RunBootAndCaptureTest(SimpleTestCase):
    """The shared install→boot flow, with BootServer mocked (L1).

    Four cases left with the design twin's renderer (capture.py):
      • `test_capture_timeout_is_boot_timeout_not_cage_error` — a hung PAGE is the page's
        fault, honest boot_timeout, not cage_error.
      • `test_capture_infra_fault_propagates_as_cage_error` — a dead capture browser is OUR
        infra and must propagate as CageError rather than be swallowed by the boot_timeout
        branch (CageError subclasses RuntimeError).
      • `test_capture_wall_passed_to_capture` — limits.capture_wall_s is a shared budget
        across screens and each screen's Playwright wall.
    All three named Playwright behaviour and there is no page read left to have it. The
    surviving half of the claim — that a dev server which never binds is an honest
    boot_timeout carrying real boot_ms and the ring evidence — is
    `test_bootserver_death_reports_real_boot_ms_and_reason` below.
      • `test_empty_screens_is_ok_not_boot_timeout` — "booted, nothing to render ⇒ ok" is
        now the only phase-2 outcome, which is what test_happy_path_ok asserts.
    """

    def _run(self, screens, limits=None):
        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.object(boot, 'install_cmd', return_value=None),
                mock.patch.object(boot, 'BootServer', _mock_bootserver()),
            ):
                return boot.run_boot_and_capture(
                    tmp, ['npm', 'run', 'dev'], screens, {'TMPDIR': tmp}, limits or CageLimits()
                )

    def test_happy_path_ok(self):
        """L1: the server bound ⇒ ok, with no screens rendered either way."""
        r = self._run([ScreenSpec('home', '/')])
        self.assertTrue(r.ok)
        self.assertEqual(r.reason_code, REASON_OK)
        self.assertEqual(r.detected_cmd, ['npm', 'run', 'dev'])
        self.assertEqual(r.screens, [])

    def test_bootserver_death_reports_real_boot_ms_and_reason(self):
        """Instant dev-server death used to report boot_ms 0 (the dataclass default) —
        the failure BootResult must carry the measured boot time + the ring evidence."""
        srv = mock.MagicMock()

        def die(*a, **k):
            time.sleep(0.02)  # a measurable boot attempt, so boot_ms cannot round to 0
            raise RuntimeError(
                'dev server process exited before it came up (rc=1): EADDRNOTAVAIL ::1:5291'
            )

        srv.__enter__.side_effect = die
        srv.__exit__.return_value = False
        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.object(boot, 'install_cmd', return_value=None),
                mock.patch.object(boot, 'BootServer', mock.Mock(return_value=srv)),
            ):
                r = boot.run_boot_and_capture(
                    tmp,
                    ['npm', 'run', 'dev'],
                    [ScreenSpec('home', '/')],
                    {'TMPDIR': tmp},
                    CageLimits(),
                )
        self.assertFalse(r.ok)
        self.assertEqual(r.reason_code, REASON_BOOT_TIMEOUT)
        self.assertIn('EADDRNOTAVAIL', r.reason)
        self.assertGreater(r.boot_ms, 0)


class ClassifyInstallFailureTest(SimpleTestCase):
    """§3.2 tier 3: a proxy 403 (BLOCK_SENTINEL / '403 from proxy') is install_egress_blocked
    (honest, names the host); anything else is install_failed."""

    def test_egress_block_sentinel(self):
        self.assertEqual(
            boot.classify_install_failure('npm ERR! VARIC_EGRESS_BLOCKED: host ...'),
            REASON_INSTALL_EGRESS_BLOCKED,
        )

    def test_403_from_proxy(self):
        self.assertEqual(
            boot.classify_install_failure('Received HTTP code 403 from proxy after CONNECT'),
            REASON_INSTALL_EGRESS_BLOCKED,
        )

    def test_generic_failure_is_install_failed(self):
        self.assertEqual(
            boot.classify_install_failure('ETARGET no matching version'), REASON_INSTALL_FAILED
        )

    def test_empty_is_install_failed(self):
        self.assertEqual(boot.classify_install_failure(''), REASON_INSTALL_FAILED)


class InstallPhaseTest(SimpleTestCase):
    """PHASE 1 (§2.3): detect + install; returns a dict, never raises for repo faults."""

    def test_no_dev_server_when_no_cmd(self):
        with tempfile.TemporaryDirectory() as d:  # empty dir, no package.json
            inst = boot.run_install_phase(d, None, {}, CageLimits())
        self.assertFalse(inst['ok'])
        self.assertEqual(inst['reason_code'], REASON_NO_DEV_SERVER)
        self.assertIsNone(inst['detected_cmd'])

    def test_install_ok_with_no_install_cmd(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(boot, 'install_cmd', return_value=None):
                inst = boot.run_install_phase(d, ['npm', 'run', 'dev'], {}, CageLimits())
        self.assertTrue(inst['ok'])
        self.assertEqual(inst['reason_code'], REASON_OK)
        self.assertEqual(inst['detected_cmd'], ['npm', 'run', 'dev'])

    def test_install_nonzero_egress_block_classified(self):
        with tempfile.TemporaryDirectory() as d:
            with (
                mock.patch.object(boot, 'install_cmd', return_value=['npm', 'ci']),
                mock.patch.object(
                    boot.subprocess,
                    'run',
                    return_value=mock.Mock(returncode=1, stderr='VARIC_EGRESS_BLOCKED: host x'),
                ),
            ):
                inst = boot.run_install_phase(d, ['npm', 'run', 'dev'], {}, CageLimits())
        self.assertFalse(inst['ok'])
        self.assertEqual(inst['reason_code'], REASON_INSTALL_EGRESS_BLOCKED)
        self.assertEqual(inst['detected_cmd'], ['npm', 'run', 'dev'])
