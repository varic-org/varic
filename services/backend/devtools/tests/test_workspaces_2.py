from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from ..factories import (
    workspace_for,
)
from ..models import (
    EmailVerification,
    Project,
    Workspace,
    WorkspaceInvite,
    WorkspaceMembership,
)


@override_settings(RESEND_API_KEY='')
class WorkspaceRosterAndInviteTest(TestCase):
    """The Teams settings surface. Every guarantee here is one the UI draws."""

    def setUp(self):
        self.admin = User.objects.create_user('r_admin', 'admin@acme.com', 'pw')
        self.member = User.objects.create_user('r_member', 'member@acme.com', 'pw')
        self.outsider = User.objects.create_user('r_out', 'out@other.com', 'pw')
        self.ws = Workspace.objects.create(name='Acme', slug='acme-roster', created_by=self.admin)
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=self.admin,
            role=WorkspaceMembership.Role.OWNER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=self.member,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        workspace_for(self.outsider)

    def _roster(self):
        return self.client.get(f'/api/devtools/workspaces/{self.ws.id}/members/')

    def _invite(self, emails):
        self.client.get('/api/devtools/csrf/')
        return self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/invitations/',
            data={'emails': emails},
            content_type='application/json',
        )

    def test_the_roster_answers_the_whole_pane_in_one_read(self):
        """Members, requests and invitations together — three round-trips would let
        the tab counts disagree with each other."""
        self.client.force_login(self.admin)
        body = self._roster().json()
        self.assertEqual(set(body) >= {'members', 'requests', 'invitations', 'is_admin'}, True)
        self.assertEqual(body['member_count'], 2)
        self.assertTrue(body['is_admin'])

    def test_a_plain_member_may_read_it_but_is_not_admin(self):
        self.client.force_login(self.member)
        body = self._roster().json()
        self.assertEqual(body['member_count'], 2)
        self.assertFalse(body['is_admin'], 'is_admin gates the destructive controls')

    def test_an_outsider_cannot_read_it(self):
        self.client.force_login(self.outsider)
        self.assertEqual(self._roster().status_code, 403)

    def test_the_roster_carries_no_role(self):
        """No role field, because role changes nothing a person can do and nothing can
        change it. Shipping one would invite a UI control that lies."""
        self.client.force_login(self.admin)
        self.assertNotIn('role', self._roster().json()['members'][0])

    def test_inviting_reports_only_what_it_created(self):
        """Partial success is the normal case: one bad address in a paste of six must
        not lose the other five, and an existing member is skipped, not an error."""
        self.client.force_login(self.admin)
        r = self._invite(['new@acme.com', 'member@acme.com', 'not-an-email'])
        self.assertEqual(r.status_code, 200)
        self.assertEqual([i['email'] for i in r.json()['invited']], ['new@acme.com'])
        self.assertEqual(
            [s['reason'] for s in r.json()['skipped']], ['already_member', 'invalid_email']
        )

    def test_an_invitation_shows_up_as_pending(self):
        self.client.force_login(self.admin)
        self._invite(['pending@acme.com'])
        self.assertEqual(
            [i['email'] for i in self._roster().json()['invitations']], ['pending@acme.com']
        )

    def test_a_plain_member_cannot_invite(self):
        self.client.force_login(self.member)
        self.assertEqual(self._invite(['x@acme.com']).status_code, 403)

    def test_accepting_is_bound_to_the_invited_address(self):
        """A forwarded invitation is inert — that is what makes per-person invitations
        safe without a use cap or revocation."""
        self.client.force_login(self.admin)
        self._invite(['invitee@acme.com'])
        token = WorkspaceInvite.objects.get(email='invitee@acme.com').token
        wrong = User.objects.create_user('r_wrong', 'someone.else@acme.com', 'pw')
        self.client.force_login(wrong)
        self.client.get('/api/devtools/csrf/')
        r = self.client.post(f'/api/devtools/invitations/{token}/accept/')
        self.assertEqual(r.status_code, 403)
        self.assertIn('invitee@acme.com', r.json()['detail'])

    def test_the_invited_person_can_accept_once(self):
        self.client.force_login(self.admin)
        self._invite(['invitee2@acme.com'])
        token = WorkspaceInvite.objects.get(email='invitee2@acme.com').token
        invitee = User.objects.create_user('r_inv', 'invitee2@acme.com', 'pw')
        self.client.force_login(invitee)
        self.client.get('/api/devtools/csrf/')
        self.assertEqual(
            self.client.post(f'/api/devtools/invitations/{token}/accept/').status_code, 200
        )
        # Spent: a second attempt is refused rather than silently re-joining.
        self.assertEqual(
            self.client.post(f'/api/devtools/invitations/{token}/accept/').status_code, 404
        )

    def test_suspending_revokes_reach_and_restoring_returns_it(self):
        project = Project.objects.create(
            name='P', github_repo='https://github.com/o/p', owner=self.admin, workspace=self.ws
        )
        self.client.force_login(self.member)
        self.assertEqual(
            [p['id'] for p in self.client.get('/api/devtools/projects/').json()], [project.id]
        )
        self.client.force_login(self.admin)
        self.client.get('/api/devtools/csrf/')
        self.client.post(f'/api/devtools/workspaces/{self.ws.id}/members/{self.member.id}/suspend/')
        self.client.force_login(self.member)
        self.assertEqual(
            self.client.get('/api/devtools/projects/').json(),
            [],
            'suspension must take effect on the next request',
        )
        self.client.force_login(self.admin)
        self.client.get('/api/devtools/csrf/')
        self.client.post(f'/api/devtools/workspaces/{self.ws.id}/members/{self.member.id}/restore/')
        self.client.force_login(self.member)
        self.assertEqual(len(self.client.get('/api/devtools/projects/').json()), 1)

    def test_the_last_owner_cannot_be_suspended(self):
        self.client.force_login(self.admin)
        self.client.get('/api/devtools/csrf/')
        r = self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/members/{self.admin.id}/suspend/'
        )
        self.assertEqual(r.status_code, 409)

    def test_renaming_works_but_the_slug_is_fixed(self):
        """The slug is in every invitation URL already sent — editing it would break
        them silently."""
        self.client.force_login(self.admin)
        self.client.get('/api/devtools/csrf/')
        r = self.client.patch(
            f'/api/devtools/workspaces/{self.ws.id}/',
            data={'name': 'Acme Corp'},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200)
        self.ws.refresh_from_db()
        self.assertEqual(self.ws.name, 'Acme Corp')
        self.assertEqual(self.ws.slug, 'acme-roster')

    def test_signup_with_an_invitation_lands_IN_the_workspace(self):
        """The silent drop: this token used to be accepted and discarded, so an invited
        person created an account in no workspace and was told it worked."""
        self.client.force_login(self.admin)
        self._invite(['signup@acme.com'])
        token = WorkspaceInvite.objects.get(email='signup@acme.com').token
        self.client.logout()
        self.client.get('/api/devtools/csrf/')
        r = self.client.post(
            '/api/devtools/signup/',
            content_type='application/json',
            data={
                'email': 'signup@acme.com',
                'password': 'a-properly-long-one',
                'invite_token': token,
            },
        )
        self.assertEqual(r.status_code, 200, r.content)
        joined = self.client.get('/api/devtools/workspaces/').json()
        self.assertEqual([w['slug'] for w in joined], ['acme-roster'])
        self.assertEqual(joined[0]['status'], 'active')


