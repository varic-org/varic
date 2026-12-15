"""Each server hands its deep links to its own desktop app: config.js names the app's URL scheme.

Varic UAT (scheme `varic-uat`) installs beside Varic (`varic`), so uat.varic.ai sets
VARIC_DESKTOP_SCHEME=varic-uat and its pages fire `varic-uat://`; a server that sets nothing
leaves the key out and the page falls back to `varic` (apps/frontend/src/utils/openInApp.ts).

    python3 -m unittest test_desktop_scheme -v   (from infra/scripts/tests)
"""

import os
import unittest

from test_nginx_render import EMPTY_EXTRAS, render


class ConfigJsScheme(unittest.TestCase):
    def config(self, **env):
        r, _ = render(self, 'app.example.com', EMPTY_EXTRAS, (), **env)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.root, 'usr/share/nginx/html/config.js')) as fh:
            return fh.read(), r.stderr

    def test_unset_names_no_scheme(self):
        got, _ = self.config()
        self.assertEqual(got, 'window.__VARIC_CONFIG__ = { webOperator: false }\n')

    def test_the_server_names_its_apps_scheme(self):
        got, _ = self.config(VARIC_DESKTOP_SCHEME='varic-uat', VARIC_WEB_OPERATOR='1')
        self.assertEqual(
            got, 'window.__VARIC_CONFIG__ = { webOperator: true, desktopScheme: "varic-uat" }\n'
        )

    def test_a_scheme_that_is_not_a_varic_apps_is_ignored_aloud(self):
        for bad in (
            'javascript',
            'varic-UAT',
            'varic-',
            'varic"+alert(1)+"',
            'https',
            'varic-uat\nx',
        ):
            got, err = self.config(VARIC_DESKTOP_SCHEME=bad)
            self.assertEqual(got, 'window.__VARIC_CONFIG__ = { webOperator: false }\n', bad)
            self.assertIn('ignored desktop scheme', err)


if __name__ == '__main__':
    unittest.main()
