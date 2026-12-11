"""POST /change-password/ — a signed-in password user replaces their password.

Run: infra/scripts/backend_tests_sqlite.sh devtools.tests.test_change_password
"""

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase, tag

URL = '/api/devtools/change-password/'
OLD = 'authpass456'
NEW = 'brand-new-Passw0rd'


class ChangePasswordTest(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user('pw@test.com', 'pw@test.com', OLD)
        self.client.force_login(self.user)

    def _change(self, current=OLD, new=NEW, client=None):
        return (client or self.client).post(
            URL,
            data={'current_password': current, 'new_password': new},
            content_type='application/json',
        )

    def _login(self, password):
        return Client().post(
            '/api/devtools/login/',
            data={'email': 'pw@test.com', 'password': password},
            content_type='application/json',
        )

    @tag('desktop')
    def test_success_swaps_password_and_keeps_this_session(self):
        r = self._change()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json(), {'ok': True})
        self.assertEqual(self._login(NEW).status_code, 200)
        self.assertEqual(self._login(OLD).status_code, 401)
        self.assertEqual(self.client.get('/api/devtools/me/').status_code, 200)

    @tag('desktop')
    def test_success_signs_out_other_sessions(self):
        other = Client()
        other.force_login(self.user)
        self.assertEqual(other.get('/api/devtools/me/').status_code, 200)
        self.assertEqual(self._change().status_code, 200)
        self.assertEqual(other.get('/api/devtools/me/').status_code, 401)

    @tag('desktop')
    def test_wrong_current_is_400_not_401(self):
        r = self._change(current='nope-nope-nope')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()['detail'], 'Current password is wrong.')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(OLD))

    @tag('desktop')
    def test_weak_new_password_is_400_with_validator_messages(self):
        r = self._change(new='123')
        self.assertEqual(r.status_code, 400)
        self.assertIn('too short', r.json()['detail'])
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(OLD))

    @tag('desktop')
    def test_no_usable_password_is_400(self):
        self.user.set_unusable_password()
        self.user.save()
        self.client.force_login(self.user)
        r = self._change()
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()['detail'], 'This account has no password to change.')

    @tag('desktop')
    def test_unauthenticated_is_401(self):
        self.assertEqual(self._change(client=Client()).status_code, 401)

    @tag('desktop')
    def test_wrong_current_attempts_are_capped(self):
        for _ in range(5):
            self.assertEqual(self._change(current='wrong-wrong').status_code, 400)
        r = self._change()
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r.json()['detail'], 'Too many attempts. Try again later.')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(OLD))

    @tag('desktop')
    def test_me_reports_has_usable_password(self):
        self.assertIs(self.client.get('/api/devtools/me/').json()['has_usable_password'], True)
        self.user.set_unusable_password()
        self.user.save()
        self.client.force_login(self.user)
        self.assertIs(self.client.get('/api/devtools/me/').json()['has_usable_password'], False)


class NotBlankPasswordValidatorTest(TestCase):
    @tag('desktop')
    def test_whitespace_only_new_password_is_400(self):
        user = User.objects.create_user('blank@test.com', 'blank@test.com', OLD)
        self.client.force_login(user)
        r = self.client.post(
            URL,
            data={'current_password': OLD, 'new_password': ' ' * 12},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 400)
        self.assertIn('only spaces', r.json()['detail'])
        user.refresh_from_db()
        self.assertTrue(user.check_password(OLD))

    @tag('desktop')
    def test_validator_is_installed_for_every_password_path(self):
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError

        with self.assertRaises(ValidationError):
            validate_password('\t \n  \t   \n')
        validate_password(' padded but real pass ')  # spaces inside a real password are fine
