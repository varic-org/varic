"""Hostile copy-out: everything the cage writes into /out is attacker-controlled
(docs/CAGE_DESIGN.md B1, M1). subprocess mocked throughout.

B1 has two layers and this module is the only place either is exercised. The first: the PNG
path must be DERIVED host-side from the screen name we chose, never read from the
cage-supplied `png` field — so an absolute path to a secret, or a `../../etc/passwd`, yields
empty bytes. The second: even the host-derived `/out/home.png` is attacker-writable, because
the cage owns /out, so it can be a SYMLINK out of the tree; the realpath containment guard
must skip it while still following a benign link INSIDE /out. Deleting the
`realpath(...).startswith(...)` line must turn those three red.

M1 is the bound on the trusted parser: an oversized PNG is a cage_error rather than an OOM,
and a result claiming 5,000 screens yields only the one that was requested.

Both layers are LIVE, and not because of the design twin that used to read the PNGs:
`hard_gate_checks._c4`/`_c7` drive real cage boots through `python -m devtools.cage.harness`
with screens requested, so `_read_result` runs against a real hostile /out on the boot box.
A compromised cage can plant `/out/home.png` whether or not our own entrypoint writes one —
which is exactly what these tests are about.

`test_snapshot_s1.py` is gone with it. Two of its three classes were the frozen-DOM snapshot
(`_read_snapshot` ingest, and the entrypoint writing `<name>.snapshot.html` as its own /out
file); the third pinned `capture.wait_for_render`. All three were preview_core-backed design
twin. The one claim of theirs that outlived them — realpath containment on a host-derived
/out name — is `SymlinkContainmentTest` below, which made it for the PNG all along.
"""

import json
import os
from unittest import mock

from django.test import SimpleTestCase

from .. import podman
from ..harness_podman import _MockRunner
from ..podman import PodmanCageExecutor
from ..scrubbed_env import build_scrubbed_env
from ..types import REASON_CAGE_ERROR, REASON_OK, CageLimits, ScreenSpec


class CopyOutTraversalTest(SimpleTestCase):
    """B1: the copy-out MUST derive the PNG path host-side from the screen name we control,
    and NEVER read a cage-supplied path. Removing the guard must fail these."""

    def _secret_file(self):
        import tempfile

        fd, path = tempfile.mkstemp(prefix='cage-secret-')
        os.write(fd, b'ANTHROPIC_API_KEY=sk-ant-SECRET-should-never-exfil')
        os.close(fd)
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        return path

    def test_absolute_path_png_is_ignored(self):
        secret = self._secret_file()
        payload = {
            'ok': True,
            'reason_code': REASON_OK,
            'screens': [{'name': 'home', 'png': secret, 'dump': {'elements': [1]}}],
        }
        r = _MockRunner.run(payload, [ScreenSpec('home', '/')])
        self.assertEqual(r.screens[0].png_bytes, b'')
        self.assertNotIn(b'SECRET', r.screens[0].png_bytes)

    def test_dotdot_traversal_png_is_ignored(self):
        payload = {
            'ok': True,
            'reason_code': REASON_OK,
            'screens': [{'name': 'home', 'png': '../../etc/passwd', 'dump': {}}],
        }
        r = _MockRunner.run(payload, [ScreenSpec('home', '/')])
        self.assertEqual(r.screens[0].png_bytes, b'')

    def test_only_host_derived_png_is_read(self):
        payload = {
            'ok': True,
            'reason_code': REASON_OK,
            'screens': [{'name': 'home', 'png': 'evil', 'dump': {'elements': [1]}}],
        }
        r = _MockRunner.run(payload, [ScreenSpec('home', '/')], extra_files={'home.png': b'REAL'})
        self.assertEqual(r.screens[0].png_bytes, b'REAL')


class SymlinkContainmentTest(SimpleTestCase):
    """B1 containment layer: even the HOST-DERIVED name '/out/home.png' is attacker-writable
    (the cage owns /out) and can be a SYMLINK to an out-of-tree secret. The realpath containment
    guard must skip it. These are the ONLY tests that exercise that guard — removing the
    `realpath(...).startswith(...)` line must turn them red."""

    def _run_making_link(self, make_link):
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
            else:
                make_link(out_dir)
                with open(os.path.join(out_dir, 'result.json'), 'w') as f:
                    json.dump(
                        {
                            'ok': True,
                            'reason_code': REASON_OK,
                            'screens': [{'name': 'home', 'png': 'home.png', 'dump': {}}],
                        },
                        f,
                    )
            return mock.Mock(returncode=0, stderr='')

        ex = PodmanCageExecutor(image='varic-cage:test')
        with mock.patch('devtools.cage.podman.subprocess.run', side_effect=fake_run):
            return ex.boot_and_capture(
                '/checkout', None, [ScreenSpec('home', '/')], build_scrubbed_env(None), CageLimits()
            )

    def _secret_outside(self, out_dir):
        import tempfile

        fd, path = tempfile.mkstemp(prefix='cage-secret-', dir=os.path.dirname(out_dir))
        os.write(fd, b'CREDENTIAL_ENCRYPTION_KEY=SECRET-via-symlink')
        os.close(fd)
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        return path

    def test_absolute_symlink_out_of_tree_is_skipped(self):
        def make(out_dir):
            os.symlink(self._secret_outside(out_dir), os.path.join(out_dir, 'home.png'))

        r = self._run_making_link(make)
        self.assertEqual(r.screens[0].png_bytes, b'')
        self.assertNotIn(b'SECRET', r.screens[0].png_bytes)

    def test_relative_dotdot_symlink_out_of_tree_is_skipped(self):
        def make(out_dir):
            secret = self._secret_outside(out_dir)
            rel = os.path.join('..', os.path.basename(secret))
            os.symlink(rel, os.path.join(out_dir, 'home.png'))

        r = self._run_making_link(make)
        self.assertEqual(r.screens[0].png_bytes, b'')

    def test_benign_symlink_inside_out_dir_is_followed(self):
        def make(out_dir):
            real = os.path.join(out_dir, 'real.png')
            with open(real, 'wb') as f:
                f.write(b'INSIDE-PNG')
            os.symlink('real.png', os.path.join(out_dir, 'home.png'))

        r = self._run_making_link(make)
        self.assertEqual(r.screens[0].png_bytes, b'INSIDE-PNG')


class CopyOutCapsTest(SimpleTestCase):
    """M1: the trusted parser is bounded — oversized PNG and huge screen arrays can't OOM it."""

    def test_oversized_png_is_cage_error(self):
        big = b'x' * (podman._MAX_PNG_BYTES + 1)
        payload = {
            'ok': True,
            'reason_code': REASON_OK,
            'screens': [{'name': 'home', 'png': 'home.png', 'dump': {'elements': [1]}}],
        }
        r = _MockRunner.run(payload, [ScreenSpec('home', '/')], extra_files={'home.png': big})
        self.assertEqual(r.reason_code, REASON_CAGE_ERROR)

    def test_only_requested_screens_are_read(self):
        payload = {
            'ok': True,
            'reason_code': REASON_OK,
            'screens': [{'name': f's{i}', 'png': f's{i}.png', 'dump': {}} for i in range(5000)],
        }
        r = _MockRunner.run(payload, [ScreenSpec('home', '/')])
        self.assertEqual(len(r.screens), 1)
        self.assertEqual(r.screens[0].name, 'home')
