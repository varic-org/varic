"""A server's own /download page (R683): the release feed it links, and the one feed file it reads.

config.js names the desktop release feed (`desktopReleases`, https only: it lands in a JS string),
and the feed's releases.json alone is readable from another origin, for a self-hosted server's page.

    python3 -m unittest test_server_download -v   (from infra/scripts/tests)
"""

import os
import unittest

import test_nginx_render as n
from test_nginx_render import EMPTY_EXTRAS, render


class ConfigJsFeed(unittest.TestCase):
    def test_config_js_names_the_desktop_release_feed_https_only(self):
        def config(**env):
            r, _ = render(self, 'app.example.com', EMPTY_EXTRAS, (), **env)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(self.root, 'usr/share/nginx/html/config.js')) as fh:
                return fh.read(), r.stderr

        feed = 'https://releases.example.com/desktop'
        got, _ = config(VARIC_DESKTOP_RELEASES_DEFAULT=feed + '/')
        self.assertEqual(
            got, f'window.__VARIC_CONFIG__ = {{ webOperator: false, desktopReleases: "{feed}" }}\n'
        )
        got, _ = config(
            VARIC_DESKTOP_RELEASES_DEFAULT=feed,
            VARIC_DESKTOP_RELEASES_URL='https://mirror.example.com/d',
            VARIC_TRIAL='1',
        )
        self.assertEqual(
            got,
            'window.__VARIC_CONFIG__ = { webOperator: false, trial: true, desktopReleases: "https://mirror.example.com/d" }\n',
        )
        for bad in (
            'http://releases.example.com/desktop',
            'https://x.example.com/"+alert(1)+"',
            'javascript:alert(1)',
        ):
            got, err = config(VARIC_DESKTOP_RELEASES_URL=bad)
            self.assertEqual(got, 'window.__VARIC_CONFIG__ = { webOperator: false }\n', bad)
            self.assertIn('ignored desktop releases URL', err)


class ReleaseListCors(unittest.TestCase):
    def test_only_the_release_list_is_readable_from_another_origin(self):
        with open(f'{n.NGINX}/snippets/desktop-ota.conf', encoding='utf-8') as fh:
            (ota,) = [kids for name, args, kids in n.parse(fh.read()) if args == ('/desktop/',)]
        cors = {
            ' '.join(args): [
                a
                for nn, a, _ in kids
                if nn == 'add_header' and a[0] == 'Access-Control-Allow-Origin'
            ]
            for name, args, kids in ota
            if name == 'location'
        }
        self.assertEqual(
            cors.pop('= /desktop/releases.json'), [('Access-Control-Allow-Origin', '*', 'always')]
        )
        self.assertEqual(list(cors.values()), [[]])


if __name__ == '__main__':
    unittest.main()
