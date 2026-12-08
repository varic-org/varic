"""`GET /api/version/`: the release this server is, to anyone, on both profiles.

    infra/scripts/backend_tests.sh core.tests.test_release
    infra/scripts/backend_tests_sqlite.sh core.tests.test_release

The desktop app asks it before signing in (`apps/desktop/lib/server.js` `version()`, with
`redirect: 'error'`), so a login redirect, an auth wall or a trailing-slash redirect would
read as "this server names no version". It is `Cache-Control: public`, so it must never carry
a cookie, not even the hosted profile's every-request `sessionid`. The desktop profile's own
routes are named so the same assertions hold through its SPA catch-all.
"""

import json
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings, tag

from core import release
from devtools.api import CONTRACT_VERSION

REPO_VERSION = release.version_path().read_text().strip()


@tag('desktop')
class VersionEndpoint(TestCase):
    def get(self, path='/api/version/', method='get'):
        return getattr(self.client, method)(path, HTTP_ACCEPT='application/json')

    def assert_cacheable_and_cookieless(self, r):
        self.assertEqual(r['Cache-Control'], 'public, max-age=60')
        self.assertNotIn('Set-Cookie', r.headers)
        self.assertEqual(dict(r.cookies), {})

    def assert_answers(self):
        r = self.get()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'application/json; charset=utf-8')
        major, minor, _ = REPO_VERSION.split('.')
        self.assertEqual(
            json.loads(r.content),
            {
                'version': REPO_VERSION,
                'min_app_version': f'{major}.{minor}.0',
                'api_contract': None,
                'shell_contract': release.SHELL_CONTRACT_VERSION,
                'runner_contract': CONTRACT_VERSION,
                'extension_contract': release.EXTENSION_CONTRACT,
            },
        )
        self.assert_cacheable_and_cookieless(r)

    def test_anonymous_gets_the_release_with_no_redirect_and_no_cookie(self):
        self.assert_answers()

    @override_settings(ROOT_URLCONF='config.urls_desktop')
    def test_the_desktop_profile_routes_answer_the_same(self):
        self.assert_answers()

    @override_settings(SESSION_SAVE_EVERY_REQUEST=True)
    def test_a_signed_in_browser_on_hosted_gets_no_session_cookie_back(self):
        user = get_user_model().objects.create_user('v@example.com', 'v@example.com', 'pw')
        self.client.force_login(user)
        # The setting is live: any other API read re-sends the session cookie.
        self.assertIn('sessionid', self.get('/api/devtools/me/').cookies)
        r = self.get()
        self.assertEqual(json.loads(r.content)['version'], REPO_VERSION)
        self.assert_cacheable_and_cookieless(r)

    def test_head_and_options_answer_too(self):
        for method in ('head', 'options'):
            with self.subTest(method=method):
                r = self.get(method=method)
                self.assertEqual(r.status_code, 200)
                self.assert_cacheable_and_cookieless(r)

    def test_no_slash_is_not_this_route(self):
        # The desktop asks with the slash and refuses a redirect: only that path answers.
        self.assertNotEqual(self.get('/api/version').status_code, 200)

    def test_a_missing_or_malformed_version_is_503_uncached_then_recovers(self):
        self.addCleanup(release.version.cache_clear)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, 'VERSION')
            with mock.patch.object(release, 'version_path', return_value=path):
                for content in (None, 'not-a-version\n'):
                    if content is not None:
                        path.write_text(content)
                    release.version.cache_clear()
                    with self.assertLogs('varic.devtools', 'ERROR') as logged:
                        r = self.get()
                    self.assertEqual(r.status_code, 503, content)
                    self.assertEqual(r['Cache-Control'], 'no-store')
                    # The reason (a path on this server) is logged, never handed out.
                    self.assertEqual(json.loads(r.content), {'detail': 'Version unavailable'})
                    self.assertNotIn(tmp, r.content.decode())
                    self.assertIn(tmp, str(logged.records[0].exc_info[1]))
                    self.assertEqual([e.id for e in release.check_version()], ['core.E001'])
                path.write_text('1.5.2\n')
                self.assertEqual(json.loads(self.get().content)['version'], '1.5.2')
                self.assertEqual(release.check_version(), [])


class VersionOrder(SimpleTestCase):
    def test_the_floor_is_the_releases_minor(self):
        for release_, floor in (
            ('1.5.2', '1.5.0'),
            ('2.0.0', '2.0.0'),
            ('1.5', '1.5.0'),
            ('1.5.2-rc.1', '1.5.0'),
        ):
            self.assertEqual(release.min_app_version(release_), floor)

    def test_a_pre_release_sorts_before_its_release_never_as_ancient(self):
        ordered = [
            '0.2.47',
            '0.2.48-rc.1',
            '0.2.48-rc.2',
            '0.2.48-rc.10',
            '0.2.48',
            '0.2.49',
            '1.0',
        ]
        self.assertEqual(sorted(ordered, key=release.parse), ordered)
        self.assertEqual(release.parse('1.5'), release.parse('1.5.0'))
        self.assertEqual(release.parse('1.5.2+build.7'), release.parse('1.5.2'))

    def test_what_is_not_a_version_parses_to_none(self):
        for text in ('', 'unknown', 'v1.2.3', '1', '1.2.3.4', None):
            self.assertIsNone(release.parse(text), text)


class Skew(SimpleTestCase):
    def test_a_box_is_matched_differs_incompatible_or_unknown(self):
        for reported, server, verdict in (
            ('0.2.47', '0.2.47', 'match'),
            ('0.2.47+build.3', '0.2.47', 'match'),
            ('0.2.46', '0.2.47', 'differs'),
            ('0.2.48', '0.2.47', 'differs'),
            ('0.2.47-rc.1', '0.2.47', 'differs'),
            ('0.3.0', '0.2.47', 'incompatible'),
            ('0.1.9', '0.2.47', 'incompatible'),
            ('1.0.0', '0.2.47', 'incompatible'),
            ('', '0.2.47', 'unknown'),
            ('garbage', '0.2.47', 'unknown'),
            ('abc123f', '0.2.47', 'unknown'),
            ('0.2.47', '', 'unknown'),
        ):
            self.assertEqual(release.skew(reported, server), verdict, (reported, server))
