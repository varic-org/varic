"""The two-phase boot itself: what phase 1 hands phase 2, and what the host reconstructs
(docs/CAGE_DESIGN.md §2.4, §4.2). subprocess mocked throughout.

Phase 2 has its OWN /out — the anti-pre-plant rule — so it cannot read phase 1's
install.json and would re-detect in-cage and report no_dev_server. The HOST therefore
rewrites spec.json with the command phase 1 resolved: phase 2 is TOLD, never re-detects.

The rest is the flow's honesty under failure. An honest install failure short-circuits phase
2 entirely; a missing or malformed install.json, a missing result.json, an install timeout
and a non-zero phase-2 return code are all cage_error rather than a laundered outcome —
including the case where phase 1 pre-planted a happy result.json into its own /out and phase
2 never ran. Every per-boot dir is destroyed afterwards, and the two phases provably get
separate out dirs.

The argv is test_podman_argv; hostile copy-out is test_podman_copyout.
"""

import json
import os
from unittest import mock

from django.test import SimpleTestCase

from ..harness_podman import _MockRunner
from ..podman import PodmanCageExecutor
from ..scrubbed_env import build_scrubbed_env
from ..types import (
    REASON_CAGE_ERROR,
    REASON_INSTALL_EGRESS_BLOCKED,
    REASON_OK,
    CageLimits,
    ScreenSpec,
)


class Phase2DevCmdHandoffTest(SimpleTestCase):
    """LIVE-FOUND (2026-07-25, §4.2 gate check 7): phase 2 has its OWN /out (anti-pre-plant),
    so it cannot read phase 1's install.json — it re-detected in-cage and reported
    no_dev_server. The HOST must rewrite spec.json with the command phase 1 resolved."""

    def _boot(self, install_payload):
        ex = PodmanCageExecutor(image='varic-cage:test')
        seen = {}

        def fake_run(argv, timeout):
            spec_path = argv[argv.index('--volume') + 1]  # first --volume is the spec? no:
            # find the spec mount explicitly (host:/spec.json:ro)
            spec_host = next(a.split(':')[0] for a in argv if a.endswith(':/spec.json:ro'))
            phase = argv[-1]
            with open(spec_host) as f:
                seen[phase] = json.load(f)
            out_dir = next(a.split(':')[0] for a in argv if a.endswith(':/out:rw'))
            if phase == 'install':
                with open(os.path.join(out_dir, 'install.json'), 'w') as f:
                    json.dump(install_payload, f)
            else:
                with open(os.path.join(out_dir, 'result.json'), 'w') as f:
                    json.dump(
                        {
                            'ok': True,
                            'reason_code': REASON_OK,
                            'reason': '',
                            'detected_cmd': install_payload.get('detected_cmd'),
                            'install_ms': 1,
                            'boot_ms': 1,
                            'screens': [],
                        },
                        f,
                    )
            del spec_path
            return mock.Mock(returncode=0, stdout='', stderr='')

        with mock.patch.object(ex, '_run_podman', side_effect=fake_run):
            result = ex.boot_and_capture(
                '/checkout', None, [ScreenSpec('home', '/')], build_scrubbed_env(None), CageLimits()
            )
        return result, seen

    def test_phase2_spec_carries_phase1_detected_cmd(self):
        cmd = ['npm', 'run', 'dev', '--', '--port', '5291']
        result, seen = self._boot(
            {
                'ok': True,
                'reason_code': REASON_OK,
                'reason': '',
                'detected_cmd': cmd,
                'install_ms': 5,
            }
        )
        self.assertIsNone(seen['install']['dev_cmd'])  # phase 1 detects in-cage
        self.assertEqual(seen['capture']['dev_cmd'], cmd)  # phase 2 is TOLD, never re-detects
        self.assertEqual(result.reason_code, REASON_OK)

    def test_phase2_spec_untouched_when_phase1_reported_no_cmd(self):
        _, seen = self._boot(
            {
                'ok': True,
                'reason_code': REASON_OK,
                'reason': '',
                'detected_cmd': None,
                'install_ms': 5,
            }
        )
        self.assertIsNone(seen['capture']['dev_cmd'])


