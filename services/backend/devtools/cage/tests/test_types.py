"""Contract shape tests (docs/CAGE_DESIGN.md §1.2). Pins the field defaults PR4 wires."""

from django.test import SimpleTestCase

from ..types import (
    ALL_REASONS,
    HONEST_REASONS,
    REASON_CAGE_ERROR,
    REASON_OK,
    BootResult,
    CageError,
    CageExecutor,
    CageLimits,
    ScreenCapture,
    ScreenSpec,
)


class ContractTest(SimpleTestCase):
    def test_cage_limits_defaults(self):
        lim = CageLimits()
        self.assertEqual(lim.install_wall_s, 180)
        self.assertEqual(lim.boot_wall_s, 90)
        self.assertEqual(lim.capture_wall_s, 60)
        self.assertEqual(lim.cpus, 2.0)
        self.assertEqual(lim.mem_mb, 2048)
        self.assertEqual(lim.pids, 512)
        self.assertEqual(lim.work_disk_mb, 2048)
        self.assertEqual(lim.runtime, 'runc')

    def test_boot_result_defaults(self):
        r = BootResult(ok=True)
        self.assertEqual(r.reason, '')
        self.assertEqual(r.reason_code, '')
        self.assertIsNone(r.detected_cmd)  # verbatim: None, not []
        self.assertEqual(r.screens, [])
        self.assertEqual(r.install_ms, 0)
        self.assertEqual(r.boot_ms, 0)

    def test_screen_spec_kwargs(self):
        s = ScreenSpec(**{'name': 'home', 'route': '/'})  # tasks.py builds ScreenSpec(**s)
        self.assertEqual((s.name, s.route), ('home', '/'))

    def test_screen_capture_shape(self):
        sc = ScreenCapture(name='home', png_bytes=b'x', dump={'elements': []})
        self.assertEqual(sc.name, 'home')
        self.assertEqual(sc.png_bytes, b'x')
        self.assertEqual(sc.dump, {'elements': []})

    def test_reason_sets(self):
        self.assertIn(REASON_OK, HONEST_REASONS)
        self.assertNotIn(REASON_CAGE_ERROR, HONEST_REASONS)  # the only real miss
        self.assertEqual(ALL_REASONS, HONEST_REASONS | {REASON_CAGE_ERROR})
        self.assertEqual(len(ALL_REASONS), 8)

    def test_protocol_runtime_checkable(self):
        class Impl:
            def boot_and_capture(self, checkout_path, dev_cmd, screens, scrubbed_env, limits):
                return BootResult(ok=True)

        self.assertIsInstance(Impl(), CageExecutor)
        self.assertNotIsInstance(object(), CageExecutor)

    def test_cage_error_is_runtimeerror(self):
        self.assertTrue(issubclass(CageError, RuntimeError))
