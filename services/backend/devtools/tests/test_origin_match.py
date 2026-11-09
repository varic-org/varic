"""Wildcard site origins: the pattern rules, and the scoping that makes them safe.

NO DATABASE IN THE FIRST HALF. `origin_match` is a leaf, so what a pattern MEANS is checked
without Django in the way — which is the point of having put it in a leaf.

Run: infra/scripts/backend_tests.sh devtools.tests.test_origin_match
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase

from devtools import origin_match
from devtools.extension.auth import resolve_origin
from devtools.factories import give_github
from devtools.models import (
    Project,
    ProjectSiteOrigin,
    Workspace,
    WorkspaceMembership,
)

PAT = 'https://*.example.com'


class PatternShapeTests(TestCase):
    """What may be claimed. Every refusal here is a 400 the claimant can act on."""

    def test_the_maintainers_two_cases(self):
        # uf-1234.example.com and uf-1236.example.com, one claim.
        self.assertTrue(origin_match.matches(PAT, 'https://uf-1234.example.com'))
        self.assertTrue(origin_match.matches(PAT, 'https://uf-1236.example.com'))
        # app.varic.ai and uat.varic.ai, one claim.
        for host in ('app', 'uat'):
            self.assertTrue(origin_match.matches('https://*.varic.ai', f'https://{host}.varic.ai'))

    def test_exactly_one_label_never_a_dot(self):
        self.assertFalse(origin_match.matches(PAT, 'https://a.b.example.com'))

    def test_never_the_bare_domain(self):
        self.assertFalse(origin_match.matches(PAT, 'https://example.com'))

    def test_the_scheme_is_exact(self):
        self.assertFalse(origin_match.matches(PAT, 'http://a.example.com'))

    def test_the_port_is_exact(self):
        # A claim on a public site must not quietly cover a dev server on the same name.
        self.assertFalse(origin_match.matches(PAT, 'https://a.example.com:8443'))
        self.assertTrue(
            origin_match.matches('https://*.example.com:8443', 'https://a.example.com:8443')
        )

    def test_an_empty_label_is_not_a_match(self):
        self.assertFalse(origin_match.matches(PAT, 'https://.example.com'))

    def test_a_plain_origin_matches_only_itself(self):
        self.assertTrue(origin_match.matches('https://a.example.com', 'https://a.example.com'))
        self.assertFalse(origin_match.matches('https://a.example.com', 'https://b.example.com'))

    def test_a_star_in_the_wrong_place_is_refused(self):
        for bad in ('https://uf-*.example.com', 'https://*.*.example.com', 'https://example.*'):
            with self.assertRaises(origin_match.PatternError, msg=bad):
                origin_match.assert_pattern(bad)

    def test_a_wildcard_needs_a_domain_under_it(self):
        for bad in ('https://*.so', 'https://*.com'):
            with self.assertRaises(origin_match.PatternError, msg=bad):
                origin_match.assert_pattern(bad)

    def test_a_legal_pattern_and_a_plain_origin_both_pass(self):
        origin_match.assert_pattern(PAT)
        origin_match.assert_pattern('https://uf-1.example.com')

    def test_exact_outranks_wildcard_and_longer_outranks_shorter(self):
        exact = origin_match.specificity('https://a.eu.example.com')
        deep = origin_match.specificity('https://*.eu.example.com')
        shallow = origin_match.specificity(PAT)
        self.assertGreater(exact, deep)
        self.assertGreater(deep, shallow)


class NormalizeTests(TestCase):
    """One spelling, or the unique constraint is decorative — patterns included."""

    def test_a_pattern_collapses_like_any_other_origin(self):
        for spelling in (
            'https://*.EXAMPLE.com.',
            'https://*.example.com:443',
            'HTTPS://*.Example.Com/',
        ):
            self.assertEqual(ProjectSiteOrigin.normalize(spelling), PAT, spelling)

    def test_a_plain_origin_is_untouched_by_the_wildcard_path(self):
        self.assertEqual(
            ProjectSiteOrigin.normalize('HTTPS://UF-1.Example.Com/'), 'https://uf-1.example.com'
        )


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
        self.project = Project.objects.create(
            owner=self.user, name='Previews', github_repo='acme/web', workspace=self.workspace
        )
        give_github(self.project, 'ghp_x')


class ScopeTests(_Base):
    """A site origin is a workspace boundary, ALWAYS — the rule migration 0109 installed."""

    def test_two_workspaces_may_hold_the_same_public_origin(self):
        # This is what the old `unique_public_origin` forbade, and forbidding it was
        # squatting: one account could permanently deny a domain to its real owner.
        other = User.objects.create(username='stranger')
        theirs = Project.objects.create(
            owner=other, name='Theirs', workspace=_workspace(other, 'other')
        )
        ProjectSiteOrigin.objects.create(
            project=self.project, origin='https://acme.com', created_by=self.user
        )
        ProjectSiteOrigin.objects.create(
            project=theirs, origin='https://acme.com', created_by=other
        )
        self.assertEqual(ProjectSiteOrigin.objects.filter(origin='https://acme.com').count(), 2)

    def test_but_only_once_within_one_workspace(self):
        mine = Project.objects.create(owner=self.user, name='Mine', workspace=self.workspace)
        ProjectSiteOrigin.objects.create(
            project=self.project, origin='https://acme.com', created_by=self.user
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProjectSiteOrigin.objects.create(
                project=mine, origin='https://acme.com', created_by=self.user
            )

    def test_a_wildcard_is_scoped_the_same_way(self):
        other = User.objects.create(username='stranger2')
        theirs = Project.objects.create(
            owner=other, name='Theirs', workspace=_workspace(other, 'other2')
        )
        ProjectSiteOrigin.objects.create(project=self.project, origin=PAT, created_by=self.user)
        ProjectSiteOrigin.objects.create(project=theirs, origin=PAT, created_by=other)
        self.assertEqual(ProjectSiteOrigin.objects.filter(origin=PAT).count(), 2)


class ResolveTests(_Base):
    """The authorization step, with wildcards in play."""

    def test_a_wildcard_resolves_a_host_nobody_claimed_exactly(self):
        ProjectSiteOrigin.objects.create(project=self.project, origin=PAT, created_by=self.user)
        got = resolve_origin(self.user, 'https://uf-1234.example.com')
        self.assertIsNotNone(got)
        self.assertEqual(got[0].id, self.project.id)

    def test_an_exact_claim_beats_a_wildcard(self):
        exact_project = Project.objects.create(
            owner=self.user, name='Exact', workspace=self.workspace
        )
        ProjectSiteOrigin.objects.create(project=self.project, origin=PAT, created_by=self.user)
        ProjectSiteOrigin.objects.create(
            project=exact_project, origin='https://uf-1.example.com', created_by=self.user
        )
        got = resolve_origin(self.user, 'https://uf-1.example.com')
        self.assertEqual(got[0].id, exact_project.id)

    def test_the_more_specific_wildcard_wins(self):
        deep = Project.objects.create(owner=self.user, name='Deep', workspace=self.workspace)
        ProjectSiteOrigin.objects.create(project=self.project, origin=PAT, created_by=self.user)
        ProjectSiteOrigin.objects.create(
            project=deep, origin='https://*.eu.example.com', created_by=self.user
        )
        got = resolve_origin(self.user, 'https://a.eu.example.com')
        self.assertEqual(got[0].id, deep.id)

    def test_another_workspaces_wildcard_never_resolves_for_this_caller(self):
        other = User.objects.create(username='stranger3')
        theirs = Project.objects.create(
            owner=other, name='Theirs', workspace=_workspace(other, 'other3')
        )
        ProjectSiteOrigin.objects.create(project=theirs, origin=PAT, created_by=other)
        # access_q runs before anything in origin_match is consulted — this is the boundary,
        # and it is the reason scoping the claims costs no tenancy.
        self.assertIsNone(resolve_origin(self.user, 'https://uf-1234.example.com'))

    def test_a_host_the_pattern_does_not_cover_still_404s(self):
        ProjectSiteOrigin.objects.create(project=self.project, origin=PAT, created_by=self.user)
        self.assertIsNone(resolve_origin(self.user, 'https://a.b.example.com'))
        self.assertIsNone(resolve_origin(self.user, 'https://example.com'))
        self.assertIsNone(resolve_origin(self.user, 'http://a.example.com'))

    def test_a_soft_deleted_project_is_not_reachable_through_a_wildcard(self):
        from django.utils import timezone

        ProjectSiteOrigin.objects.create(project=self.project, origin=PAT, created_by=self.user)
        Project.objects.filter(pk=self.project.pk).update(deleted_at=timezone.now())
        self.assertIsNone(resolve_origin(self.user, 'https://uf-1234.example.com'))
