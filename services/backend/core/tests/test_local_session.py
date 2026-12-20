"""The desktop app's sign-in: one fixed user, opened by the token the app started the
server with. On hosted the route does not exist.

    infra/scripts/backend_tests_sqlite.sh core.tests.test_local_session     # the route
    infra/scripts/backend_tests.sh core.tests.test_local_session            # its absence

The route is registered at import, only when `VARIC_HOST_TOKEN` is set, so which half of
this module runs is decided by the profile the suite booted with — not by
`override_settings`, which cannot add or remove a route.
"""

import io
import shutil
import subprocess
import tempfile
from unittest import skipIf, skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings, tag

from devtools.api.auth import LOCAL_USER_EMAIL, ensure_local_user
from devtools.models import WorkspaceMembership

URL = '/api/devtools/auth/local-session/'
TOKEN = getattr(settings, 'VARIC_HOST_TOKEN', '')


@tag('desktop')
@skipUnless(TOKEN, 'desktop profile only: hosted has no VARIC_HOST_TOKEN')
class LocalSession(TestCase):
    def setUp(self):
        # CSRF enforced, as in the app: this is the one mutation that needs no CSRF token.
        self.client = Client(enforce_csrf_checks=True)

    def sign_in(self, client=None):
        return (client or self.client).post(URL, HTTP_X_VARIC_HOST_TOKEN=TOKEN)

    def create_project(self):
        folder = tempfile.mkdtemp(prefix='here-')
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        subprocess.run(['git', 'init', '-q', '-b', 'main', folder], check=True)
        csrf = self.client.cookies.get('csrftoken')
        return self.client.post(
            '/api/devtools/projects/',
            {'name': 'here', 'repo_path': folder},
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf.value if csrf else '',
        )

    def test_the_apps_token_signs_in_the_installs_user_and_a_project_create_works(self):
        response = self.sign_in()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['email'], LOCAL_USER_EMAIL)
        self.assertEqual(self.client.get('/api/devtools/me/').json()['email'], LOCAL_USER_EMAIL)
        self.assertEqual(self.create_project().status_code, 200)

    def test_without_the_token_or_with_a_wrong_one_it_is_403_and_nobody_is_signed_in(self):
        wrong = [
            {},
            {'HTTP_X_VARIC_HOST_TOKEN': ''},
            {'HTTP_X_VARIC_HOST_TOKEN': TOKEN[:-1]},
            {'HTTP_X_VARIC_HOST_TOKEN': TOKEN + 'x'},
            {'HTTP_X_VARIC_HOST_TOKEN': 'x' * len(TOKEN)},
            {'HTTP_X_VARIC_HOST_TOKEN': 'tökén'},  # not ASCII: must be a 403, not a 500
        ]
        for headers in wrong:
            with self.subTest(headers=headers):
                response = self.client.post(URL, **headers)
                self.assertEqual(response.status_code, 403)
                self.assertNotIn(TOKEN, response.content.decode())
        self.assertFalse(get_user_model().objects.exists())
        self.assertEqual(self.client.get('/api/devtools/me/').status_code, 401)

    def test_with_no_session_a_project_create_is_401(self):
        self.client.get('/api/devtools/csrf/')
        self.assertEqual(self.create_project().status_code, 401)

    def test_signing_in_twice_is_one_user_with_one_workspace(self):
        first = self.sign_in().json()['id']
        second = self.sign_in(Client()).json()['id']
        self.assertEqual(first, second)
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertEqual(WorkspaceMembership.objects.filter(user_id=first).count(), 1)

    def test_the_first_workspace_is_my_workspace_and_more_can_be_made(self):
        self.sign_in()
        self.client.get('/api/devtools/csrf/')

        def names():
            return sorted(w['name'] for w in self.client.get('/api/devtools/workspaces/').json())

        self.assertEqual(names(), ['My workspace'])
        response = self.client.post(
            '/api/devtools/workspaces/',
            {'name': 'Side project'},
            content_type='application/json',
            HTTP_X_CSRFTOKEN=self.client.cookies['csrftoken'].value,
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(names(), ['My workspace', 'Side project'])

    def test_the_user_has_no_password_so_the_login_form_cannot_open_it(self):
        user = ensure_local_user()
        self.assertFalse(user.has_usable_password())
        self.client.get('/api/devtools/csrf/')
        response = self.client.post(
            '/api/devtools/login/',
            {'email': LOCAL_USER_EMAIL, 'password': ''},
            content_type='application/json',
            HTTP_X_CSRFTOKEN=self.client.cookies['csrftoken'].value,
        )
        self.assertEqual(response.status_code, 401)

    def test_sign_up_is_closed(self):
        self.client.get('/api/devtools/csrf/')
        response = self.client.post(
            '/api/devtools/signup/',
            {'email': 'someone@example.com', 'password': 'a-long-Passw0rd-not-real'},
            content_type='application/json',
            HTTP_X_CSRFTOKEN=self.client.cookies['csrftoken'].value,
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['code'], 'invite_required')
        self.assertFalse(get_user_model().objects.exists())

    def test_a_get_is_not_allowed(self):
        self.assertEqual(self.client.get(URL, HTTP_X_VARIC_HOST_TOKEN=TOKEN).status_code, 405)

    def test_the_command_makes_the_same_user_and_is_safe_to_repeat(self):
        out = io.StringIO()
        call_command('ensure_local_user', stdout=out)
        call_command('ensure_local_user', stdout=out)
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertEqual(self.sign_in().json()['id'], get_user_model().objects.get().id)
        self.assertIn(LOCAL_USER_EMAIL, out.getvalue())


@skipIf(TOKEN, 'hosted profile only')
class NoSuchRouteOnHosted(TestCase):
    def test_it_answers_exactly_as_a_path_that_was_never_a_route(self):
        headers = {'HTTP_X_VARIC_HOST_TOKEN': 'x' * 64}
        real = self.client.post(URL, **headers)
        never = self.client.post('/api/devtools/auth/no-such-thing/', **headers)
        self.assertEqual(real.status_code, 404)
        self.assertEqual((real.status_code, real.content), (never.status_code, never.content))
        self.assertEqual(
            self.client.get(URL).content, self.client.get(never.request['PATH_INFO']).content
        )

    def test_it_is_not_in_the_api_schema(self):
        schema = self.client.get('/api/openapi.json')
        self.assertNotIn('local-session', schema.content.decode())

    def test_setting_a_token_later_does_not_conjure_the_route(self):
        with override_settings(VARIC_HOST_TOKEN='x' * 64):
            response = self.client.post(URL, HTTP_X_VARIC_HOST_TOKEN='x' * 64)
        self.assertEqual(response.status_code, 404)

    def test_the_command_refuses(self):
        with self.assertRaises(CommandError):
            call_command('ensure_local_user')
        self.assertFalse(get_user_model().objects.exists())
