"""`core.desktop_http`: a request that lost the wait for SQLite's one write lock gets
503 JSON, wherever the lock error surfaced.

    infra/scripts/backend_tests_sqlite.sh core.tests.test_desktop_http

The middleware list is named here, not inherited, so these run on Postgres too.
"""

from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.sessions.backends.base import UpdateError
from django.contrib.sessions.backends.db import SessionStore
from django.db import IntegrityError, OperationalError
from django.test import SimpleTestCase, TestCase, override_settings, tag

from ..desktop_http import BUSY, is_locked

LOCKED = OperationalError('database is locked')
MIDDLEWARE = [
    'core.desktop_http.BusySessionMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
]


@tag('desktop')
class IsLocked(SimpleTestCase):
    def test_the_lock_error_itself(self):
        self.assertTrue(is_locked(LOCKED))
        self.assertTrue(is_locked(OperationalError('database table is locked')))

    def test_the_lock_error_under_what_django_raised_over_it(self):
        try:
            try:
                raise LOCKED
            except OperationalError:
                raise UpdateError  # what the session backend does
        except UpdateError as exc:
            self.assertTrue(is_locked(exc))

    def test_other_database_errors_are_not_busy(self):
        self.assertFalse(is_locked(OperationalError('no such table: x')))
        self.assertFalse(is_locked(IntegrityError('UNIQUE constraint failed')))
        self.assertFalse(is_locked(UpdateError()))
        self.assertFalse(is_locked(ValueError('database is locked')))


@tag('desktop')
@override_settings(MIDDLEWARE=MIDDLEWARE)
class BusyResponses(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('u@example.com', email='u@example.com')
        self.client.force_login(self.user)
        self.client.raise_request_exception = False

    def assertBusy(self, response):
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response['Content-Type'], 'application/json')
        self.assertEqual(response.json(), BUSY)
        self.assertEqual(response['Retry-After'], '2')

    def test_a_lock_error_in_the_view_is_503_json(self):
        with (
            mock.patch('devtools.api.auth.api._email_verified', side_effect=LOCKED),
            self.assertLogs('varic.http', 'WARNING') as logs,
        ):
            self.assertBusy(self.client.get('/api/devtools/me/'))
        self.assertIn('GET /api/devtools/me/', logs.output[0])

    def test_a_lock_error_saving_the_session_is_503_json_not_a_400_page(self):
        def save(store, must_create=False):
            try:
                raise LOCKED
            except OperationalError:
                raise UpdateError  # exactly what `SessionStore.save` does with it

        with (
            override_settings(SESSION_SAVE_EVERY_REQUEST=True),
            mock.patch.object(SessionStore, 'save', save),
            self.assertLogs('varic.http', 'WARNING') as logs,
        ):
            self.assertBusy(self.client.get('/api/devtools/me/'))
        self.assertIn('session save', logs.output[0])

    def test_any_other_error_in_the_view_is_still_a_500(self):
        with (
            mock.patch('devtools.api.auth.api._email_verified', side_effect=ValueError('x')),
            self.assertLogs('django.request', 'ERROR'),
        ):
            self.assertEqual(self.client.get('/api/devtools/me/').status_code, 500)

    def test_a_session_really_deleted_mid_request_is_still_djangos_400(self):
        with (
            override_settings(SESSION_SAVE_EVERY_REQUEST=True),
            mock.patch.object(SessionStore, 'save', side_effect=UpdateError),
            self.assertLogs('django.request', 'WARNING'),
        ):
            self.assertEqual(self.client.get('/api/devtools/me/').status_code, 400)

    def test_a_request_that_hits_no_lock_is_untouched(self):
        response = self.client.get('/api/devtools/me/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['email'], 'u@example.com')


@tag('desktop')
class DesktopProfileWiring(SimpleTestCase):
    def test_the_desktop_profile_swaps_it_in_for_the_session_middleware(self):
        from django.conf import settings

        if settings.BACKGROUND_BACKEND != 'threads':
            self.skipTest('desktop profile only')
        self.assertIn('core.desktop_http.BusySessionMiddleware', settings.MIDDLEWARE)
        self.assertNotIn(
            'django.contrib.sessions.middleware.SessionMiddleware', settings.MIDDLEWARE
        )
        self.assertIs(settings.SESSION_SAVE_EVERY_REQUEST, False)
