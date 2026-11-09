"""R443: in invite mode, account creation needs a valid unexpired invite for that email,
from a server admin (staff) or for a workspace a server admin created; such a redeemed
invite needs no separate email verification. Open mode verifies email exactly as before.

    infra/scripts/backend_tests.sh devtools.tests.test_signup_mode
"""

import os
import secrets
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from ..models import EmailVerification, Workspace, WorkspaceInvite, WorkspaceMembership

BACKEND = Path(__file__).resolve().parents[2]


@override_settings(RESEND_API_KEY='')
class SignupModeTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('sm_admin', 'admin@acme.com', 'pw', is_staff=True)
        self.ws = Workspace.objects.create(name='Acme', slug='acme-signup', created_by=self.admin)
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=self.admin,
            role=WorkspaceMembership.Role.OWNER,
            status=WorkspaceMembership.Status.ACTIVE,
        )

    def _invite(self, email, workspace=None, by=None, **kw):
        return WorkspaceInvite.objects.create(
            workspace=workspace or self.ws,
            email=email,
            token=secrets.token_urlsafe(32),
            created_by=by or self.admin,
            expires_at=kw.pop('expires_at', timezone.now() + timedelta(days=7)),
            **kw,
        )

    def _signup(self, email, token=None):
        self.client.get('/api/devtools/csrf/')
        data = {'email': email, 'password': 'a-properly-long-one'}
        if token:
            data['invite_token'] = token
        return self.client.post('/api/devtools/signup/', content_type='application/json', data=data)

    def _assert_refused(self, r, email):
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(r.json()['code'], 'invite_required')
        self.assertFalse(User.objects.filter(email=email).exists())

    def test_open_mode_is_the_default_and_signs_up_without_an_invite(self):
        r = self._signup('open@acme.com')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()['verification_required'])
        self.assertFalse(EmailVerification.objects.get(user__email='open@acme.com').is_verified)

    @override_settings(VARIC_SIGNUP='invite')
    def test_invite_mode_refuses_signup_without_a_token(self):
        self._assert_refused(self._signup('nobody@acme.com'), 'nobody@acme.com')

    @override_settings(VARIC_SIGNUP='invite')
    def test_invite_mode_refuses_a_token_bound_to_another_email(self):
        inv = self._invite('invited@acme.com')
        self._assert_refused(self._signup('forwarded@acme.com', inv.token), 'forwarded@acme.com')
        inv.refresh_from_db()
        self.assertIsNone(inv.accepted_at)

    @override_settings(VARIC_SIGNUP='invite')
    def test_invite_mode_refuses_an_expired_token(self):
        inv = self._invite('late@acme.com', expires_at=timezone.now() - timedelta(minutes=1))
        self._assert_refused(self._signup('late@acme.com', inv.token), 'late@acme.com')

    @override_settings(VARIC_SIGNUP='invite')
    def test_invite_mode_refuses_an_already_redeemed_token(self):
        inv = self._invite('twice@acme.com', accepted_at=timezone.now())
        self._assert_refused(self._signup('twice@acme.com', inv.token), 'twice@acme.com')

    @override_settings(VARIC_SIGNUP='invite')
    def test_invite_mode_accepts_a_valid_token_and_the_address_is_verified(self):
        inv = self._invite('Welcome@acme.com')
        r = self._signup('welcome@acme.com', inv.token)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()['verification_required'])
        self.assertIsNone(r.json()['dev_code'])
        user = User.objects.get(email='welcome@acme.com')
        self.assertTrue(EmailVerification.objects.get(user=user).is_verified)
        self.assertTrue(WorkspaceMembership.objects.filter(workspace=self.ws, user=user).exists())
        inv.refresh_from_db()
        self.assertIsNotNone(inv.accepted_at)

    def _non_staff_workspace(self):
        user = User.objects.create_user('sm_user', 'user@acme.com', 'pw')
        ws = Workspace.objects.create(name='Mine', slug='mine-signup', created_by=user)
        WorkspaceMembership.objects.create(
            workspace=ws,
            user=user,
            role=WorkspaceMembership.Role.OWNER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        return user, ws

    @override_settings(VARIC_SIGNUP='invite')
    def test_invite_mode_refuses_an_invite_from_a_non_staff_users_own_workspace(self):
        user, ws = self._non_staff_workspace()
        inv = self._invite('squat@acme.com', workspace=ws, by=user)
        self._assert_refused(self._signup('squat@acme.com', inv.token), 'squat@acme.com')
        inv.refresh_from_db()
        self.assertIsNone(inv.accepted_at)

    @override_settings(VARIC_SIGNUP='invite')
    def test_invite_mode_accepts_a_non_staff_admins_invite_to_a_workspace_staff_created(self):
        member = User.objects.create_user('sm_member', 'member@acme.com', 'pw')
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=member,
            role=WorkspaceMembership.Role.ADMIN,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        inv = self._invite('teammate@acme.com', by=member)
        r = self._signup('teammate@acme.com', inv.token)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()['verification_required'])

    @override_settings(VARIC_SIGNUP='invite')
    def test_invite_mode_accepts_a_staff_invite_to_any_workspace(self):
        _, ws = self._non_staff_workspace()
        inv = self._invite('staffpick@acme.com', workspace=ws)
        r = self._signup('staffpick@acme.com', inv.token)
        self.assertEqual(r.status_code, 200, r.content)

    def test_open_mode_redeemed_invite_still_needs_email_verification(self):
        user, ws = self._non_staff_workspace()
        inv = self._invite('openinv@acme.com', workspace=ws, by=user)
        r = self._signup('openinv@acme.com', inv.token)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()['verification_required'])
        new = User.objects.get(email='openinv@acme.com')
        self.assertFalse(EmailVerification.objects.get(user=new).is_verified)
        self.assertTrue(WorkspaceMembership.objects.filter(workspace=ws, user=new).exists())
        inv.refresh_from_db()
        self.assertIsNotNone(inv.accepted_at)

    def test_open_mode_unusable_token_still_signs_up_unverified(self):
        r = self._signup('stranger@acme.com', 'not-a-real-token')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()['verification_required'])


class SignupModeSettingTest(SimpleTestCase):
    def _boot(self, value):
        env = {**os.environ, 'VARIC_SIGNUP': value, 'DJANGO_DEBUG': 'True'}
        return subprocess.run(
            [sys.executable, '-c', 'import config.settings as s; print(s.VARIC_SIGNUP)'],
            cwd=BACKEND,
            env=env,
            capture_output=True,
            text=True,
        )

    def test_an_unknown_mode_refuses_to_start(self):
        p = self._boot('closed')
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('VARIC_SIGNUP', p.stderr)

    def test_invite_is_accepted(self):
        p = self._boot('invite')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), 'invite')
