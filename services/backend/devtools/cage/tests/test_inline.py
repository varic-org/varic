"""InlineExecutor back-compat tests (docs/CAGE_DESIGN.md §1.2). No container, no DB.
The real boot/capture needs a dev server + playwright, so those are mocked; the
no-dev-server path runs for real."""

import os
import tempfile
from unittest import mock

from django.test import SimpleTestCase

from ..inline import InlineExecutor
from ..types import (
    REASON_CAGE_ERROR,
    REASON_NO_DEV_SERVER,
    BootResult,
    CageError,
    CageLimits,
    ScreenSpec,
)


class InlineExecutorTest(SimpleTestCase):
    def test_no_dev_server_reason_code(self):
        with tempfile.TemporaryDirectory() as d:  # no package.json
            r = InlineExecutor().boot_and_capture(
                d, None, [ScreenSpec('home', '/')], {}, CageLimits()
            )
        self.assertFalse(r.ok)
        self.assertEqual(r.reason_code, REASON_NO_DEV_SERVER)

    def test_boots_with_host_env_not_cage_paths(self):
        """No isolation: inline must boot with the HOST env + preview markers, NOT the
        scrubbed cage env (whose HOME=/home/cage doesn't exist on the laptop)."""
        seen = {}

        def fake(work, dev_cmd, screens, env, limits):
            seen['env'] = env
            return BootResult(ok=True, reason_code='ok')

        with mock.patch('devtools.cage.inline.run_boot_and_capture', side_effect=fake):
            InlineExecutor().boot_and_capture(
                '/repo', None, [], {'HOME': '/home/cage'}, CageLimits()
            )
        self.assertEqual(seen['env']['PATH'], os.environ.get('PATH'))  # host PATH
        self.assertNotEqual(seen['env'].get('HOME'), '/home/cage')
        self.assertEqual(seen['env']['VARIC_UX_PREVIEW'], '1')
        self.assertEqual(seen['env']['BROWSER'], 'none')

    def test_cage_error_maps_to_reason_code(self):
        with mock.patch(
            'devtools.cage.inline.run_boot_and_capture',
            side_effect=CageError('capture browser died'),
        ):
            r = InlineExecutor().boot_and_capture('/repo', None, [], {}, CageLimits())
        self.assertFalse(r.ok)
        self.assertEqual(r.reason_code, REASON_CAGE_ERROR)
