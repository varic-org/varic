"""Everything that goes wrong arrives as a clean cage_error (docs/CAGE_DESIGN.md H1, M4).
subprocess mocked throughout.

Three sources of failure, one contract: no raw exception may escape to the trusted worker,
and no malformed input may be laundered into a successful outcome.

  - H1, the cage's own output: garbage JSON, a non-object, an unknown reason code, and a
    missing reason code are each cage_error. An unknown code is the interesting one — a
    reason the host does not recognise is not a reason it may forward.
  - Our infra: a missing podman binary or an OSError invoking it is our fault, not the
    project's, and says so.
  - M4: refuse to spawn as root at all. Under euid 0 the userns boundary would be void, so
    the executor must refuse BEFORE subprocess is ever called.
"""

from unittest import mock

from django.test import SimpleTestCase

from ..harness_podman import _MockRunner
from ..podman import PodmanCageExecutor
from ..scrubbed_env import build_scrubbed_env
from ..types import REASON_CAGE_ERROR, CageLimits, ScreenSpec


class MalformedResultTest(SimpleTestCase):
    """H1: any malformed cage output → clean cage_error, never a raw exception."""

    def test_garbage_json_is_cage_error(self):
        self.assertEqual(
            _MockRunner.run('not-json{{{', [ScreenSpec('home', '/')]).reason_code, REASON_CAGE_ERROR
        )

    def test_non_object_json_is_cage_error(self):
        self.assertEqual(
            _MockRunner.run('[1,2,3]', [ScreenSpec('home', '/')]).reason_code, REASON_CAGE_ERROR
        )

    def test_unknown_reason_code_is_cage_error(self):
        r = _MockRunner.run(
            {'ok': True, 'reason_code': 'pwned', 'screens': []}, [ScreenSpec('home', '/')]
        )
        self.assertEqual(r.reason_code, REASON_CAGE_ERROR)

    def test_missing_reason_code_is_cage_error(self):
        r = _MockRunner.run({'ok': True, 'screens': []}, [ScreenSpec('home', '/')])
        self.assertEqual(r.reason_code, REASON_CAGE_ERROR)


class MissingPodmanBinaryTest(SimpleTestCase):
    """A missing/broken podman binary is OUR infra fault → clean cage_error, never a raw
    FileNotFoundError/OSError escaping to the trusted worker."""

    def test_missing_podman_binary_is_cage_error(self):
        ex = PodmanCageExecutor(image='varic-cage:test', podman_bin='podman')
        with mock.patch(
            'devtools.cage.podman.subprocess.run',
            side_effect=FileNotFoundError(2, 'No such file or directory', 'podman'),
        ):
            r = ex.boot_and_capture(
                '/checkout', None, [ScreenSpec('home', '/')], build_scrubbed_env(None), CageLimits()
            )
        self.assertFalse(r.ok)
        self.assertEqual(r.reason_code, REASON_CAGE_ERROR)
        self.assertIn('podman not available', r.reason.lower())

    def test_oserror_invoking_podman_is_cage_error(self):
        ex = PodmanCageExecutor(image='varic-cage:test')
        with mock.patch(
            'devtools.cage.podman.subprocess.run', side_effect=OSError('exec format error')
        ):
            r = ex.boot_and_capture(
                '/checkout', None, [ScreenSpec('home', '/')], build_scrubbed_env(None), CageLimits()
            )
        self.assertFalse(r.ok)
        self.assertEqual(r.reason_code, REASON_CAGE_ERROR)


class RootRefusalTest(SimpleTestCase):
    """M4: refuse to spawn as root — the userns boundary would be void."""

    def test_euid_zero_refused_as_cage_error(self):
        ex = PodmanCageExecutor(image='varic-cage:test')
        with (
            mock.patch('devtools.cage.podman.os.geteuid', return_value=0),
            mock.patch('devtools.cage.podman.subprocess.run') as run,
        ):
            r = ex.boot_and_capture(
                '/checkout', None, [ScreenSpec('home', '/')], build_scrubbed_env(None), CageLimits()
            )
        self.assertEqual(r.reason_code, REASON_CAGE_ERROR)
        self.assertIn('rootless', r.reason.lower())
        run.assert_not_called()
