"""Private origins are scoped per workspace, never a global squat (D-A3, phase 2).

`http://localhost:3000` is the most obvious dev-time origin there is, and under the old
global unique the first workspace to claim it would have owned it for every customer
forever. The claim endpoint refused private names outright as the interim. This file pins
the real fix: private HOSTNAMES claim per scope (workspace, falling back to owner), public
origins keep the global unique, and ingest resolution NEVER crosses a tenant boundary —
two workspaces' identical `localhost:3000` rows resolve each to their own claimant, with
the packet's project_hint breaking a tie among the CALLER'S OWN projects and an actionable
400 when it cannot.

DB-GATED, like its siblings. Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_private_origins
"""

import importlib
import json
import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.apps import apps as django_apps
from django.contrib.auth.models import User
from django.test import TestCase
from ninja.errors import HttpError

from devtools.extension.auth import resolve_origin
from devtools.factories import give_github
from devtools.models import (
    ExtensionBuild,
    ExtensionToken,
    Project,
    ProjectSiteOrigin,
)
from devtools.tests.extension_builder_case import setUpModule  # noqa: F401

from .test_extension_ingest import BUILDS_URL, ORIGIN, packet
from .test_extension_origins import _Base, _workspace

LOCALHOST = 'http://localhost:3000'


class PrivateOriginClaimTests(_Base):
    """The FLIP of the interim refusal: private names claim, scoped."""

    def test_localhost_claims_with_the_workspace_scope(self):
        resp = self._claim(LOCALHOST)
        self.assertEqual(resp.status_code, 201, resp.content)
        row = ProjectSiteOrigin.objects.get(origin=LOCALHOST)
        self.assertTrue(row.is_private)
        self.assertEqual(row.scope_key, f'w{self.workspace.id}')

    def test_a_public_origin_stays_public(self):
        self.assertEqual(self._claim(ORIGIN).status_code, 201)
        row = ProjectSiteOrigin.objects.get(origin=ORIGIN)
        self.assertFalse(row.is_private)
        # scope_key is computed for every row (the constraint only reads it on private
        # ones) — it must never be left blank, or a later flip to private collides.
        self.assertEqual(row.scope_key, f'w{self.workspace.id}')

    def test_scope_key_falls_back_to_owner_when_the_project_has_no_workspace(self):
        # A workspaceless project is unreachable through the claim API (access_q is
        # purely workspace membership), so such a row can only be admin/ORM-created —
        # which is exactly the path that must still get a non-colliding scope_key.
        loner = Project.objects.create(owner=self.user, name='Loner', github_repo='o/l')
        row = ProjectSiteOrigin.objects.create(project=loner, origin=LOCALHOST)
        self.assertTrue(row.is_private)
        self.assertEqual(row.scope_key, f'u{self.user.id}')

    def test_literal_private_ips_stay_refused_and_the_copy_points_at_localhost(self):
        for origin in ('http://127.0.0.1:8000', 'http://192.168.1.10', 'http://[::1]:3000'):
            resp = self._claim(origin)
            self.assertEqual(resp.status_code, 400, f'{origin} was claimable: {resp.content}')
            self.assertIn('localhost', resp.json()['detail'], origin)
        self.assertEqual(ProjectSiteOrigin.objects.count(), 0)


class PrivateOriginScopeTests(_Base):
    """Per-scope uniqueness: two workspaces share the name, one workspace cannot."""

    def setUp(self):
        super().setUp()
        self.rival = User.objects.create(username='rival')
        self.rival_ws = _workspace(self.rival, 'rival')
        self.rival_project = Project.objects.create(
            owner=self.rival, name='Rival App', github_repo='r/app', workspace=self.rival_ws
        )

    def test_two_workspaces_each_claim_the_same_private_origin(self):
        self.assertEqual(self._claim(LOCALHOST).status_code, 201)
        self.client.force_login(self.rival)
        resp = self._claim(LOCALHOST, project=self.rival_project)
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(ProjectSiteOrigin.objects.filter(origin=LOCALHOST).count(), 2)

    def test_the_same_scope_twice_is_409_naming_the_holding_project(self):
        second = Project.objects.create(
            owner=self.user, name='Second', github_repo='o/2', workspace=self.workspace
        )
        self.assertEqual(self._claim(LOCALHOST).status_code, 201)
        resp = self._claim(LOCALHOST, project=second)
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertIn('Acme App', resp.json()['detail'])

    def test_public_origins_are_scoped_TOO_now(self):
        # THIS TEST INVERTED (migration 0109). It asserted that private origins were the
        # scoped exception and public ones stayed globally unique. Every
        # claim is scoped now — a site origin is a workspace boundary, always — so a rival
        # workspace holding the name no longer refuses this one. What still refuses is a
        # second claim inside THIS workspace, which the test above pins.
        ProjectSiteOrigin.objects.create(project=self.rival_project, origin=ORIGIN)
        self.assertEqual(self._claim(ORIGIN).status_code, 201)


