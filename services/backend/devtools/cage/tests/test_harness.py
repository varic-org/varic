"""Harness tests (docs/CAGE_DESIGN.md §4, §8) — basket resolution + reason_code counting.
No network (git clone not exercised), no DB."""

import io
import json
import os
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from django.test import SimpleTestCase

from .. import harness
from ..types import REASON_CAGE_ERROR, REASON_OK


class ResolveEntriesTest(SimpleTestCase):
    def test_directory_of_checkouts(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ('app-a', 'app-b'):
                os.makedirs(os.path.join(d, name))
                with open(os.path.join(d, name, 'package.json'), 'w') as f:
                    f.write('{}')
            os.makedirs(os.path.join(d, 'not-a-repo'))  # no package.json → skipped
            entries = harness._resolve_entries(d)
        names = sorted(e['name'] for e in entries)
        self.assertEqual(names, ['app-a', 'app-b'])
        self.assertEqual(entries[0]['screens'], [{'name': 'home', 'route': '/'}])

    def test_basket_json_path_entries(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, 'checkouts', 'acme'))
            manifest = [
                {
                    'name': 'acme',
                    'path': 'checkouts/acme',
                    'screens': [{'name': 'dash', 'route': '/dashboard'}],
                }
            ]
            with open(os.path.join(d, 'basket.json'), 'w') as f:
                json.dump(manifest, f)
            entries = harness._resolve_entries(d)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]['name'], 'acme')
        self.assertEqual(entries[0]['checkout'], os.path.join(d, 'checkouts', 'acme'))
        self.assertEqual(entries[0]['screens'], [{'name': 'dash', 'route': '/dashboard'}])


def _mock_result(code, reason='', boot_ms=0, install_ms=0):
    return mock.Mock(reason_code=code, reason=reason, boot_ms=boot_ms, install_ms=install_ms)


class RunEntryAndCountTest(SimpleTestCase):
    def test_run_entry_returns_reason_code(self):
        ex = mock.Mock()
        ex.boot_and_capture.return_value = _mock_result(REASON_OK)
        det = harness._run_entry(
            ex, {'name': 'x', 'checkout': '/c', 'screens': [{'name': 'home', 'route': '/'}]}, 'runc'
        )
        self.assertEqual(det['code'], REASON_OK)

    def test_run_entry_exception_is_cage_error(self):
        ex = mock.Mock()
        ex.boot_and_capture.side_effect = RuntimeError('boom')
        with redirect_stderr(io.StringIO()):
            det = harness._run_entry(ex, {'name': 'x', 'checkout': '/c', 'screens': []}, 'runc')
        self.assertEqual(det['code'], REASON_CAGE_ERROR)
        self.assertIn('boom', det['reason'])

    def test_run_entry_carries_reason_and_timings(self):
        ex = mock.Mock()
        ex.boot_and_capture.return_value = _mock_result(
            'boot_timeout',
            reason="The dev server didn't come up in time. — EADDRNOTAVAIL ::1:5291",
            boot_ms=1234,
            install_ms=456,
        )
        det = harness._run_entry(ex, {'name': 'x', 'checkout': '/c', 'screens': []}, 'runc')
        self.assertIn('EADDRNOTAVAIL', det['reason'])
        self.assertEqual(det['boot_ms'], 1234)
        self.assertEqual(det['install_ms'], 456)

    def test_boot_success_pct_counts_honest_outcomes(self):
        """5 entries: 3 honest (ok/login_wall/needs_backend) + 2 cage_error → 60%."""
        codes = iter(['ok', 'login_wall', 'needs_backend', 'cage_error', 'cage_error'])
        ex = mock.Mock()
        ex.boot_and_capture.side_effect = lambda *a, **k: _mock_result(next(codes))
        with tempfile.TemporaryDirectory() as d:
            for i in range(5):
                os.makedirs(os.path.join(d, f'r{i}'))
                with open(os.path.join(d, f'r{i}', 'package.json'), 'w') as f:
                    f.write('{}')
            argv = [d, '--json']
            with (
                mock.patch('devtools.cage.harness.get_executor', return_value=ex),
                mock.patch('sys.argv', ['harness', *argv]),
                mock.patch('builtins.print') as pr,
            ):
                harness.main()
        out = json.loads(pr.call_args[0][0])
        self.assertEqual(out['total'], 5)
        self.assertEqual(out['honest'], 3)
        self.assertEqual(out['boot_success_pct'], 60.0)

    def test_json_payload_adds_details_and_keeps_results_shape(self):
        """The pinned {name: code} results key is untouched; the additive details key
        carries reason/boot_ms/install_ms per entry (what hard_gate._c7 surfaces)."""
        ex = mock.Mock()
        ex.boot_and_capture.return_value = _mock_result(
            'boot_timeout',
            reason="The dev server didn't come up in time. — EADDRNOTAVAIL ::1:5291",
            boot_ms=987,
            install_ms=65,
        )
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, 'vite-canary'))
            with open(os.path.join(d, 'vite-canary', 'package.json'), 'w') as f:
                f.write('{}')
            with (
                mock.patch('devtools.cage.harness.get_executor', return_value=ex),
                mock.patch('sys.argv', ['harness', d, '--json']),
                mock.patch('builtins.print') as pr,
            ):
                harness.main()
        out = json.loads(pr.call_args[0][0])
        self.assertEqual(out['results'], {'vite-canary': 'boot_timeout'})
        self.assertIn('EADDRNOTAVAIL', out['details']['vite-canary']['reason'])
        self.assertEqual(out['details']['vite-canary']['boot_ms'], 987)
        self.assertEqual(out['details']['vite-canary']['install_ms'], 65)

    def test_failing_entry_keeps_json_stdout_parseable(self):
        """The old _run_entry error print went to STDOUT and corrupted --json exactly
        when a run failed — now stderr carries the error and stdout stays pure JSON."""
        ex = mock.Mock()
        ex.boot_and_capture.side_effect = RuntimeError('podman exploded')
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, 'r0'))
            with open(os.path.join(d, 'r0', 'package.json'), 'w') as f:
                f.write('{}')
            stdout, stderr = io.StringIO(), io.StringIO()
            with (
                mock.patch('devtools.cage.harness.get_executor', return_value=ex),
                mock.patch('sys.argv', ['harness', d, '--json']),
                redirect_stdout(stdout),
                redirect_stderr(stderr),
            ):
                harness.main()
        out = json.loads(stdout.getvalue())  # would raise on any stray stdout line
        self.assertEqual(out['results'], {'r0': 'cage_error'})
        self.assertIn('podman exploded', out['details']['r0']['reason'])
        self.assertIn('podman exploded', stderr.getvalue())
