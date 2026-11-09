"""The premium seam must be invisible when unset, loud when wrong, and a real app when right.

Three states, three tests. The `varic_ee` package used here is written into a temp dir at
run time — this repository tracks no premium code, not even a fixture named like it.
"""

import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config import ee


def _write_ee(root: Path, with_router: bool = True) -> None:
    pkg = root / 'backend' / ee.PACKAGE
    pkg.mkdir(parents=True)
    (pkg / '__init__.py').write_text('')
    (pkg / 'apps.py').write_text(
        'from django.apps import AppConfig\n\n\n'
        f"class EeConfig(AppConfig):\n    name = '{ee.PACKAGE}'\n    label = '{ee.APP_LABEL}'\n"
    )
    if with_router:
        (pkg / 'api.py').write_text(
            'from ninja import Router\n\nrouter = Router()\n\n\n'
            "@router.get('/edition')\ndef edition(request):\n    return {'edition': 'enterprise'}\n"
        )


class EeSeamTest(SimpleTestCase):
    def setUp(self):
        self._path = list(sys.path)
        self.addCleanup(self._restore)

    def _restore(self):
        sys.path[:] = self._path
        for name in [m for m in sys.modules if m == ee.PACKAGE or m.startswith(ee.PACKAGE + '.')]:
            del sys.modules[name]

    def test_unset_is_the_community_edition_with_nothing_added(self):
        with mock.patch.dict(os.environ, {ee.ENV: ''}):
            self.assertFalse(ee.enabled())
            self.assertEqual(ee.edition(), 'community')
            self.assertEqual(ee.installed_apps(), [])
            self.assertIsNone(ee.router())
        with mock.patch.dict(os.environ, clear=True):
            self.assertEqual(ee.installed_apps(), [])

    def test_set_but_missing_fails_at_boot_naming_the_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {ee.ENV: tmp}):
                self.assertEqual(ee.edition(), 'enterprise')
                with self.assertRaises(ImproperlyConfigured) as caught:
                    ee.installed_apps()
        self.assertIn(tmp, str(caught.exception))
        self.assertIn(ee.ENV, str(caught.exception))

    def test_set_and_present_adds_the_app_and_mounts_the_router(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_ee(Path(tmp))
            with mock.patch.dict(os.environ, {ee.ENV: tmp}):
                self.assertEqual(ee.installed_apps(), [ee.PACKAGE])
                self.assertIn(str(Path(tmp) / 'backend'), sys.path)
                router = ee.router()
        self.assertIsNotNone(router)
        paths = [str(p.pattern) for p in router.urls_paths('')]
        self.assertTrue(any('edition' in p for p in paths), paths)

    def test_the_settings_and_urls_consume_the_seam(self):
        """The consumer half, read rather than booted: a second Django setup in-process is not
        possible, so this pins that both files reach the provider only through `config.ee`."""
        here = Path(__file__).resolve().parents[2] / 'config'
        settings = (here / 'settings_common.py').read_text()
        urls = (here / 'urls.py').read_text()
        self.assertIn('ee.installed_apps()', settings)
        self.assertIn('ee.router()', urls)
        for rel in ('settings_common.py', 'urls.py', 'urls_desktop.py', 'settings_desktop.py'):
            self.assertNotIn(ee.PACKAGE, (here / rel).read_text(), rel)
