from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.utils import timezone

from ..factories import (
    workspace_for,
)
from ..models import (
    EmailVerification,
    Project,
    Workspace,
    WorkspaceDomain,
    WorkspaceMembership,
)


class WorkspaceProjectAccessTest(TestCase):
    """Reachability is now purely a workspace question.

    Replaces TeamProjectAccessTest. The rule it guarded survives — an inactive
    membership row grants nothing — but the shape inverted: a project is IN a
    workspace rather than shared INTO one, so there is no per-project visibility to
    get wrong and no owner clause to outlive someone's departure.
    """

    def setUp(self):
        self.owner = User.objects.create_user('ws_owner', 'o@test.com', 'pw')
        self.member = User.objects.create_user('ws_member', 'm@test.com', 'pw')
        self.outsider = User.objects.create_user('ws_outsider', 'x@test.com', 'pw')
        self.ws = Workspace.objects.create(name='Platform', slug='platform', created_by=self.owner)
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=self.owner,
            role=WorkspaceMembership.Role.OWNER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=self.member,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        # The outsider gets their own workspace, so a 404 below proves scoping rather
        # than merely proving the workspace-less 403.
        workspace_for(self.outsider)
        self.project = Project.objects.create(
            name='Shared',
            github_repo='https://github.com/o/shared',
            owner=self.owner,
            workspace=self.ws,
        )

    def test_an_active_member_reaches_the_project(self):
        self.client.force_login(self.member)
        r = self.client.get('/api/devtools/projects/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual([p['id'] for p in r.json()], [self.project.id])

    def test_an_outsider_does_not(self):
        self.client.force_login(self.outsider)
        r = self.client.get('/api/devtools/projects/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), [])

    def test_an_outsider_gets_404_not_403_on_a_direct_fetch(self):
        """404, so the response does not confirm the project exists."""
        self.client.force_login(self.outsider)
        r = self.client.get(f'/api/devtools/projects/{self.project.id}/')
        self.assertEqual(r.status_code, 404)

    def test_an_INVITED_row_grants_nothing(self):
        """The rule carried over from #351: a row somebody else created is inert
        until the subject acts. Only ACTIVE appears in access_q."""
        pending = User.objects.create_user('ws_pending', 'p@test.com', 'pw')
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=pending,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.INVITED,
        )
        self.client.force_login(pending)
        self.assertEqual(self.client.get('/api/devtools/projects/').json(), [])

    def test_a_REQUESTED_row_grants_nothing_either(self):
        """The mirror image, and new: the user initiated, so an admin owes the click.
        Self-service joining must not be self-service access."""
        asker = User.objects.create_user('ws_asker', 'a@test.com', 'pw')
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=asker,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.REQUESTED,
        )
        self.client.force_login(asker)
        self.assertEqual(self.client.get('/api/devtools/projects/').json(), [])

    def test_the_project_lists_its_workspace(self):
        self.client.force_login(self.owner)
        row = self.client.get('/api/devtools/projects/').json()[0]
        self.assertEqual(row['workspace_id'], self.ws.id)
        self.assertEqual(row['workspace_name'], 'Platform')
        self.assertNotIn('visibility', row)
        self.assertNotIn('team_id', row)


class WorkspaceConsentTest(TestCase):
    """Both directions of joining, and the guarantee each owes."""

    def setUp(self):
        self.admin = User.objects.create_user('c_admin', 'admin@acme.com', 'pw')
        self.joiner = User.objects.create_user('c_joiner', 'joiner@acme.com', 'pw')
        self.ws = Workspace.objects.create(
            name='Acme',
            slug='acme',
            created_by=self.admin,
            discoverable=True,
            join_policy=Workspace.JoinPolicy.REQUEST,
        )
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=self.admin,
            role=WorkspaceMembership.Role.OWNER,
            status=WorkspaceMembership.Status.ACTIVE,
        )

    def test_requesting_creates_an_inactive_row(self):
        self.client.force_login(self.joiner)
        r = self.client.post(f'/api/devtools/workspaces/{self.ws.id}/request/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['status'], 'requested')
        self.assertEqual(self.client.get('/api/devtools/projects/').json(), [])

    def test_an_admin_approval_activates_it(self):
        self.client.force_login(self.joiner)
        self.client.post(f'/api/devtools/workspaces/{self.ws.id}/request/')
        self.client.force_login(self.admin)
        r = self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/members/{self.joiner.id}/approve/'
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['status'], 'active')

    def test_a_non_admin_cannot_approve(self):
        other = User.objects.create_user('c_other', 'other@acme.com', 'pw')
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=other,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        self.client.force_login(self.joiner)
        self.client.post(f'/api/devtools/workspaces/{self.ws.id}/request/')
        self.client.force_login(other)
        r = self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/members/{self.joiner.id}/approve/'
        )
        self.assertEqual(r.status_code, 403)

    def test_accepting_an_invite_is_the_invitee_own_click(self):
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=self.joiner,
            invited_by=self.admin,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.INVITED,
        )
        self.client.force_login(self.joiner)
        self.assertEqual(self.client.get('/api/devtools/projects/').json(), [])
        r = self.client.post(f'/api/devtools/workspaces/{self.ws.id}/accept/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['status'], 'active')

    def test_the_admin_cannot_accept_on_the_invitee_behalf(self):
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=self.joiner,
            invited_by=self.admin,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.INVITED,
        )
        self.client.force_login(self.admin)
        r = self.client.post(f'/api/devtools/workspaces/{self.ws.id}/accept/')
        self.assertEqual(r.status_code, 404)


