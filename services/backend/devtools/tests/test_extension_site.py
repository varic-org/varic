""" "Which project owns this tab" — the probe the extension makes on every tab switch.

WHY IT GETS ITS OWN FILE: `/extension/site/` is a READ across the same tenant boundary
`/extension/builds/` writes across, and it is the cheaper one to get wrong. The build
route is called once, deliberately, by a designer who is watching; this one is called
silently on every tab change, by a token that identifies a HUMAN and never a project. A
leak here is a leak nobody is looking at — so the 404s below are asserted BYTE-IDENTICAL
rather than merely equal in status, which is the only assertion that actually rules out
"claimed by someone else" being distinguishable from "claimed by nobody".

Everything else in here is a property of `extension_auth.resolve_origin`, which this
route shares with ingest: normalization, the explicit soft-delete guard, and surviving the
multi-valued membership join.

DB-GATED, like its siblings. Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_site
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.db import connection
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
from devtools.models.extension.extension_token import IDLE_TTL

from .test_extension_ingest import ORIGIN

SITE_URL = '/api/devtools/extension/site/'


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
        # name and github_repo deliberately DISAGREE: `Project.name` is free text a human
        # typed and the panel renders `owner/repo`, so a test where they read the same
        # would pass with the two fields swapped.
        self.project = Project.objects.create(
            owner=self.user,
            name='Website redesign',
            github_repo='acme/web-app',
            default_branch='trunk',
            workspace=self.workspace,
        )
        give_github(self.project, 'ghp_x')
        self.origin_row = ProjectSiteOrigin.objects.create(
            project=self.project, origin=ORIGIN, default_branch='develop', created_by=self.user
        )
        self.token_row, self.token = ExtensionToken.mint(self.user, 'Work Chrome')

    def _get(self, origin=ORIGIN, token=None, **params):
        query = {'origin': origin} if origin is not None else {}
        return self.client.get(
            SITE_URL,
            {**query, **params},
            HTTP_AUTHORIZATION=f'Bearer {token or self.token}',
        )


class ClaimedSiteTests(_Base):
    def test_all_four_fields_are_the_projects_own(self):
        resp = self._get()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(
            resp.json(),
            {
                'project_id': self.project.id,
                'project_name': 'Website redesign',
                'github_repo': 'acme/web-app',
                'default_branch': 'develop',
            },
        )

    def test_the_origins_branch_beats_the_projects(self):
        """One project serves staging and prod from two origins; the branch belongs to the
        DEPLOYMENT, not the repo. `develop` above is the origin row's, `trunk` the
        project's, and the origin row wins."""
        self.assertEqual(self._get().json()['default_branch'], 'develop')

    def test_a_blank_origin_branch_falls_back_to_the_projects(self):
        ProjectSiteOrigin.objects.filter(pk=self.origin_row.pk).update(default_branch='')
        self.assertEqual(self._get().json()['default_branch'], 'trunk')


class OpaqueBoundaryTests(_Base):
    """404 for BOTH "nobody claimed it" and "claimed by a project you cannot see", and the
    two must be INDISTINGUISHABLE — api.py's house rule, R181's first bullet."""

    def setUp(self):
        super().setUp()
        self.rival = User.objects.create(username='rival')
        rival_ws = _workspace(self.rival, 'rival')
        self.rival_project = Project.objects.create(
            owner=self.rival, name='Rival Secret App', github_repo='r/secret', workspace=rival_ws
        )
        ProjectSiteOrigin.objects.create(
            project=self.rival_project, origin='https://rival.example.com'
        )

    def test_another_workspaces_claim_is_404_and_names_nothing(self):
        resp = self._get('https://rival.example.com')
        self.assertEqual(resp.status_code, 404, resp.content)
        body = resp.content.decode()
        for secret in ('Rival Secret App', 'r/secret', 'rival', str(self.rival_project.id)):
            self.assertNotIn(secret, body)

    def test_an_unclaimed_origin_answers_byte_for_byte_the_same(self):
        theirs = self._get('https://rival.example.com')
        nobodys = self._get('https://nobody.example.com')
        self.assertEqual(nobodys.status_code, 404)
        self.assertEqual(nobodys.content, theirs.content)

    def test_a_soft_deleted_projects_surviving_claim_is_404(self):
        """Origin rows outlive a soft delete on purpose (so restore brings the claim back),
        so the guard has to live on this path. Without it a project inside its purge window
        still hands the extension a repo to open pull requests against."""
        Project.objects.filter(pk=self.project.pk).update(deleted_at=timezone.now())
        self.assertTrue(ProjectSiteOrigin.objects.filter(pk=self.origin_row.pk).exists())
        resp = self._get()
        self.assertEqual(resp.status_code, 404, resp.content)
        self.assertEqual(resp.content, self._get('https://nobody.example.com').content)


