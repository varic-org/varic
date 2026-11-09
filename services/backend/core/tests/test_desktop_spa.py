"""The desktop profile serves the app's interface from the API's own origin; hosted does not.

    infra/scripts/backend_tests_sqlite.sh core.tests.test_desktop_spa
    infra/scripts/backend_tests.sh core.tests.test_desktop_spa

The routes are named here (`ROOT_URLCONF`), not inherited from the profile, so everything
but the last class runs on Postgres too. No built `apps/frontend/dist` is needed: each test
writes the dist it serves.
"""

import json
import os
import shutil
import tempfile
from unittest import skipUnless

from django.conf import settings
from django.test import SimpleTestCase, override_settings, tag
from django.urls import get_resolver, resolve

from config.urls_desktop import BACKEND_PREFIXES

SECRET = 'OUTSIDE-THE-DIST'


def write_dist(root, marker, asset_name='app-abc123.js', asset_body='JS'):
    os.makedirs(os.path.join(root, 'assets'), exist_ok=True)
    with open(os.path.join(root, 'index.html'), 'w') as f:
        f.write(
            f'<html><head></head><body><div id="root">{marker}</div>'
            f'<script type="module" src="/assets/{asset_name}"></script></body></html>'
        )
    with open(os.path.join(root, 'assets', asset_name), 'w') as f:
        f.write(asset_body)
    with open(os.path.join(root, 'favicon.ico'), 'w') as f:
        f.write('ICON')


def body(response):
    if response.streaming:
        return b''.join(response.streaming_content).decode()
    return response.content.decode()


