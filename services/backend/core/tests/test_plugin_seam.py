"""The plugin hook must be invisible when unset, loud when wrong, and a real app when right.

Three states, three tests. The `varic_plugin` package used here is written into a temp dir at
run time — this repository tracks no plugin code, not even a fixture.
"""

import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config import plugins


def _write_plugin(root: Path, with_router: bool = True) -> None:
    pkg = root / 'backend' / plugins.PACKAGE
    pkg.mkdir(parents=True)
    (pkg / '__init__.py').write_text('')
    (pkg / 'apps.py').write_text(
        'from django.apps import AppConfig\n\n\n'
        f"class PluginConfig(AppConfig):\n    name = '{plugins.PACKAGE}'\n"
        f"    label = '{plugins.APP_LABEL}'\n"
    )
    if with_router:
        (pkg / 'api.py').write_text(
            'from ninja import Router\n\nrouter = Router()\n\n\n'
            "@router.get('/hello')\ndef hello(request):\n    return {'hello': 'plugin'}\n"
        )


class PluginSeamTest(SimpleTestCase):
    def setUp(self):
        self._path = list(sys.path)
        self.addCleanup(self._restore)

    def _restore(self):
        sys.path[:] = self._path
        prefix = plugins.PACKAGE
        for name in [m for m in sys.modules if m == prefix or m.startswith(prefix + '.')]:
            del sys.modules[name]

    def test_unset_adds_nothing(self):
        with mock.patch.dict(os.environ, {plugins.ENV: ''}):
            self.assertFalse(plugins.loaded())
            self.assertEqual(plugins.installed_apps(), [])
            self.assertIsNone(plugins.router())
        with mock.patch.dict(os.environ, clear=True):
            self.assertEqual(plugins.installed_apps(), [])

    def test_set_but_missing_fails_at_boot_naming_the_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {plugins.ENV: tmp}):
                self.assertTrue(plugins.loaded())
                with self.assertRaises(ImproperlyConfigured) as caught:
                    plugins.installed_apps()
        self.assertIn(tmp, str(caught.exception))
        self.assertIn(plugins.ENV, str(caught.exception))

    def test_set_and_present_adds_the_app_and_mounts_the_router(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_plugin(Path(tmp))
            with mock.patch.dict(os.environ, {plugins.ENV: tmp}):
                self.assertEqual(plugins.installed_apps(), [plugins.PACKAGE])
                self.assertIn(str(Path(tmp) / 'backend'), sys.path)
                router = plugins.router()
        self.assertIsNotNone(router)
        paths = [str(p.pattern) for p in router.urls_paths('')]
        self.assertTrue(any('hello' in p for p in paths), paths)

    def test_the_settings_and_urls_consume_the_seam(self):
        """The consumer half, read rather than booted: a second Django setup in-process is not
        possible, so this pins that both files reach the plugin only through `config.plugins`."""
        here = Path(__file__).resolve().parents[2] / 'config'
        settings = (here / 'settings_common.py').read_text()
        urls = (here / 'urls.py').read_text()
        self.assertIn('plugins.installed_apps()', settings)
        self.assertIn('plugins.router()', urls)
        for rel in ('settings_common.py', 'urls.py', 'urls_desktop.py', 'settings_desktop.py'):
            self.assertNotIn(plugins.PACKAGE, (here / rel).read_text(), rel)