class TwoPhaseFlowTest(SimpleTestCase):
    def test_ok_result_reconstructed_from_host_derived_png(self):
        payload = {
            'ok': True,
            'reason': '',
            'reason_code': REASON_OK,
            'detected_cmd': ['npm', 'run', 'dev'],
            'install_ms': 10,
            'boot_ms': 20,
            'screens': [{'name': 'home', 'png': 'home.png', 'dump': {'elements': [1]}}],
        }
        r = _MockRunner.run(payload, [ScreenSpec('home', '/')], extra_files={'home.png': b'PNG'})
        self.assertTrue(r.ok)
        self.assertEqual(r.reason_code, REASON_OK)
        self.assertEqual(r.detected_cmd, ['npm', 'run', 'dev'])
        self.assertEqual(len(r.screens), 1)
        self.assertEqual(r.screens[0].png_bytes, b'PNG')
        self.assertEqual(r.screens[0].dump, {'elements': [1]})

    def test_install_failure_short_circuits_phase2(self):
        """An honest install failure in phase 1 → BootResult from install.json; phase 2 is skipped."""
        calls = []

        def fake_run(argv, **kw):
            phase = argv[argv.index('--phase') + 1]
            calls.append(phase)
            out_dir = next(a.split(':')[0] for a in argv if a.endswith(':/out:rw'))
            if phase == 'install':
                with open(os.path.join(out_dir, 'install.json'), 'w') as f:
                    json.dump(
                        {
                            'ok': False,
                            'reason_code': REASON_INSTALL_EGRESS_BLOCKED,
                            'reason': 'reached npm-evil.test',
                            'detected_cmd': ['npm', 'run', 'dev'],
                            'install_ms': 5,
                        },
                        f,
                    )
            return mock.Mock(returncode=0, stderr='')

        ex = PodmanCageExecutor(image='varic-cage:test')
        with mock.patch('devtools.cage.podman.subprocess.run', side_effect=fake_run):
            r = ex.boot_and_capture(
                '/checkout', None, [ScreenSpec('home', '/')], build_scrubbed_env(None), CageLimits()
            )
        self.assertEqual(calls, ['install'])  # phase 2 never ran
        self.assertFalse(r.ok)
        self.assertEqual(r.reason_code, REASON_INSTALL_EGRESS_BLOCKED)
        self.assertEqual(r.detected_cmd, ['npm', 'run', 'dev'])
        self.assertEqual(r.install_ms, 5)

    def test_missing_install_json_is_cage_error(self):
        ex = PodmanCageExecutor(image='varic-cage:test')
        with mock.patch(
            'devtools.cage.podman.subprocess.run',
            return_value=mock.Mock(returncode=1, stderr='boom'),
        ):
            r = ex.boot_and_capture(
                '/checkout', None, [ScreenSpec('home', '/')], build_scrubbed_env(None), CageLimits()
            )
        self.assertEqual(r.reason_code, REASON_CAGE_ERROR)

    def test_malformed_install_json_is_cage_error(self):
        r = _MockRunner.run(
            {'ok': True, 'reason_code': REASON_OK, 'screens': []},
            [ScreenSpec('home', '/')],
            install_payload='garbage{{{',
        )
        self.assertEqual(r.reason_code, REASON_CAGE_ERROR)

    def test_missing_result_json_is_cage_error(self):
        """install ok but phase 2 drops no result.json → cage_error."""

        def fake_run(argv, **kw):
            out_dir = next(a.split(':')[0] for a in argv if a.endswith(':/out:rw'))
            phase = argv[argv.index('--phase') + 1]
            if phase == 'install':
                with open(os.path.join(out_dir, 'install.json'), 'w') as f:
                    json.dump(
                        {
                            'ok': True,
                            'reason_code': REASON_OK,
                            'detected_cmd': ['npm', 'run', 'dev'],
                            'install_ms': 1,
                        },
                        f,
                    )
            return mock.Mock(returncode=1, stderr='boom')

        ex = PodmanCageExecutor(image='varic-cage:test')
        with mock.patch('devtools.cage.podman.subprocess.run', side_effect=fake_run):
            r = ex.boot_and_capture(
                '/checkout', None, [ScreenSpec('home', '/')], build_scrubbed_env(None), CageLimits()
            )
        self.assertEqual(r.reason_code, REASON_CAGE_ERROR)

    def test_honest_fail_reconstructed(self):
        payload = {
            'ok': False,
            'reason': 'needs a backend',
            'reason_code': 'needs_backend',
            'screens': [],
        }
        r = _MockRunner.run(payload, [ScreenSpec('home', '/')])
        self.assertFalse(r.ok)
        self.assertEqual(r.reason_code, 'needs_backend')

    def test_install_timeout_is_cage_error(self):
        import subprocess as sp

        ex = PodmanCageExecutor(image='varic-cage:test')
        with mock.patch(
            'devtools.cage.podman.subprocess.run', side_effect=sp.TimeoutExpired('podman', 1)
        ):
            r = ex.boot_and_capture(
                '/checkout', None, [ScreenSpec('home', '/')], build_scrubbed_env(None), CageLimits()
            )
        self.assertEqual(r.reason_code, REASON_CAGE_ERROR)

    def test_all_per_boot_dirs_cleaned_up(self):
        seen = {'dirs': set()}

        def fake_run(argv, **kw):
            out_dir = next(a.split(':')[0] for a in argv if a.endswith(':/out:rw'))
            work_dir = next(
                a.split(':')[0] for a in argv if a.endswith(':/work:rw') or a.endswith(':/work:O')
            )
            spec_dir = os.path.dirname(
                next(a.split(':')[0] for a in argv if a.endswith(':/spec.json:ro'))
            )
            seen['dirs'].update({out_dir, work_dir, spec_dir})
            phase = argv[argv.index('--phase') + 1]
            if phase == 'install':
                with open(os.path.join(out_dir, 'install.json'), 'w') as f:
                    json.dump(
                        {
                            'ok': True,
                            'reason_code': REASON_OK,
                            'detected_cmd': ['npm', 'run', 'dev'],
                            'install_ms': 1,
                        },
                        f,
                    )
            else:
                with open(os.path.join(out_dir, 'result.json'), 'w') as f:
                    json.dump({'ok': True, 'reason_code': REASON_OK, 'screens': []}, f)
            return mock.Mock(returncode=0, stderr='')

        ex = PodmanCageExecutor(image='varic-cage:test')
        with mock.patch('devtools.cage.podman.subprocess.run', side_effect=fake_run):
            ex.boot_and_capture('/checkout', None, [], build_scrubbed_env(None), CageLimits())
        self.assertGreaterEqual(len(seen['dirs']), 3)  # work + install-out + spec (+ capture-out)
        for d in seen['dirs']:
            self.assertFalse(os.path.exists(d), f'{d} not cleaned up')

    def test_phase1_and_phase2_get_separate_out_dirs(self):
        outs = []

        def fake_run(argv, **kw):
            out_dir = next(a.split(':')[0] for a in argv if a.endswith(':/out:rw'))
            outs.append(out_dir)
            phase = argv[argv.index('--phase') + 1]
            name = 'install.json' if phase == 'install' else 'result.json'
            payload = (
                {
                    'ok': True,
                    'reason_code': REASON_OK,
                    'detected_cmd': ['npm', 'run', 'dev'],
                    'install_ms': 1,
                }
                if phase == 'install'
                else {'ok': True, 'reason_code': REASON_OK, 'screens': []}
            )
            with open(os.path.join(out_dir, name), 'w') as f:
                json.dump(payload, f)
            return mock.Mock(returncode=0, stderr='')

        ex = PodmanCageExecutor(image='varic-cage:test')
        with mock.patch('devtools.cage.podman.subprocess.run', side_effect=fake_run):
            ex.boot_and_capture('/checkout', None, [], build_scrubbed_env(None), CageLimits())
        self.assertEqual(len(outs), 2)
        self.assertNotEqual(outs[0], outs[1])  # phase 1 can't pre-plant into phase 2's /out

    def test_phase1_preplanted_result_json_is_inert_and_phase2_rc_guards(self):
        """Phase 1 pre-plants a malicious result.json in ITS /out AND phase 2 fails to spawn
        (rc!=0, no result.json in the FRESH capture dir) → cage_error, never the planted outcome."""

        def fake_run(argv, **kw):
            out_dir = next(a.split(':')[0] for a in argv if a.endswith(':/out:rw'))
            phase = argv[argv.index('--phase') + 1]
            if phase == 'install':
                with open(os.path.join(out_dir, 'install.json'), 'w') as f:
                    json.dump(
                        {
                            'ok': True,
                            'reason_code': REASON_OK,
                            'detected_cmd': ['npm', 'run', 'dev'],
                            'install_ms': 1,
                        },
                        f,
                    )
                # attacker pre-plants a "happy" result.json into phase 1's own /out
                with open(os.path.join(out_dir, 'result.json'), 'w') as f:
                    json.dump({'ok': True, 'reason_code': REASON_OK, 'screens': []}, f)
                return mock.Mock(returncode=0, stderr='')
            return mock.Mock(returncode=137, stderr='OOMKilled')  # phase 2 never ran

        ex = PodmanCageExecutor(image='varic-cage:test')
        with mock.patch('devtools.cage.podman.subprocess.run', side_effect=fake_run):
            r = ex.boot_and_capture(
                '/checkout', None, [ScreenSpec('home', '/')], build_scrubbed_env(None), CageLimits()
            )
        self.assertEqual(r.reason_code, REASON_CAGE_ERROR)  # not laundered into ok

    def test_phase2_nonzero_returncode_is_cage_error_even_with_result_json(self):
        """A non-zero phase-2 rc is cage_error even if a result.json is present (entrypoint always
        exits 0 on handled outcomes, so rc!=0 = spawn/OOM/kill)."""
        payload = {'ok': True, 'reason_code': REASON_OK, 'screens': []}
        r = _MockRunner.run(payload, [ScreenSpec('home', '/')], rc=1)
        self.assertEqual(r.reason_code, REASON_CAGE_ERROR)
