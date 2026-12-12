"""An invite link is its own front door: read the invite signed out, then join with a
password — a new account or an existing one — and land in the team, signed in.

    infra/scripts/backend_tests.sh devtools.tests.test_invite_join
"""

import secrets
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from ..models import EmailVerification, Workspace, WorkspaceInvite, WorkspaceMembership

PASSWORD = 'a-properly-long-one'


@override_settings(RESEND_API_KEY='', VARIC_SIGNUP='open')
class InviteJoinTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('j_admin', 'admin@acme.com', 'pw')
        self.ws = Workspace.objects.create(name='Acme', slug='acme-join', created_by=self.admin)
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=self.admin,
            role=WorkspaceMembership.Role.OWNER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        self.invite = self._invite('new@acme.com')

    def _invite(self, email, by=None, **kw):
        return WorkspaceInvite.objects.create(
            workspace=self.ws,
            email=email,
            token=secrets.token_urlsafe(32),
            created_by=by or self.admin,
            expires_at=kw.pop('expires_at', timezone.now() + timedelta(days=7)),
            **kw,
        )

    def _read(self, token=None):
        return self.client.get(f'/api/devtools/invitations/{token or self.invite.token}/')

    def _join(self, password=PASSWORD, token=None):
        self.client.get('/api/devtools/csrf/')
        return self.client.post(
            f'/api/devtools/invitations/{token or self.invite.token}/join/',
            data={'password': password},
            content_type='application/json',
        )

    def _seat(self, user):
        return WorkspaceMembership.objects.filter(workspace=self.ws, user=user).first()

    # ── GET /invitations/{token}/ ────────────────────────────────────────────

    def test_a_signed_out_visitor_reads_who_invited_them_where(self):
        r = self._read()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            r.json(),
            {
                'email': 'new@acme.com',
                'workspace_name': 'Acme',
                'inviter_name': 'j_admin',
                'has_account': False,
            },
        )

    def test_has_account_is_true_when_the_address_already_signs_in(self):
        User.objects.create_user('New@Acme.com', 'New@Acme.com', PASSWORD)
        self.assertTrue(self._read().json()['has_account'])

    def test_an_inviter_who_is_gone_reads_as_null(self):
        WorkspaceInvite.objects.filter(pk=self.invite.pk).update(created_by=None)
        self.assertIsNone(self._read().json()['inviter_name'])

    def test_a_dead_or_unknown_token_is_404(self):
        self.assertEqual(self._read('nope').status_code, 404)
        for change in (
            {'revoked': True},
            {'accepted_at': timezone.now()},
            {'expires_at': timezone.now() - timedelta(minutes=1)},
        ):
            inv = self._invite(f'{secrets.token_hex(3)}@acme.com', **change)
            self.assertEqual(self._read(inv.token).status_code, 404, change)

    # ── POST /invitations/{token}/join/ — no account yet ────────────────────

    def test_a_new_person_joins_seated_signed_in_with_no_personal_workspace(self):
        r = self._join()
        self.assertEqual(r.status_code, 200, r.content)
        user = User.objects.get(email='new@acme.com')
        self.assertEqual(user.username, 'new@acme.com')
        # Open mode: any account can mint an invite to any address and copy its link, so
        # the link proves nothing — the address is verified the usual way, later.
        self.assertFalse(EmailVerification.objects.get(user=user).is_verified)
        self.assertEqual(self._seat(user).status, WorkspaceMembership.Status.ACTIVE)
        self.assertEqual(self._seat(user).role, WorkspaceMembership.Role.MEMBER)
        self.invite.refresh_from_db()
        self.assertIsNotNone(self.invite.accepted_at)
        # Signed in, in the team, and nowhere else.
        self.assertEqual(self.client.get('/api/devtools/me/').json()['email'], 'new@acme.com')
        self.assertEqual(self.client.session['active_workspace_id'], self.ws.id)
        self.assertEqual(
            [w['slug'] for w in self.client.get('/api/devtools/workspaces/').json()],
            ['acme-join'],
        )

    def test_an_open_mode_joiner_verifies_later_with_the_issued_code(self):
        """No detour at join; the Account banner's /verify-email path finishes it."""
        self.assertEqual(self._join().status_code, 200)
        ev = EmailVerification.objects.get(user__email='new@acme.com')
        self.assertTrue(ev.code)
        r = self.client.post(
            '/api/devtools/verify-email/', data={'code': ev.code}, content_type='application/json'
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(self.client.get('/api/devtools/me/').json()['email_verified'])

    def test_a_weak_password_is_refused_and_creates_nothing(self):
        r = self._join(password='123')
        self.assertEqual(r.status_code, 400, r.content)
        self.assertFalse(User.objects.filter(email='new@acme.com').exists())
        self.invite.refresh_from_db()
        self.assertIsNone(self.invite.accepted_at)

    def test_a_password_like_the_address_is_refused_server_side(self):
        r = self._join(password='new@acme.com1')
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('similar to the email', r.json()['detail'])
        self.assertNotIn('username', r.json()['detail'])
        self.assertFalse(User.objects.filter(email='new@acme.com').exists())

    def test_the_token_is_spent_once(self):
        self.assertEqual(self._join().status_code, 200)
        self.client.logout()
        self.assertEqual(self._join().status_code, 404)

    def test_a_dead_token_joins_nobody(self):
        for change in (
            {'revoked': True},
            {'accepted_at': timezone.now()},
            {'expires_at': timezone.now() - timedelta(minutes=1)},
        ):
            email = f'{secrets.token_hex(3)}@acme.com'
            inv = self._invite(email, **change)
            self.assertEqual(self._join(token=inv.token).status_code, 404, change)
            self.assertFalse(User.objects.filter(email=email).exists())

    # ── POST /invitations/{token}/join/ — account exists ────────────────────

    def test_an_existing_account_joins_with_its_password(self):
        user = User.objects.create_user('new@acme.com', 'new@acme.com', PASSWORD)
        r = self._join()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self._seat(user).status, WorkspaceMembership.Status.ACTIVE)
        self.assertEqual(self.client.get('/api/devtools/me/').json()['id'], user.id)
        self.assertEqual(self.client.session['active_workspace_id'], self.ws.id)

    def test_an_existing_unverified_account_stays_unverified_in_open_mode(self):
        user = User.objects.create_user('new@acme.com', 'new@acme.com', PASSWORD)
        EmailVerification.objects.create(user=user, email='new@acme.com', code='1', token='t')
        self.assertEqual(self._join().status_code, 200)
        self.assertFalse(EmailVerification.objects.get(user=user).is_verified)

    def test_an_active_member_joining_again_is_a_no_op_that_spends_the_invite(self):
        user = User.objects.create_user('new@acme.com', 'new@acme.com', PASSWORD)
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=user,
            role=WorkspaceMembership.Role.ADMIN,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        self.assertEqual(self._join().status_code, 200)
        self.assertEqual(self._seat(user).role, WorkspaceMembership.Role.ADMIN)
        self.invite.refresh_from_db()
        self.assertIsNotNone(self.invite.accepted_at)

    def test_a_suspended_member_is_refused_and_stays_suspended(self):
        user = User.objects.create_user('new@acme.com', 'new@acme.com', PASSWORD)
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=user,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.SUSPENDED,
        )
        r = self._join()
        self.assertEqual(r.status_code, 409, r.content)
        self.assertIn('suspended', r.json()['detail'])
        self.assertEqual(self._seat(user).status, WorkspaceMembership.Status.SUSPENDED)
        self.invite.refresh_from_db()
        self.assertIsNone(self.invite.accepted_at)
        self.assertFalse(self.client.get('/api/devtools/cloud-session/').json()['connected'])
        # The signed-in accept refuses the same way.
        self.client.force_login(user)
        self.client.get('/api/devtools/csrf/')
        r = self.client.post(f'/api/devtools/invitations/{self.invite.token}/accept/')
        self.assertEqual(r.status_code, 409, r.content)
        self.assertEqual(self._seat(user).status, WorkspaceMembership.Status.SUSPENDED)

    def test_a_username_squatter_is_no_account_and_joining_over_it_is_a_409_not_a_500(self):
        User.objects.create_user('new@acme.com', '', 'pw')  # legacy: address as username only
        self.assertFalse(self._read().json()['has_account'])
        r = self._join()
        self.assertEqual(r.status_code, 409, r.content)
        self.assertIn('already has an account', r.json()['detail'])
        self.invite.refresh_from_db()
        self.assertIsNone(self.invite.accepted_at)

    @override_settings(VARIC_SIGNUP='invite')
    def test_an_existing_proof_is_never_rewritten(self):
        User.objects.filter(pk=self.admin.pk).update(is_staff=True)
        user = User.objects.create_user('new@acme.com', 'new@acme.com', PASSWORD)
        then = timezone.now() - timedelta(days=30)
        EmailVerification.objects.create(
            user=user, email='new@acme.com', code='1', token='t', verified_at=then
        )
        self.assertEqual(self._join().status_code, 200)
        self.assertEqual(EmailVerification.objects.get(user=user).verified_at, then)

    def test_an_in_app_invited_seat_is_completed_not_duplicated(self):
        user = User.objects.create_user('new@acme.com', 'new@acme.com', PASSWORD)
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=user,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.INVITED,
        )
        self.client.force_login(user)
        self.client.get('/api/devtools/csrf/')
        url = f'/api/devtools/invitations/{self.invite.token}/accept/'
        self.assertEqual(self.client.post(url).status_code, 200)
        self.assertEqual(self._seat(user).status, WorkspaceMembership.Status.ACTIVE)
        # A double submit loses cleanly.
        self.assertEqual(self.client.post(url).status_code, 404)

    def test_redeem_refuses_to_run_outside_a_transaction(self):
        user = User.objects.create_user('new@acme.com', 'new@acme.com', PASSWORD)
        from django.db import transaction

        with mock.patch.object(transaction.get_connection(), 'in_atomic_block', False):
            with self.assertRaises(AssertionError):
                self.invite.redeem(user)

    def test_a_wrong_password_says_so_and_joins_nothing(self):
        user = User.objects.create_user('new@acme.com', 'new@acme.com', PASSWORD)
        r = self._join(password='not-the-password')
        self.assertEqual(r.status_code, 401, r.content)
        self.assertEqual(r.json()['detail'], "That password doesn't match this account.")
        self.assertIsNone(self._seat(user))
        self.invite.refresh_from_db()
        self.assertIsNone(self.invite.accepted_at)
        self.assertEqual(self.client.get('/api/devtools/cloud-session/').json()['connected'], False)

    def test_joining_needs_csrf(self):
        from django.test import Client

        r = Client(enforce_csrf_checks=True).post(
            f'/api/devtools/invitations/{self.invite.token}/join/',
            data={'password': PASSWORD},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 403)
        self.assertFalse(User.objects.filter(email='new@acme.com').exists())

    # ── R443 invite-only mode ───────────────────────────────────────────────

    @override_settings(VARIC_SIGNUP='invite')
    def test_invite_only_hides_a_non_staff_invite_from_a_new_person(self):
        self.assertEqual(self._read().status_code, 404)
        self.assertEqual(self._join().status_code, 404)
        self.assertFalse(User.objects.filter(email='new@acme.com').exists())

    @override_settings(VARIC_SIGNUP='invite')
    def test_invite_only_admits_a_staff_invite_with_the_address_proved(self):
        User.objects.filter(pk=self.admin.pk).update(is_staff=True)
        self.assertEqual(self._read().status_code, 200)
        self.assertEqual(self._join().status_code, 200)
        user = User.objects.get(email='new@acme.com')
        self.assertTrue(EmailVerification.objects.get(user=user).is_verified)

    @override_settings(VARIC_SIGNUP='invite')
    def test_invite_only_never_blocks_an_existing_account(self):
        User.objects.create_user('new@acme.com', 'new@acme.com', PASSWORD)
        self.assertEqual(self._read().status_code, 200)
        self.assertEqual(self._join().status_code, 200)