class DistCase(SimpleTestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.dist = os.path.join(self.tmp, 'dist')
        self.cache = os.path.join(self.tmp, 'cache')
        write_dist(self.dist, 'ENVDIST')
        with open(os.path.join(self.tmp, 'secret.txt'), 'w') as f:
            f.write(SECRET)
        overrides = override_settings(
            ROOT_URLCONF='config.urls_desktop',
            VARIC_FRONTEND_DIST=self.dist,
            VARIC_UI_CACHE_DIR=self.cache,
        )
        overrides.enable()
        self.addCleanup(overrides.disable)

    def activate(self, version, marker=None, asset_name='app-v.js', asset_body='VJS'):
        if marker is not None:
            write_dist(os.path.join(self.cache, 'ui', version), marker, asset_name, asset_body)
        os.makedirs(self.cache, exist_ok=True)
        with open(os.path.join(self.cache, 'active.json'), 'w') as f:
            json.dump({'version': version}, f)


@tag('desktop')
class ServesTheInterface(DistCase):
    def test_the_index_carries_the_globals_ahead_of_the_bundle_and_is_never_cached(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        html = body(response)
        self.assertIn('ENVDIST', html)
        self.assertIn("window.__VARIC_API_BASE__='';", html)
        self.assertIn("window.__VARIC_UI_VERSION__='';", html)
        self.assertIn('window.__VARIC_FIXED_USER__=true;', html)
        self.assertLess(html.index('__VARIC_API_BASE__'), html.index('<script type="module"'))
        self.assertEqual(response['Cache-Control'], 'no-store')

    def test_a_client_route_and_index_html_itself_get_the_same_injected_index(self):
        for path in ('/projects', '/devtools?project_id=1', '/a/b/c', '/index.html', '/assets'):
            with self.subTest(path=path):
                html = body(self.client.get(path))
                self.assertIn('ENVDIST', html)
                self.assertIn('__VARIC_API_BASE__', html)

    def test_an_index_with_no_module_script_is_injected_before_the_head_closes(self):
        with open(os.path.join(self.dist, 'index.html'), 'w') as f:
            f.write('<html><head></head><body></body></html>')
        self.assertIn("__VARIC_API_BASE__='';", body(self.client.get('/')).split('</head>')[0])

    def test_an_asset_is_served_to_be_kept_and_a_dist_file_as_it_is(self):
        asset = self.client.get('/assets/app-abc123.js')
        self.assertEqual((asset.status_code, body(asset)), (200, 'JS'))
        self.assertEqual(asset['Cache-Control'], 'public, max-age=31536000, immutable')
        icon = self.client.get('/favicon.ico')
        self.assertEqual((icon.status_code, body(icon)), (200, 'ICON'))

    def test_a_missing_asset_is_a_json_404_not_the_index(self):
        response = self.client.get('/assets/gone.js')
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {'detail': 'Not found'})

    def test_only_reads_are_served(self):
        self.assertEqual(self.client.post('/projects').status_code, 405)
        self.assertEqual(self.client.post('/assets/app-abc123.js').status_code, 405)
        self.assertEqual(self.client.head('/').status_code, 200)

    def test_no_dist_is_a_plain_503(self):
        with override_settings(VARIC_FRONTEND_DIST=os.path.join(self.tmp, 'absent')):
            response = self.client.get('/')
        self.assertEqual(response.status_code, 503)
        self.assertTrue(response['Content-Type'].startswith('text/plain'))

    @override_settings(VARIC_SHELL_VERSION='2026.01.01')
    def test_the_cache_bundle_of_this_shells_version_is_served(self):
        self.activate('2026.01.01', 'V1', 'app-v1.js', 'V1JS')
        first = body(self.client.get('/'))
        self.assertIn('V1', first)
        self.assertIn("window.__VARIC_UI_VERSION__='2026.01.01';", first)
        self.assertEqual(body(self.client.get('/assets/app-v1.js')), 'V1JS')

    @override_settings(VARIC_SHELL_VERSION='2026.01.01')
    def test_a_cache_bundle_of_another_version_is_ignored_for_the_bundled_dist(self):
        # R80: the pointer flips to a bundle that is on disk and whole, and is not this
        # shell's. The interface served stays the one that shipped with the shell.
        self.activate('2026.01.01', 'V1', 'app-v1.js', 'V1JS')
        self.activate('2026.02.02', 'V2', 'app-v2.js', 'V2JS')
        html = body(self.client.get('/'))
        self.assertIn('ENVDIST', html)
        self.assertNotIn('V2', html)
        self.assertIn("window.__VARIC_UI_VERSION__='';", html)
        self.assertEqual(self.client.get('/assets/app-v2.js').status_code, 404)
        self.assertEqual(self.client.get('/assets/app-abc123.js').status_code, 200)

    def test_a_shell_that_names_no_version_is_served_no_cache_bundle(self):
        self.activate('2026.01.01', 'V1', 'app-v1.js', 'V1JS')
        for shell in ('', None):
            with self.subTest(shell=shell), override_settings(VARIC_SHELL_VERSION=shell):
                self.assertIn('ENVDIST', body(self.client.get('/')))

    def test_an_active_version_with_no_bundle_or_no_sane_name_falls_back(self):
        outside = os.path.join(self.tmp, 'elsewhere')
        write_dist(outside, 'ELSEWHERE')
        for version in ('9.9.9', '../../elsewhere', '..', '', "1';alert(1);'", 7, None):
            # The shell "is" that version, so the name and the folder are what refuse it.
            with self.subTest(version=version), override_settings(VARIC_SHELL_VERSION=version):
                self.activate(version)
                html = body(self.client.get('/'))
                self.assertIn('ENVDIST', html)
                self.assertIn("window.__VARIC_UI_VERSION__='';", html)

    @override_settings(VARIC_SHELL_VERSION='2026.01.01')
    def test_a_corrupt_active_json_is_ignored_for_the_bundled_dist(self):
        self.activate('2026.01.01', 'V1')
        for junk in ('not json', '{"version": ', '[]', '"2026.01.01"', ''):
            with self.subTest(junk=junk):
                with open(os.path.join(self.cache, 'active.json'), 'w') as f:
                    f.write(junk)
                html = body(self.client.get('/'))
                self.assertIn('ENVDIST', html)
                self.assertIn("window.__VARIC_UI_VERSION__='';", html)

    def test_a_deeply_nested_active_json_falls_back_like_any_malformed_pointer(self):
        # `json.load` recurses: 100k brackets is a RecursionError, which was a 500 on every page.
        os.makedirs(self.cache, exist_ok=True)
        with open(os.path.join(self.cache, 'active.json'), 'w') as f:
            f.write('[' * 100_000)
        for path in ('/', '/tickets', '/assets/app-abc123.js'):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        self.assertIn('ENVDIST', body(self.client.get('/')))

    def test_an_index_with_nowhere_to_put_the_globals_is_a_503_not_a_page_that_cannot_work(self):
        with open(os.path.join(self.dist, 'index.html'), 'w') as f:
            f.write('<html><body>no head, no module script</body></html>')
        response = self.client.get('/')
        self.assertEqual(response.status_code, 503)
        self.assertTrue(response['Content-Type'].startswith('text/plain'))

    def test_what_is_served_when_the_interface_cannot_be_is_never_taken_for_it(self):
        # The app's readiness probe is "`/` contains __VARIC_API_BASE__".
        with override_settings(VARIC_FRONTEND_DIST=os.path.join(self.tmp, 'absent')):
            self.assertNotIn('__VARIC_API_BASE__', body(self.client.get('/')))
        with open(os.path.join(self.dist, 'index.html'), 'w') as f:
            f.write('<html><body></body></html>')
        self.assertNotIn('__VARIC_API_BASE__', body(self.client.get('/')))


@tag('desktop')
class NothingOutsideTheDistIsServed(DistCase):
    def assertNotLeaked(self, path, index=True):
        response = self.client.get(path)
        text = body(response)
        self.assertNotIn(SECRET, text, path)
        if index:
            self.assertIn('ENVDIST', text, path)
        else:
            self.assertEqual(response.status_code, 404, path)

    def test_traversal_plain_encoded_and_absolute(self):
        secret = os.path.join(self.tmp, 'secret.txt')
        for path in (
            '/../secret.txt',
            '/..%2fsecret.txt',
            '/%2e%2e/secret.txt',
            '/a/../../secret.txt',
            '/' + secret,  # `//abs/path`: the route's capture is itself absolute
            '/%2f' + secret.lstrip('/'),
            '/secret.txt%00.ico',
        ):
            with self.subTest(path=path):
                self.assertNotLeaked(path)
        for path in (
            '/assets/../../secret.txt',
            '/assets/..%2f..%2fsecret.txt',
            '/assets/' + secret,
            '/assets/../favicon.ico',  # in the dist, but not under assets/
            '/assets/x%00.js',
        ):
            with self.subTest(path=path):
                self.assertNotLeaked(path, index=False)

    def test_a_symlink_in_the_dist_that_points_out_is_not_followed(self):
        secret = os.path.join(self.tmp, 'secret.txt')
        os.symlink(secret, os.path.join(self.dist, 'leak.txt'))
        os.symlink(secret, os.path.join(self.dist, 'assets', 'leak.js'))
        os.symlink(self.tmp, os.path.join(self.dist, 'up'))
        self.assertNotLeaked('/leak.txt')
        self.assertNotLeaked('/up/secret.txt')
        self.assertNotLeaked('/assets/leak.js', index=False)

    def test_an_index_html_that_is_a_link_out_of_the_dist_is_not_served(self):
        os.remove(os.path.join(self.dist, 'index.html'))
        os.symlink(os.path.join(self.tmp, 'secret.txt'), os.path.join(self.dist, 'index.html'))
        for path in ('/', '/index.html', '/tickets'):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 503)
                self.assertNotIn(SECRET, body(response))

    @override_settings(VARIC_SHELL_VERSION='vlink')
    def test_an_active_bundle_that_is_a_link_out_of_the_cache_is_not_the_dist(self):
        outside = os.path.join(self.tmp, 'elsewhere')
        write_dist(outside, 'ELSEWHERE')
        shutil.copy(os.path.join(self.tmp, 'secret.txt'), os.path.join(outside, 'passwd'))
        os.makedirs(os.path.join(self.cache, 'ui'))
        os.symlink(outside, os.path.join(self.cache, 'ui', 'vlink'))
        with open(os.path.join(self.cache, 'active.json'), 'w') as f:
            json.dump({'version': 'vlink'}, f)
        self.assertNotLeaked('/passwd')
        self.assertIn('ENVDIST', body(self.client.get('/')))
        self.assertEqual(self.client.get('/assets/app-abc123.js').status_code, 200)

    def test_a_sibling_folder_that_starts_with_the_same_name_is_not_inside(self):
        for sibling in (self.dist + 'EVIL', os.path.join(self.dist, 'assets_evil')):
            os.makedirs(sibling)
            with open(os.path.join(sibling, 'x.js'), 'w') as f:
                f.write(SECRET)
        self.assertNotLeaked('/../distEVIL/x.js')
        self.assertNotLeaked('/assets/../assets_evil/x.js', index=False)