class WorkspaceSearchDisclosureTest(TestCase):
    """Search is the new enumeration surface. Each guard here is the reason typing
    letters cannot be used to read out our customer list."""

    def setUp(self):
        self.user = User.objects.create_user('s_user', 'u@acme.com', 'pw')
        workspace_for(self.user)
        self.open_ws = Workspace.objects.create(
            name='Acme Discoverable',
            slug='acme-open',
            discoverable=True,
            join_policy=Workspace.JoinPolicy.REQUEST,
        )
        self.hidden = Workspace.objects.create(
            name='Acme Secret', slug='acme-secret', discoverable=False
        )
        self.client.force_login(self.user)

    def _search(self, q):
        return self.client.get(f'/api/devtools/workspaces/search/?q={q}').json()

    def test_a_short_query_returns_nothing(self):
        """No 1- or 2-letter sweep of the whole table."""
        self.assertEqual(self._search('a'), [])
        self.assertEqual(self._search('ac'), [])

    def test_only_discoverable_workspaces_appear(self):
        slugs = [w['slug'] for w in self._search('acme')]
        self.assertIn('acme-open', slugs)
        self.assertNotIn('acme-secret', slugs)

    def test_a_hit_carries_no_membership_detail(self):
        row = self._search('acme')[0]
        self.assertEqual(set(row), {'id', 'name', 'slug', 'member_bucket', 'join_policy'})
        # Bucketed, not counted — an exact headcount is itself information.
        self.assertRegex(row['member_bucket'], r'members?$')

    def test_an_invite_only_workspace_cannot_be_requested(self):
        self.open_ws.join_policy = Workspace.JoinPolicy.INVITE_ONLY
        self.open_ws.save(update_fields=['join_policy'])
        r = self.client.post(f'/api/devtools/workspaces/{self.open_ws.id}/request/')
        self.assertEqual(r.status_code, 404)

    def test_suggestions_are_empty_without_a_verified_email(self):
        """The whole domain-discovery feature is gated on a PROVED address. Unverified
        and it returns nothing rather than explaining itself."""
        WorkspaceDomain.objects.create(workspace=self.open_ws, domain='acme.com', verified=True)
        self.assertEqual(self.client.get('/api/devtools/workspaces/suggestions/').json(), [])

    def test_suggestions_appear_once_the_email_is_verified(self):

        WorkspaceDomain.objects.create(workspace=self.open_ws, domain='acme.com', verified=True)
        EmailVerification.objects.create(
            user=self.user,
            email='u@acme.com',
            code='000000',
            token='tok-verified',
            verified_at=timezone.now(),
        )
        slugs = [w['slug'] for w in self.client.get('/api/devtools/workspaces/suggestions/').json()]
        self.assertIn('acme-open', slugs)

    def test_an_UNVERIFIED_domain_is_never_surfaced(self):
        """The claim is a string an admin typed. Only the proof counts."""

        WorkspaceDomain.objects.create(workspace=self.open_ws, domain='acme.com', verified=False)
        EmailVerification.objects.create(
            user=self.user,
            email='u@acme.com',
            code='000000',
            token='tok-v2',
            verified_at=timezone.now(),
        )
        self.assertEqual(self.client.get('/api/devtools/workspaces/suggestions/').json(), [])