@override_settings(RESEND_API_KEY='')
class InviteBatchTest(TestCase):
    """Revoking frees an address at once, and the batch says why each one was not sent."""

    def setUp(self):
        self.admin = User.objects.create_user('b_admin', 'admin@acme.com', 'pw')
        self.member = User.objects.create_user('b_member', 'member@acme.com', 'pw')
        self.ws = Workspace.objects.create(name='Acme', slug='acme-batch', created_by=self.admin)
        for user, role in (
            (self.admin, WorkspaceMembership.Role.OWNER),
            (self.member, WorkspaceMembership.Role.MEMBER),
        ):
            WorkspaceMembership.objects.create(
                workspace=self.ws, user=user, role=role, status=WorkspaceMembership.Status.ACTIVE
            )
        self.client.force_login(self.admin)
        self.client.get('/api/devtools/csrf/')

    def _invite(self, emails):
        return self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/invitations/',
            data={'emails': emails},
            content_type='application/json',
        ).json()

    def _revoke(self, invite_id):
        return self.client.delete(f'/api/devtools/workspaces/{self.ws.id}/invitations/{invite_id}/')

    def test_revoking_keeps_the_row_and_frees_the_address_at_once(self):
        [row] = self._invite(['x@acme.com'])['invited']
        self.assertEqual(self._revoke(row['id']).status_code, 200)
        old = WorkspaceInvite.objects.get(pk=row['id'])
        self.assertTrue(old.revoked)
        again = self._invite(['x@acme.com'])
        self.assertEqual([i['email'] for i in again['invited']], ['x@acme.com'])
        self.assertEqual(again['skipped'], [])
        # A new row: the revoked one is never resurrected, and its link stays dead.
        self.assertNotEqual(again['invited'][0]['id'], row['id'])
        old.refresh_from_db()
        self.assertTrue(old.revoked)
        self.assertFalse(old.is_usable())

    def test_revoke_and_reinvite_cannot_beat_the_daily_cap(self):
        with mock.patch('devtools.api.members.INVITES_PER_DAY', 3):
            for _ in range(3):
                [row] = self._invite(['loop@acme.com'])['invited']
                self._revoke(row['id'])
            body = self._invite(['loop@acme.com'])
        self.assertEqual(body['invited'], [])
        self.assertEqual(body['skipped'], [{'email': 'loop@acme.com', 'reason': 'daily_limit'}])

    def test_each_skip_carries_its_reason(self):
        self._invite(['pending@acme.com'])
        body = self._invite(['member@acme.com', 'pending@acme.com', 'not-an-email', 'ok@acme.com'])
        self.assertEqual([i['email'] for i in body['invited']], ['ok@acme.com'])
        self.assertEqual(
            body['skipped'],
            [
                {'email': 'member@acme.com', 'reason': 'already_member'},
                {'email': 'pending@acme.com', 'reason': 'already_invited'},
                {'email': 'not-an-email', 'reason': 'invalid_email'},
            ],
        )

    def test_an_address_gets_one_mail_an_hour_across_workspaces(self):
        other = Workspace.objects.create(name='Other', slug='other-batch', created_by=self.admin)
        WorkspaceInvite.objects.create(
            workspace=other,
            email='shared@acme.com',
            token=secrets.token_urlsafe(32),
            created_by=self.admin,
            expires_at=timezone.now() + timedelta(days=7),
        )
        self.assertEqual(
            self._invite(['shared@acme.com'])['skipped'],
            [{'email': 'shared@acme.com', 'reason': 'recently_invited'}],
        )

    def test_an_expired_invite_can_be_resent_at_once(self):
        self._invite(['late@acme.com'])
        WorkspaceInvite.objects.filter(email='late@acme.com').update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )
        body = self._invite(['late@acme.com'])
        self.assertEqual([i['email'] for i in body['invited']], ['late@acme.com'])
        # The dead one is superseded, so the roster lists the address once.
        roster = self.client.get(f'/api/devtools/workspaces/{self.ws.id}/members/').json()
        self.assertEqual([i['email'] for i in roster['invitations']], ['late@acme.com'])

    def test_blank_entries_are_dropped_silently(self):
        body = self._invite(['', '  ', 'ok@acme.com'])
        self.assertEqual([i['email'] for i in body['invited']], ['ok@acme.com'])
        self.assertEqual(body['skipped'], [])

    def test_the_daily_cap_counts_only_what_was_created_and_names_the_rest(self):
        with mock.patch('devtools.api.members.INVITES_PER_DAY', 2):
            self._invite(['member@acme.com', 'bad', 'a@acme.com'])  # one created
            body = self._invite(['b@acme.com', 'c@acme.com'])
        self.assertEqual([i['email'] for i in body['invited']], ['b@acme.com'])
        self.assertEqual(body['skipped'], [{'email': 'c@acme.com', 'reason': 'daily_limit'}])