@tag('desktop')
class TheBackendsOwnRoutesAreUntouched(DistCase):
    def test_every_hosted_route_sits_under_a_prefix_the_interface_stands_aside_for(self):
        # What makes the list in `urls_desktop` complete: a new top-level hosted route
        # outside it would still win (it is listed first) but lose its slash redirect.
        for pattern in get_resolver('config.urls').url_patterns:
            self.assertIn(str(pattern.pattern).split('/')[0], BACKEND_PREFIXES)

    def test_hosted_paths_resolve_to_the_same_view_with_the_interface_routed(self):
        for path in (
            '/api/devtools/me/',
            '/api/devtools/projects/',
            '/api/devtools/projects/1/credentials/',
            '/api/devtools/runner/credentials/',
            '/api/devtools/host/next-work/',
            '/api/agent/workflow/runs/',
            '/api/docs',
            '/api/openapi.json',
            '/ops/openapi.json',
            '/admin/',
            '/admin/login/',
            '/admin/devtools/project/',
        ):
            with self.subTest(path=path):
                hosted = resolve(path, urlconf='config.urls')
                here = resolve(path, urlconf='config.urls_desktop')
                self.assertIs(here.func, hosted.func)
                self.assertEqual(here.route, hosted.route)

    def test_an_unknown_path_under_a_backend_prefix_is_a_json_404_never_the_index(self):
        for path in ('/api/nope', '/api/devtools/nope/', '/ops/nope', '/static/admin/x.css'):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response['Content-Type'], 'application/json')
                self.assertNotIn('__VARIC_API_BASE__', body(response))

    def test_a_missing_trailing_slash_is_still_redirected_not_swallowed(self):
        for path in ('/api/devtools/me', '/admin', '/api'):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 301)
                self.assertEqual(response['Location'], path + '/')


@skipUnless(settings.ROOT_URLCONF == 'config.urls', 'hosted profile only')
class HostedServesNoInterface(SimpleTestCase):
    def test_the_root_and_a_client_route_are_what_they_were(self):
        for path in ('/', '/projects', '/assets/app.js', '/favicon.ico'):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 404)
                self.assertNotIn('__VARIC_API_BASE__', body(response))

    def test_hosted_settings_name_no_dist(self):
        self.assertFalse(hasattr(settings, 'VARIC_FRONTEND_DIST'))
        self.assertFalse(hasattr(settings, 'VARIC_UI_CACHE_DIR'))