class WorkspacelessResponseTest(TestCase):
    """A create with no workspace mints a personal one instead of refusing, on
    EITHER plane. Signup does the same, so in practice only an account that
    predates the pivot — or a bare API caller — ever reaches this path.

    The 403 survives in exactly one place: an EXPLICIT workspace_id the caller is
    not a member of. Auto-create must never mask a permission refusal.

    When it does refuse it must be 403 and never 401. A 401 is read by the SPA's
    axios interceptor as an expired session: it hard-navigates to
    /login?reason=expired AND calls clearCloudSession(), which destroys the sealed
    desktop session. A brand-new account would be told its session expired and be
    silently signed out of the desktop app.
    """

    def _create(self, user, **extra):
        self.client.force_login(user)
        return self.client.post(
            '/api/devtools/projects/',
            data={'name': 'X', 'github_repo': 'https://github.com/o/x', **extra},
            content_type='application/json',
        )

    def test_creating_a_cloud_project_with_no_workspace_auto_creates_one(self):
        # Was a 403. The cloud half of the condition went with the signup pivot: a
        # workspace-less caller is answered the same way on both planes.
        user = User.objects.create_user('nows', 'nows@test.com', 'pw')
        r = self._create(user)
        self.assertEqual(r.status_code, 200, r.content)
        ws = Workspace.objects.get(slug=f'ws-{user.id}')
        self.assertEqual(Project.objects.get(owner=user).workspace, ws)

    @override_settings(BOX_RPC_TRANSPORT='inproc')  # a local project is created on the desktop
    def test_local_create_with_no_workspace_auto_creates_one(self):
        user = User.objects.create_user('nows', 'nows@test.com', 'pw')
        r = self._create(user, execution_mode='local', github_repo='')
        self.assertEqual(r.status_code, 200, r.content)
        ws = Workspace.objects.get(slug=f'ws-{user.id}')
        self.assertEqual(ws.name, "nows's workspace")
        self.assertFalse(ws.discoverable)
        self.assertEqual(ws.join_policy, Workspace.JoinPolicy.INVITE_ONLY)
        m = WorkspaceMembership.objects.get(workspace=ws, user=user)
        self.assertEqual(m.role, WorkspaceMembership.Role.OWNER)
        self.assertEqual(m.status, WorkspaceMembership.Status.ACTIVE)
        # NO domain auto-claim: a surprise personal workspace must never squat
        # the company domain.
        self.assertEqual(WorkspaceDomain.objects.filter(workspace=ws).count(), 0)
        self.assertEqual(r.json()['workspace_id'], ws.id)
        # The session write makes the next create land in the same workspace.
        self.assertEqual(self.client.session['active_workspace_id'], ws.id)

    @override_settings(BOX_RPC_TRANSPORT='inproc')  # a local project is created on the desktop
    def test_local_autocreate_race_never_409s_out_of_create(self):
        # Two concurrent first-creates both pass the "no workspace" check; the
        # loser's slug insert IntegrityErrors. It must retry-fetch the winner's
        # membership and return 200 — a 409 out of POST /projects/ is a bug.
        user = User.objects.create_user('racer', 'racer@test.com', 'pw')

        def _collide(u, name, slug, **kw):
            ws = Workspace.objects.create(name=name, slug=slug, created_by=u)
            WorkspaceMembership.objects.create(
                workspace=ws,
                user=u,
                role=WorkspaceMembership.Role.OWNER,
                status=WorkspaceMembership.Status.ACTIVE,
            )
            raise IntegrityError('duplicate key value violates unique constraint')

        with patch('devtools.api.workspaces.create_workspace_with_owner', side_effect=_collide):
            r = self._create(user, execution_mode='local', github_repo='')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Workspace.objects.filter(created_by=user).count(), 1)

    @override_settings(BOX_RPC_TRANSPORT='inproc')  # a local project is created on the desktop
    def test_foreign_squat_on_the_slug_never_blocks_auto_create(self):
        # L1: ws-{user.id} used to be mintable by ANYONE via the explicit route —
        # a pre-squatted slug made auto-create IntegrityError, retry-fetch find no
        # membership (the squatter owns it, not us), and 403 forever while the
        # pane promised "resolves automatically". A foreign collision must
        # uniquify, never block.
        user = User.objects.create_user('squatted', 'squatted@test.com', 'pw')
        squatter = User.objects.create_user('squatter', 'sq@test.com', 'pw')
        Workspace.objects.create(name='gotcha', slug=f'ws-{user.id}', created_by=squatter)
        r = self._create(user, execution_mode='local', github_repo='')
        self.assertEqual(r.status_code, 200, r.content)
        m = WorkspaceMembership.objects.get(user=user)
        self.assertEqual(m.role, WorkspaceMembership.Role.OWNER)
        self.assertEqual(m.status, WorkspaceMembership.Status.ACTIVE)
        self.assertTrue(m.workspace.slug.startswith(f'ws-{user.id}-'), m.workspace.slug)
        # The squatter's workspace is untouched — uniquify, never evict.
        self.assertEqual(Workspace.objects.get(slug=f'ws-{user.id}').created_by, squatter)

    def test_explicit_ws_prefixed_slug_is_refused(self):
        # The other half of L1: close the squat at the door. Exact-match
        # RESERVED_SLUGS cannot guard a per-user NAMESPACE. Both UNIQUIFIED shapes
        # count: ensure_personal_workspace mints ws-{id}-{token_hex(2|3)} when the
        # base is squatted, and until the regex covered them a stranger could mint
        # those too — leaving hex unguessability as the only guard.
        user = User.objects.create_user('wsplay', 'wsplay@test.com', 'pw')
        self.client.force_login(user)
        for slug in ('ws-999', 'ws-999-1a2b', 'ws-999-1a2b3c'):
            with self.subTest(slug=slug):
                r = self.client.post(
                    '/api/devtools/workspaces/',
                    data={'name': 'Gotcha', 'slug': slug},
                    content_type='application/json',
                )
                self.assertEqual(r.status_code, 400, r.content)
                self.assertIn('reserved', r.json()['detail'])
        self.assertEqual(Workspace.objects.count(), 0)

    def _create_ws(self, username, name, slug=None):
        """POST the way the REAL UI does. OnboardingPage always sends an explicit slug it
        derived client-side, so a name-only POST exercises a path no user takes — which is
        exactly how the "WS ..." regression stayed invisible."""
        user = User.objects.create_user(username, f'{username}@test.com', 'pw')
        self.client.force_login(user)
        body = {'name': name}
        if slug is not None:
            body['slug'] = slug
        r = self.client.post(
            '/api/devtools/workspaces/', data=body, content_type='application/json'
        )
        return user, r

    def test_a_name_that_slugifies_into_the_prefix_still_creates(self):
        # "WS Team" -> "ws-team". That is NOT the auto-create namespace (`ws-<digits>`)
        # and can never collide with it, so it creates and KEEPS the address the user was
        # shown. The old guard refused the whole `ws-` prefix and this 400'd.
        user, r = self._create_ws('wsteam', 'WS Team', slug='ws-team')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Workspace.objects.get(created_by=user).slug, 'ws-team')

    def test_a_short_remnant_name_still_creates(self):
        # "WS Co" -> "ws-co". The old slugifier stepped out of the prefix, leaving "co" —
        # two characters, under WORKSPACE_SLUG_RE's floor — so a legitimate NAME 400'd
        # with copy about a slug the user never chose.
        _, r = self._create_ws('wsco', 'WS Co', slug='ws-co')
        self.assertEqual(r.status_code, 200, r.content)

    def test_a_generated_slug_is_never_refused_by_our_own_rules(self):
        # Name-only: whatever the slugifier emits must pass every downstream gate. A base
        # under three characters is padded rather than 400'd.
        for username, name in (('wsbare', 'WS'), ('wsco2', 'Co'), ('wsx', 'X')):
            with self.subTest(name=name):
                user, r = self._create_ws(username, name)
                self.assertEqual(r.status_code, 200, r.content)
                slug = Workspace.objects.get(created_by=user).slug
                self.assertRegex(slug, r'^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$')
                # The RESERVED namespace, not just its bare shape: `ws-42-1a2b` is
                # inside it too, and a generated slug must not land there either.
                self.assertNotRegex(slug, r'^ws-\d+(?:-[0-9a-f]{4}|-[0-9a-f]{6})?$')

    def test_local_create_with_explicit_foreign_workspace_still_403s(self):
        user = User.objects.create_user('outsdr', 'outsdr@test.com', 'pw')
        other = User.objects.create_user('othr', 'othr@test.com', 'pw')
        ws = workspace_for(other)
        r = self._create(user, execution_mode='local', github_repo='', workspace_id=ws.id)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(Workspace.objects.filter(created_by=user).count(), 0)