@override_settings(RESEND_API_KEY='', PUBLIC_APP_URL='https://varic.test')
class InviteLinkTest(TestCase):
    """R444: a workspace admin can copy a pending invite's link; non-admins never see it.
    The link is the only way in on a box that sends no email."""

    def setUp(self):
        self.admin = User.objects.create_user('l_admin', 'admin@acme.com', 'pw')
        self.member = User.objects.create_user('l_member', 'member@acme.com', 'pw')
        self.ws = Workspace.objects.create(name='Acme', slug='acme-links', created_by=self.admin)
        for user, role in (
            (self.admin, WorkspaceMembership.Role.OWNER),
            (self.member, WorkspaceMembership.Role.MEMBER),
        ):
            WorkspaceMembership.objects.create(
                workspace=self.ws, user=user, role=role, status=WorkspaceMembership.Status.ACTIVE
            )

    def _invite(self, emails):
        self.client.force_login(self.admin)
        self.client.get('/api/devtools/csrf/')
        return self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/invitations/',
            data={'emails': emails},
            content_type='application/json',
        )

    def _roster(self, user):
        self.client.force_login(user)
        return self.client.get(f'/api/devtools/workspaces/{self.ws.id}/members/').json()

    def _link(self, email):
        token = WorkspaceInvite.objects.get(email=email).token
        return f'https://varic.test/invite/{token}'

    def test_create_returns_the_link_the_invite_page_redeems(self):
        r = self._invite(['new@acme.com'])
        self.assertEqual(r.json()['invited'][0]['invite_url'], self._link('new@acme.com'))

    def test_an_admin_sees_each_pending_link_on_the_roster(self):
        self._invite(['pending@acme.com'])
        [row] = self._roster(self.admin)['invitations']
        self.assertEqual(row['invite_url'], self._link('pending@acme.com'))

    def test_a_plain_member_never_sees_a_link(self):
        self._invite(['pending@acme.com'])
        [row] = self._roster(self.member)['invitations']
        self.assertIsNone(row['invite_url'])

    def test_an_expired_invite_hands_out_no_link(self):
        from datetime import timedelta

        from django.utils import timezone

        self._invite(['late@acme.com'])
        WorkspaceInvite.objects.filter(email='late@acme.com').update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )
        [row] = self._roster(self.admin)['invitations']
        self.assertTrue(row['expired'])
        self.assertIsNone(row['invite_url'])

    def test_email_enabled_says_whether_this_server_sends_mail(self):
        self.assertFalse(self._roster(self.admin)['email_enabled'])
        with override_settings(RESEND_API_KEY='re_x', VARIC_DEV_EMAIL_CODE='', DEBUG=False):
            self.assertTrue(self._roster(self.admin)['email_enabled'])