class TokenTests(_Base):
    """401, not 404. A dead credential and an unclaimed site are different problems and the
    extension shows different UI for them — "sign in again" versus "connect this site"."""

    HOUR = timezone.timedelta(hours=1)

    def _age(self, row, **fields):
        ExtensionToken.objects.filter(pk=row.pk).update(**fields)

    def test_no_token_at_all_is_401(self):
        self.assertEqual(self.client.get(SITE_URL, {'origin': ORIGIN}).status_code, 401)

    def test_a_revoked_token_is_401(self):
        self._age(self.token_row, revoked_at=timezone.now())
        self.assertEqual(self._get().status_code, 401)

    def test_an_expired_token_is_401(self):
        self._age(self.token_row, expires_at=timezone.now() - self.HOUR)
        self.assertEqual(self._get().status_code, 401)

    def test_a_token_idle_past_the_ttl_is_401(self):
        self._age(self.token_row, created_at=timezone.now() - IDLE_TTL - self.HOUR)
        self.assertEqual(self._get().status_code, 401)

    def test_a_deactivated_users_token_is_401(self):
        self.assertEqual(self._get().status_code, 200)
        self.user.is_active = False
        self.user.save(update_fields=['is_active'])
        self.assertEqual(self._get().status_code, 401)

    def test_an_unknown_token_is_401(self):
        self.assertEqual(self._get(token='nope-not-a-token').status_code, 401)


class NormalizationTests(_Base):
    """The spellings a BROWSER produces for one origin. `location.origin` is what the
    extension sends and it is not always the string a human typed into Settings — every
    spelling this fails to collapse is a panel that says "not connected" on a site that is."""

    SPELLINGS = ('https://App.Acme.com:443/', 'https://app.acme.com.', 'https://APP.ACME.COM')

    def setUp(self):
        super().setUp()
        ProjectSiteOrigin.objects.create(
            project=self.project, origin='https://app.acme.com', default_branch='release'
        )

    def test_every_browser_spelling_reaches_the_same_claim(self):
        for spelling in ('https://app.acme.com', *self.SPELLINGS):
            with self.subTest(spelling=spelling):
                resp = self._get(spelling)
                self.assertEqual(resp.status_code, 200, resp.content)
                self.assertEqual(resp.json()['project_id'], self.project.id)
                self.assertEqual(resp.json()['default_branch'], 'release')


class GarbageOriginTests(_Base):
    """404, never a 500. This route is called on EVERY tab switch, so the parameter is as
    untrusted as input gets — whatever `location.origin` returned on whatever page."""

    def test_a_missing_param_is_404(self):
        self.assertEqual(self._get(origin=None).status_code, 404)

    def test_junk_spellings_are_404(self):
        for origin in ('', '   ', 'app.example.com', 'https://', 'ftp://app.example.com', 'null'):
            with self.subTest(origin=repr(origin)):
                self.assertEqual(self._get(origin).status_code, 404)

    def test_a_non_numeric_port_is_404_not_a_valueerror(self):
        """`urlsplit` defers parsing the port until it is READ, so `https://h:abc` raises
        ValueError from inside the resolve path rather than at parse time.
        `ProjectSiteOrigin.normalize` catches it; a caller that re-implemented the lookup
        would not, and this is the request that proves which one this route does."""
        self.assertEqual(self._get('https://h:abc').status_code, 404)


class DuplicateMembershipTests(_Base):
    """A doubly-active member gets an ANSWER, not a 500.

    `access_q` joins through workspace memberships, which is multi-valued, so two ACTIVE
    rows for one user return the origin row twice. Two things in `resolve_origin` stand
    between that and a stack trace — `.distinct()` and `.first()` — and it is worth being
    precise about which: TODAY `.first()` alone absorbs the duplicate, verified by deleting
    `.distinct()` and watching this stay green. It bites on the pair. Rewriting the tail as
    `.get()` (the natural edit for "there is at most one claim per origin", and exactly
    what `.distinct()`'s docstring warns about) turns this into a 500, and this test is
    what says so.

    Two ACTIVE memberships are unreachable through the API today — a unique constraint on
    (workspace, user) means "invited, left, re-invited" UPDATES one row rather than adding
    a second — so the constraint is dropped here to produce the row the join has always
    been written to tolerate. That pins the query and not the schema: if the constraint is
    ever relaxed, the route does not start 500ing on the people who were re-invited.

    The drop happens in `setUpTestData` and not in the test body because Postgres refuses
    `ALTER TABLE` on a table with pending trigger events — the deferred FK checks from
    `_Base.setUp`'s own inserts. `setUpTestData` runs inside the class-level atomic before
    any row exists, and the rollback at teardown puts the constraint back."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        constraint = next(
            c
            for c in WorkspaceMembership._meta.constraints
            if c.name == 'unique_workspace_membership'
        )
        with connection.schema_editor(atomic=False) as editor:
            editor.remove_constraint(WorkspaceMembership, constraint)

    def test_two_active_memberships_still_answer_200_once(self):
        WorkspaceMembership.objects.create(
            workspace=self.workspace, user=self.user, status=WorkspaceMembership.Status.ACTIVE
        )
        self.assertEqual(
            WorkspaceMembership.objects.filter(workspace=self.workspace, user=self.user).count(), 2
        )
        resp = self._get()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['project_id'], self.project.id)
