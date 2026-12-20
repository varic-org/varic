"""The panel's project picker: `/extension/projects/` and `/extension/site-origins/`.

WHY IT GETS ITS OWN FILE: these two routes are the auth reversal recorded in
`api_extension_origins`'s docstring — a bearer token that identifies a HUMAN may now
create the origin→project mapping that decides where every later build is filed. The
narrowing that makes that acceptable is testable and therefore tested here: the token
lists only projects `Project.access_q` already allowed, it cannot attach to one it
cannot see (404, never 403), and it cannot RELEASE at all. If the last of those ever
starts passing a bearer token through, release-then-claim becomes reachable from a
stolen token and the reversal stops being narrow.

The conflict copy is asserted from both sides — naming the caller's own project, and
naming nothing at all for a holder in a workspace they cannot see — because the panel
renders `detail` verbatim and that sentence is the entire failure UI.

DB-GATED, like its siblings. Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_projects
"""

import json
import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from devtools.factories import give_github
from devtools.models import (
    ExtensionToken,
    Project,
    ProjectSiteOrigin,
    Workspace,
    WorkspaceMembership,
)

PROJECTS_URL = '/api/devtools/extension/projects/'
ATTACH_URL = '/api/devtools/extension/site-origins/'
ORIGIN = 'https://app.example.com'


def _workspace(user, slug):
    ws = Workspace.objects.create(name=slug, slug=slug, created_by=user)
    WorkspaceMembership.objects.create(
        workspace=ws, user=user, status=WorkspaceMembership.Status.ACTIVE
    )
    return ws


class _Base(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='designer')
        self.workspace = _workspace(self.user, 'acme')
        # name and github_repo deliberately DISAGREE: the panel renders `owner/repo` and
        # falls back to the name, so a test where they read the same would pass with the
        # two fields swapped.
        self.project = Project.objects.create(
            owner=self.user,
            name='Website redesign',
            github_repo='acme/web-app',
            default_branch='trunk',
            workspace=self.workspace,
        )
        give_github(self.project, 'ghp_x')
        self.token_row, self.token = ExtensionToken.mint(self.user, 'Work Chrome')

    def _stranger_project(self, name='Someone elses site'):
        """A live project in a workspace `self.user` is not a member of."""
        other = User.objects.create(username=f'stranger-{name}')
        ws = _workspace(other, f'other-{other.id}')
        return Project.objects.create(
            owner=other, name=name, github_repo='other/repo', workspace=ws
        )

    def _list(self, token=None):
        return self.client.get(PROJECTS_URL, HTTP_AUTHORIZATION=f'Bearer {token or self.token}')

    def _attach(self, origin=ORIGIN, project=None, token=None):
        return self.client.post(
            ATTACH_URL,
            data=json.dumps({'project_id': (project or self.project).id, 'origin': origin}),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {token or self.token}',
        )


class ListProjectsTests(_Base):
    def test_returns_exactly_the_four_picker_fields(self):
        resp = self._list()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(
            resp.json(),
            [
                {
                    'id': self.project.id,
                    'name': 'Website redesign',
                    'github_repo': 'acme/web-app',
                    'default_branch': 'trunk',
                }
            ],
        )

    def test_a_project_in_another_workspace_is_absent(self):
        stranger = self._stranger_project()
        ids = [row['id'] for row in self._list().json()]
        self.assertEqual(ids, [self.project.id])
        self.assertNotIn(stranger.id, ids)

    def test_every_team_workspace_of_the_caller_on_this_server_is_listed(self):
        """The extension has no session, so no active workspace: it lists every workspace the
        caller is a member of here, and nobody else's (R876)."""
        second = _workspace(self.user, 'beta')
        theirs = Project.objects.create(
            owner=self.user, name='Beta site', github_repo='beta/site', workspace=second
        )
        stranger = self._stranger_project()
        ids = {row['id'] for row in self._list().json()}
        self.assertEqual(ids, {self.project.id, theirs.id})
        self.assertNotIn(stranger.id, ids)

    def test_a_soft_deleted_project_is_absent(self):
        Project.objects.filter(pk=self.project.pk).update(deleted_at=timezone.now())
        self.assertEqual(self._list().json(), [])

    def test_newest_first(self):
        newer = Project.objects.create(
            owner=self.user, name='Newer', github_repo='acme/newer', workspace=self.workspace
        )
        self.assertEqual([r['id'] for r in self._list().json()], [newer.id, self.project.id])

    def test_no_token_is_401(self):
        self.assertEqual(self.client.get(PROJECTS_URL).status_code, 401)

    def test_unknown_token_is_401(self):
        self.assertEqual(self._list(token='not-a-real-token').status_code, 401)

    def test_revoked_token_is_401(self):
        ExtensionToken.objects.filter(pk=self.token_row.pk).update(revoked_at=timezone.now())
        self.assertEqual(self._list().status_code, 401)