@override_settings(BOX_RPC_TRANSPORT='inproc')  # a local project is created on the desktop
class ImplicitCreateLandsInTheInvitingWorkspaceTest(TestCase):
    """Decision 3: a create that names no workspace lands in the one you were INVITED
    into, not the oldest one you happen to belong to.

    This is the loop that matters. The highest-volume implicit create in the product is
    the desktop bridge's twin registration, which posts no workspace_id and carries no
    session — so before this it resolved to the lowest workspace id, i.e. the
    developer's own personal workspace, and the designer who invited them never saw the
    project. `invited_by` is written by exactly two places (the signed-in accept and
    signup redemption), so it is an exact discriminator rather than a heuristic.
    """

    def setUp(self):
        self.dev = User.objects.create_user('dev', 'dev@test.com', 'pw')
        self.boss = User.objects.create_user('boss', 'boss@test.com', 'pw')
        # Oldest first, so the old lowest-id pick would choose it.
        self.own = workspace_for(self.dev)
        self.company = Workspace.objects.create(name='Acme', slug='acme', created_by=self.boss)
        WorkspaceMembership.objects.create(
            workspace=self.company,
            user=self.dev,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
            invited_by=self.boss,
        )

    def _create(self, **extra):
        self.client.force_login(self.dev)
        return self.client.post(
            '/api/devtools/projects/',
            data={'name': 'Twin', 'github_repo': '', 'execution_mode': 'local', **extra},
            content_type='application/json',
        )

    def test_an_implicit_create_lands_in_the_inviting_workspace(self):
        r = self._create()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Project.objects.get(owner=self.dev).workspace, self.company)

    def test_the_most_recent_invite_wins(self):
        newer = Workspace.objects.create(name='Beta', slug='beta', created_by=self.boss)
        WorkspaceMembership.objects.create(
            workspace=newer,
            user=self.dev,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
            invited_by=self.boss,
        )
        r = self._create()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Project.objects.get(owner=self.dev).workspace, newer)

    def test_an_explicit_workspace_id_still_wins(self):
        r = self._create(workspace_id=self.own.id)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Project.objects.get(owner=self.dev).workspace, self.own)

    def test_never_invited_falls_back_to_the_oldest_membership(self):
        loner = User.objects.create_user('loner', 'loner@test.com', 'pw')
        first = workspace_for(loner)
        second = Workspace.objects.create(name='Second', slug='second', created_by=loner)
        WorkspaceMembership.objects.create(
            workspace=second,
            user=loner,
            role=WorkspaceMembership.Role.OWNER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        self.client.force_login(loner)
        r = self.client.post(
            '/api/devtools/projects/',
            data={'name': 'X', 'github_repo': '', 'execution_mode': 'local'},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Project.objects.get(owner=loner).workspace, first)

    def test_the_list_marks_the_workspace_an_implicit_create_would_land_in(self):
        # One rule for every client: with no workspace active in the session, the page and
        # the desktop read `is_active` -- the invited one -- instead of picking the first joined.
        self.client.force_login(self.dev)
        rows = self.client.get('/api/devtools/workspaces/').json()
        self.assertEqual([w['id'] for w in rows if w['is_active']], [self.company.id])
        self._create()
        self.assertEqual(Project.objects.get(owner=self.dev).workspace, self.company)

    def test_a_session_choice_still_wins_on_the_list(self):
        self.client.force_login(self.dev)
        self.client.post(f'/api/devtools/workspaces/{self.own.id}/activate/')
        rows = self.client.get('/api/devtools/workspaces/').json()
        self.assertEqual([w['id'] for w in rows if w['is_active']], [self.own.id])


@override_settings(RESEND_API_KEY='')
class InvitationAbuseTest(TestCase):
    """Invitations are mail sent in varic's name: proved senders, bounded, and inert HTML."""

    def setUp(self):
        self.admin = User.objects.create_user('r_admin', 'admin@acme.com', 'pw')
        self.ws = workspace_for(self.admin)
        self.client.force_login(self.admin)

    _invite = WorkspaceRosterAndInviteTest._invite

    def test_an_unverified_owner_sends_nothing(self):
        EmailVerification.objects.create(user=self.admin, email='admin@acme.com', code='1',
                                         token='t')  # fmt: skip
        r = self._invite(['new@acme.com'])
        self.assertEqual(r.status_code, 403, r.content)
        self.assertFalse(WorkspaceInvite.objects.exists())

    def test_the_workspace_name_cannot_inject_html(self):
        Workspace.objects.filter(pk=self.ws.pk).update(name='<a href="https://evil">x</a>\nBcc')
        with mock.patch('devtools.mailer.send_email') as send:
            self.assertEqual(self._invite(['new@acme.com']).status_code, 200)
        _to, subject, html = send.call_args.args
        self.assertNotIn('<a href="https://evil">', html)
        self.assertIn('&lt;a href=&quot;https://evil&quot;&gt;', html)
        self.assertNotIn('\n', subject)

    def test_the_emails_are_in_the_brand_colour(self):
        from devtools import mailer

        with mock.patch('devtools.mailer.send_email') as send:
            self.assertEqual(self._invite(['new@acme.com']).status_code, 200)
            mailer.send_verification_email('new@acme.com', '123456', 'https://varic.test/v')
        for call in send.call_args_list:
            html = call.args[2]
            self.assertIn('background:#5E5CE6;color:#FFFFFF', html)
            self.assertIn('color:#171A2C', html)
            self.assertIn('color:#5F6584', html)
            self.assertNotIn('#3D7A58', html)

    def test_an_address_gets_one_a_hour_and_an_account_fifty_a_day(self):
        with mock.patch('devtools.mailer.send_email') as send:
            self._invite(['new@acme.com'])
            self._invite(['new@acme.com'])
            self.assertEqual(send.call_count, 1)
            self._invite([f'p{i}@acme.com' for i in range(80)])
            self.assertEqual(send.call_count, 50)
            self._invite(['late@acme.com'])
            self.assertEqual(send.call_count, 50)