class PrivateOriginResolutionTests(_Base):
    """Ingest never crosses a tenant boundary, and ambiguity is only ever the caller's
    own projects — so the hint may pick one and the 400 may say what it saw."""

    def setUp(self):
        super().setUp()
        self.rival = User.objects.create(username='rival')
        rival_ws = _workspace(self.rival, 'rival')
        self.rival_project = Project.objects.create(
            owner=self.rival, name='Rival App', github_repo='r/app', workspace=rival_ws
        )
        ProjectSiteOrigin.objects.create(project=self.rival_project, origin=LOCALHOST)

    def test_a_rivals_identical_claim_never_resolves_for_this_user(self):
        # Only the rival has claimed it: for this user the origin resolves to nothing,
        # not to the rival's project.
        self.assertIsNone(resolve_origin(self.user, LOCALHOST))

    def test_a_user_with_one_claim_resolves_their_own_row_past_the_rivals(self):
        ProjectSiteOrigin.objects.create(project=self.project, origin=LOCALHOST)
        resolved = resolve_origin(self.user, LOCALHOST)
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved[0], self.project)

    def _second_claimed_project(self):
        ws2 = _workspace(self.user, 'acme-two')
        second = Project.objects.create(
            owner=self.user, name='Second', github_repo='o/2', workspace=ws2
        )
        ProjectSiteOrigin.objects.create(project=self.project, origin=LOCALHOST)
        ProjectSiteOrigin.objects.create(project=second, origin=LOCALHOST)
        return second

    def test_two_own_claims_and_a_hint_resolve_the_hinted_project(self):
        second = self._second_claimed_project()
        resolved = resolve_origin(self.user, LOCALHOST, project_hint=second.id)
        self.assertEqual(resolved[0], second)
        resolved = resolve_origin(self.user, LOCALHOST, project_hint=self.project.id)
        self.assertEqual(resolved[0], self.project)

    def test_two_own_claims_and_no_hint_is_an_actionable_400(self):
        self._second_claimed_project()
        with self.assertRaises(HttpError) as caught:
            resolve_origin(self.user, LOCALHOST)
        self.assertEqual(caught.exception.status_code, 400)
        self.assertIn('more than one of your projects', str(caught.exception))

    def test_a_hint_matching_neither_candidate_is_still_a_400(self):
        self._second_claimed_project()
        # The rival's project id is a real row for THIS origin — the hint must not be
        # able to select it, or the hint would be an authorization input.
        with self.assertRaises(HttpError) as caught:
            resolve_origin(self.user, LOCALHOST, project_hint=self.rival_project.id)
        self.assertEqual(caught.exception.status_code, 400)


class PrivateOriginBuildTests(_Base):
    """The point, again: claim localhost, press Build, get a 202."""

    def setUp(self):
        super().setUp()
        self.token_row, self.token = ExtensionToken.mint(self.user, 'Work Chrome')

    def _submit(self, hint=None):
        site = {'origin': LOCALHOST, 'branch': 'main'}
        if hint is not None:
            site['project_hint'] = hint
        body = packet(site=site, page={'url': f'{LOCALHOST}/x', 'path': '/x'})
        return self.client.post(
            BUILDS_URL,
            data=json.dumps(body),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )

    def test_claim_localhost_then_build_is_202(self):
        self.assertEqual(self._claim(LOCALHOST).status_code, 201)
        resp = self._submit()
        self.assertEqual(resp.status_code, 202, resp.content)

    def test_an_ambiguous_build_with_a_hint_files_to_the_hinted_project(self):
        ws2 = _workspace(self.user, 'acme-two')
        second = Project.objects.create(
            owner=self.user, name='Second', github_repo='o/2', workspace=ws2
        )
        give_github(second, 'ghp_x')
        self.assertEqual(self._claim(LOCALHOST).status_code, 201)
        self.assertEqual(self._claim(LOCALHOST, project=second).status_code, 201)

        resp = self._submit(hint=second.id)
        self.assertEqual(resp.status_code, 202, resp.content)
        self.assertEqual(ExtensionBuild.objects.get().project, second)

        no_hint = self._submit()
        self.assertEqual(no_hint.status_code, 400, no_hint.content)
        self.assertIn('more than one of your projects', no_hint.json()['detail'])


class BackfillTests(TestCase):
    """Migration 0105's data step, run against rows shaped like the pre-migration world:
    scope_key blank, is_private False even for an admin-created private row."""

    def _backfill(self):
        module = importlib.import_module('devtools.migrations.0105_private_origin_scope')
        module.backfill_scope(django_apps, None)

    def setUp(self):
        self.user = User.objects.create(username='admin')
        self.workspace = _workspace(self.user, 'acme')
        self.project = Project.objects.create(
            owner=self.user, name='App', github_repo='o/a', workspace=self.workspace
        )

    def _pre_migration_row(self, origin):
        row = ProjectSiteOrigin.objects.create(project=self.project, origin=origin)
        # Blank out what save() computed, so the row looks like it predates 0105.
        ProjectSiteOrigin.objects.filter(pk=row.pk).update(scope_key='', is_private=False)
        return row

    def test_existing_rows_get_a_scope_key(self):
        row = self._pre_migration_row(ORIGIN)
        self._backfill()
        row.refresh_from_db()
        self.assertFalse(row.is_private)
        self.assertEqual(row.scope_key, f'w{self.workspace.id}')

    def test_an_admin_created_private_row_is_recognised_as_private(self):
        row = self._pre_migration_row(LOCALHOST)
        self._backfill()
        row.refresh_from_db()
        self.assertTrue(row.is_private)
        self.assertEqual(row.scope_key, f'w{self.workspace.id}')