class AttachOriginTests(_Base):
    def test_attach_creates_the_row_with_a_blank_branch(self):
        resp = self._attach()
        self.assertEqual(resp.status_code, 201, resp.content)
        row = ProjectSiteOrigin.objects.get(id=resp.json()['id'])
        self.assertEqual(row.project_id, self.project.id)
        self.assertEqual(row.origin, ORIGIN)
        # Blank means "follow the project" — the panel has no branch UI, and a stored
        # value here would outrank the project's real default on every later read.
        self.assertEqual(row.default_branch, '')
        self.assertEqual(row.created_by_id, self.user.id)

    def test_the_origin_is_normalized_before_it_is_stored(self):
        resp = self._attach(origin='HTTPS://App.Example.com:443/')
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(ProjectSiteOrigin.objects.get(id=resp.json()['id']).origin, ORIGIN)

    def test_a_second_spelling_of_a_claimed_origin_conflicts(self):
        self.assertEqual(self._attach().status_code, 201)
        resp = self._attach(origin='https://app.example.com./')
        self.assertEqual(resp.status_code, 409, resp.content)

    def test_a_project_the_caller_cannot_see_is_404_not_403(self):
        stranger = self._stranger_project()
        resp = self._attach(project=stranger)
        self.assertEqual(resp.status_code, 404, resp.content)
        self.assertEqual(resp.json()['detail'], 'Project not found')
        self.assertFalse(ProjectSiteOrigin.objects.filter(origin=ORIGIN).exists())

    def test_conflict_with_the_callers_own_project_names_it(self):
        mine = Project.objects.create(
            owner=self.user, name='My other site', workspace=self.workspace
        )
        ProjectSiteOrigin.objects.create(project=mine, origin=ORIGIN, created_by=self.user)
        resp = self._attach()
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertIn('My other site', resp.json()['detail'])
        # The flag, not the sentence, is what tells the panel to draw a recovery
        # control — rewording the copy must not silently remove the button.
        self.assertEqual(resp.json()['error'], 'origin_claimed_mine')

    def test_an_origin_held_by_an_invisible_workspace_is_no_longer_a_conflict(self):
        # CHANGED BY MIGRATION 0109 (a site origin is a workspace boundary, always). Another
        # workspace holding this origin says nothing about whether the caller may hold it,
        # so the attach succeeds and both rows stand. The old assertion here — a 409 naming
        # nothing — pinned the global rule that is gone.
        stranger = self._stranger_project(name='Confidential Client Portal')
        ProjectSiteOrigin.objects.create(project=stranger, origin=ORIGIN, created_by=stranger.owner)
        resp = self._attach()
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(ProjectSiteOrigin.objects.filter(origin=ORIGIN).count(), 2)

    def test_the_invisible_holder_copy_still_exists_for_the_case_that_can_still_reach_it(self):
        """`origin_claimed_other` is now near-unreachable through a route, but the branch
        stays: a scope key can be `u{owner}` for a project with no workspace, and a member
        can lose access between the claim and the refusal. Asserted at the function rather
        than through a route, because a route can no longer produce it — and a branch that
        renders a sentence nobody has checked is how that sentence goes wrong unnoticed."""
        from devtools import origin_claim

        stranger = self._stranger_project(name='Confidential Client Portal')
        ProjectSiteOrigin.objects.create(project=stranger, origin=ORIGIN, created_by=stranger.owner)
        taken = origin_claim.conflict(self.user, ORIGIN)
        self.assertFalse(taken.mine)
        self.assertNotIn('Confidential Client Portal', taken.detail)
        self.assertIn('another Varic workspace', taken.detail)

    def test_a_literal_address_is_refused_with_a_fixable_sentence(self):
        resp = self._attach(origin='http://127.0.0.1:8000')
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn('http://localhost:8000', resp.json()['detail'])

    def test_a_stray_held_by_a_soft_deleted_project_is_reaped_not_409d(self):
        dead = Project.objects.create(owner=self.user, name='Dead', workspace=self.workspace)
        ProjectSiteOrigin.objects.create(project=dead, origin=ORIGIN, created_by=self.user)
        Project.objects.filter(pk=dead.pk).update(deleted_at=timezone.now())
        resp = self._attach()
        self.assertEqual(resp.status_code, 201, resp.content)
        rows = list(ProjectSiteOrigin.objects.filter(origin=ORIGIN))
        self.assertEqual([r.project_id for r in rows], [self.project.id])

    def test_no_token_is_401_and_writes_nothing(self):
        resp = self.client.post(
            ATTACH_URL,
            data=json.dumps({'project_id': self.project.id, 'origin': ORIGIN}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 401)
        self.assertFalse(ProjectSiteOrigin.objects.filter(origin=ORIGIN).exists())


class TheTokenMayNotReleaseTests(_Base):
    """The half of the reversal that did NOT happen, asserted so it cannot drift.

    Release is what makes a steal possible (release, then claim), so it stays behind a
    signed-in human in the web app. If a bearer token ever reaches this route, the
    narrowing argument in `api_extension_origins`'s docstring stops being true.
    """

    def test_delete_with_a_bearer_token_is_rejected_and_the_claim_survives(self):
        row = ProjectSiteOrigin.objects.create(
            project=self.project, origin=ORIGIN, created_by=self.user
        )
        resp = self.client.delete(
            f'/api/devtools/site-origins/{row.id}/',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(resp.status_code, 401, resp.content)
        self.assertTrue(ProjectSiteOrigin.objects.filter(id=row.id).exists())

    def test_the_per_project_claim_route_is_still_session_only(self):
        resp = self.client.post(
            f'/api/devtools/projects/{self.project.id}/site-origins/',
            data=json.dumps({'origin': ORIGIN}),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(resp.status_code, 401, resp.content)
