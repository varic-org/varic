"""Claiming an origin, and the fact that claiming one MAKES A BUILD WORK.

The last test in this file is the point of the whole exercise. `ProjectSiteOrigin` is the
authorization boundary that selects a project for an extension build, and until the claim
API landed nothing outside the Django admin could create one — so the build endpoint
returned 404 for 100% of real users. `ClaimThenBuildTests` drives the API a
human actually has (claim, then submit) and asserts the 202. If it ever goes back to
404, the feature is unreachable again and this is the test that says so.

Everything above it guards the boundary the claim route sits on: 404-not-403 for a
stranger, ONE row for the three browser-produced spellings of one origin, a clean 409
that names nothing on a cross-workspace collision, and a release that actually frees the
name.

DB-GATED, like its two siblings. Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_origins
"""

import json
import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase

from devtools.factories import give_github
from devtools.models import (
    ExtensionToken,
    Project,
    ProjectSiteOrigin,
    Workspace,
    WorkspaceMembership,
)
from devtools.tests.extension_builder_case import setUpModule  # noqa: F401

from .test_extension_ingest import BUILDS_URL, ORIGIN, packet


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
            owner=self.user, name='Acme App', github_repo='octo/hello', workspace=self.workspace
        )
        give_github(self.project, 'ghp_x')
        self.client.force_login(self.user)

    def _list_url(self, project=None):
        return f'/api/devtools/projects/{(project or self.project).id}/site-origins/'

    def _claim(self, origin, project=None, **extra):
        return self.client.post(
            self._list_url(project),
            data=json.dumps({'origin': origin, **extra}),
            content_type='application/json',
        )


class ClaimHappyPathTests(_Base):
    def test_claim_list_delete(self):
        resp = self._claim(ORIGIN, default_branch='develop')
        self.assertEqual(resp.status_code, 201, resp.content)
        row_id = resp.json()['id']
        self.assertEqual(resp.json()['origin'], ORIGIN)
        self.assertEqual(resp.json()['default_branch'], 'develop')
        # v1 claims are never verified — the UI must not be able to imply otherwise.
        self.assertIsNone(resp.json()['verified_at'])

        listed = self.client.get(self._list_url())
        self.assertEqual(listed.status_code, 200)
        self.assertEqual([r['origin'] for r in listed.json()], [ORIGIN])

        gone = self.client.delete(f'/api/devtools/site-origins/{row_id}/')
        self.assertEqual(gone.status_code, 204)
        self.assertEqual(self.client.get(self._list_url()).json(), [])

    def test_default_branch_is_blank_and_blank_means_follow_the_project(self):
        """THIS TEST USED TO ASSERT THE BUG. It pinned the literal 'main', which is what the
        claim route stored when the payload said nothing — and nothing can ever change the
        column afterwards, because no route sets it. Every reader resolves
        `origin_row.default_branch or project.default_branch`, so that literal OUTRANKED the
        project's real default: a project defaulting to `develop` had the panel header, the
        settings row and the picker's "default" tag all say `main`, while the resolver read
        `develop`. Blank falls through, and tracks a project that changes its default later."""
        self.assertEqual(self._claim(ORIGIN).json()['default_branch'], '')

    def test_a_branch_the_caller_actually_named_is_still_kept(self):
        got = self._claim('https://named.customer.com', default_branch='release/2.0')
        self.assertEqual(got.status_code, 201, got.content)
        self.assertEqual(got.json()['default_branch'], 'release/2.0')

    def test_list_shows_only_this_projects_origins(self):
        other = Project.objects.create(
            owner=self.user, name='Other', github_repo='octo/other', workspace=self.workspace
        )
        self._claim(ORIGIN)
        self._claim('https://other.customer.com', project=other)
        self.assertEqual([r['origin'] for r in self.client.get(self._list_url()).json()], [ORIGIN])


class AccessBoundaryTests(_Base):
    """404, never 403 — api.py's house rule. A 403 would confirm the project exists."""

    def setUp(self):
        super().setUp()
        self.stranger = User.objects.create(username='stranger')
        _workspace(self.stranger, 'rival')
        self.client.force_login(self.stranger)

    def test_claim_on_unreachable_project_is_404(self):
        resp = self._claim(ORIGIN)
        self.assertEqual(resp.status_code, 404)
        self.assertNotIn('Acme', resp.content.decode())

    def test_list_on_unreachable_project_is_404(self):
        self.assertEqual(self.client.get(self._list_url()).status_code, 404)

    def test_delete_of_someone_elses_claim_is_404_and_leaves_the_row(self):
        row = ProjectSiteOrigin.objects.create(project=self.project, origin=ORIGIN)
        resp = self.client.delete(f'/api/devtools/site-origins/{row.id}/')
        self.assertEqual(resp.status_code, 404)
        self.assertTrue(ProjectSiteOrigin.objects.filter(id=row.id).exists())


class NormalizationTests(_Base):
    """The three spellings a BROWSER actually produces for one origin. Each one this
    collapses is a near-miss row another workspace could otherwise claim and quietly
    receive this project's builds through."""

    SPELLINGS = (
        'https://App.Example.com/',
        'https://app.example.com:443',
        'https://app.example.com.',
    )

    def test_near_misses_collapse_to_one_claim(self):
        first = self._claim(self.SPELLINGS[0])
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(first.json()['origin'], 'https://app.example.com')
        for spelling in self.SPELLINGS[1:]:
            repeat = self._claim(spelling)
            self.assertEqual(repeat.status_code, 409, f'{spelling} became a second claim')
        self.assertEqual(ProjectSiteOrigin.objects.filter(project=self.project).count(), 1)

    def test_a_re_claim_by_the_holder_names_the_project_that_holds_it(self):
        self._claim(self.SPELLINGS[0])
        detail = self._claim(self.SPELLINGS[1]).json()['detail']
        self.assertIn('Acme App', detail)

    def test_an_internationalised_domain_is_stored_the_way_the_browser_sends_it(self):
        """`urlsplit` performs no domain-to-ASCII; the WHATWG URL parser does. So
        `location.origin` on a unicode domain is ALWAYS punycode, and a designer who pasted
        the unicode spelling out of their address bar stored a row the panel could never
        match — a permanent "Project not connected" with nothing logged to say why."""
        self.assertEqual(ProjectSiteOrigin.normalize('https://köln.de'), 'https://xn--kln-sna.de')
        self.assertEqual(
            ProjectSiteOrigin.normalize('https://köln.de'),
            ProjectSiteOrigin.normalize('https://xn--kln-sna.de'),
        )

    def test_the_two_spellings_are_one_claim_and_not_two(self):
        """`origin` is unique GLOBALLY, so a punycode spelling left claimable was a way to
        permanently deny the real owner the only spelling that actually works."""
        first = self._claim('https://köln.de')
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(first.json()['origin'], 'https://xn--kln-sna.de')
        repeat = self._claim('https://xn--kln-sna.de')
        self.assertEqual(repeat.status_code, 409, repeat.content)

    def test_a_hostname_that_cannot_be_encoded_is_left_alone_rather_than_raising(self):
        """Unrepresentable gets the same answer every other unparseable shape gets: pass it
        through, match no claim, 404. Raising here would be raising inside the resolve path
        on untrusted input."""
        hostile = 'https://' + 'ü' * 200 + '.example.com'
        self.assertIsInstance(ProjectSiteOrigin.normalize(hostile), str)


class CrossWorkspaceTests(_Base):
    """A SITE ORIGIN IS A WORKSPACE BOUNDARY (migration 0109).

    This class used to be called ConflictTests and asserted the opposite: that a public
    origin was unique across all of Varic and a second workspace got a 409. That rule is
    gone. It was never what protected tenancy — `resolve_origin` applies `Project.access_q`
    before it reads a row, which is asserted below — and what it actually bought was
    squatting: one account could permanently deny a domain to the customer who owns it, and
    it made wildcards unshippable (`*.vercel.app` on a global rule takes every other
    customer's previews).
    """

    def setUp(self):
        super().setUp()
        self.rival = User.objects.create(username='rival')
        rival_ws = _workspace(self.rival, 'rival')
        self.rival_project = Project.objects.create(
            owner=self.rival, name='Rival Secret App', github_repo='r/secret', workspace=rival_ws
        )
        ProjectSiteOrigin.objects.create(project=self.rival_project, origin=ORIGIN)

    def test_another_workspace_may_claim_the_same_origin(self):
        resp = self._claim(ORIGIN)
        self.assertEqual(resp.status_code, 201, resp.content)

    def test_the_reply_names_neither_the_other_workspace_nor_its_project(self):
        # Still true, and still the point: a claim tells you nothing about who else holds
        # the name. There is simply no refusal to leak through any more.
        body = self._claim(ORIGIN).content.decode()
        for secret in ('Rival Secret App', 'rival', 'r/secret'):
            self.assertNotIn(secret, body)

    def test_both_claims_stand_and_neither_disturbs_the_other(self):
        self._claim(ORIGIN)
        rows = ProjectSiteOrigin.objects.filter(origin=ORIGIN).select_related('project')
        self.assertEqual(rows.count(), 2)
        self.assertIn(self.rival_project.id, [r.project_id for r in rows])

    def test_and_each_resolves_only_for_its_own_members(self):
        """THE BOUNDARY, asserted directly — this is what the old global unique was
        mistakenly credited with. Two workspaces hold one origin; each caller reaches their
        own project and never the other's."""
        from devtools.extension.auth import resolve_origin

        self._claim(ORIGIN)
        mine = resolve_origin(self.user, ORIGIN)
        theirs = resolve_origin(self.rival, ORIGIN)
        self.assertIsNotNone(mine)
        self.assertIsNotNone(theirs)
        self.assertEqual(mine[0].workspace_id, self.workspace.id)
        self.assertEqual(theirs[0].id, self.rival_project.id)
        self.assertNotEqual(mine[0].id, theirs[0].id)

    def test_release_frees_the_origin_for_another_workspace(self):
        held = ProjectSiteOrigin.objects.get(origin=ORIGIN)
        self.client.force_login(self.rival)
        self.assertEqual(
            self.client.delete(f'/api/devtools/site-origins/{held.id}/').status_code, 204
        )
        self.client.force_login(self.user)
        self.assertEqual(self._claim(ORIGIN).status_code, 201)


class RejectedOriginTests(_Base):
    """The urlguard rejects. Private NAMES are no longer refused here — they claim
    per-scope (D-A3 phase 2, test_extension_private_origins.py); only literal private
    ADDRESSES stay out."""

    def test_loopback_and_intranet_names_are_claimable_scoped_to_the_workspace(self):
        """THIS TEST USED TO ASSERT THE INTERIM REFUSAL. Refusing was right while `origin`
        was globally unique — claiming `localhost:3000` would have denied it to every other
        customer forever. Now private names are unique per scope, so the refusal would just
        be a broken door."""
        for origin in (
            'http://localhost:3000',
            'http://app.localhost:5173',
            'http://macbook.local',
            'http://api.internal',
            'http://dev',
        ):
            resp = self._claim(origin)
            self.assertEqual(resp.status_code, 201, f'{origin} was refused: {resp.content}')
            row = ProjectSiteOrigin.objects.get(origin=origin)
            self.assertTrue(row.is_private, origin)
            self.assertEqual(row.scope_key, f'w{self.workspace.id}', origin)

    def test_literal_private_addresses_are_refused_by_urlguard(self):
        for origin in ('http://127.0.0.1:8000', 'http://192.168.1.10', 'http://[::1]:3000'):
            resp = self._claim(origin)
            self.assertEqual(resp.status_code, 400, origin)
            # The refusal must hand the developer the spelling that DOES work.
            self.assertIn('localhost', resp.json()['detail'], origin)

    def test_non_http_schemes_and_junk_are_400_not_500(self):
        for origin in ('ftp://app.example.com', 'app.example.com', '', 'https://', 'https://h:abc'):
            self.assertEqual(self._claim(origin).status_code, 400, repr(origin))

    def test_embedded_credentials_are_stripped_not_stored(self):
        """`normalize` reads `.hostname`, so userinfo is gone before validation and the
        stored claim is the bare origin. Asserted rather than assumed: a secret that
        survived into this column would be readable by every workspace admin who can list
        origins, and would make `user:pw@host` a SECOND claimable spelling of one domain."""
        resp = self._claim('https://user:pw@app.example.com')
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.json()['origin'], 'https://app.example.com')


class ClaimThenBuildTests(_Base):
    """THE POINT. Claim through the API a human has, then submit a build to the endpoint
    that used to 404 for everyone."""

    def setUp(self):
        super().setUp()
        self.token_row, self.token = ExtensionToken.mint(self.user, 'Work Chrome')

    def _submit(self):
        return self.client.post(
            BUILDS_URL,
            data=json.dumps(packet()),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )

    def test_build_is_404_before_the_claim_and_202_after_it(self):
        before = self._submit()
        self.assertEqual(before.status_code, 404, 'the bug this feature fixes has changed shape')

        claimed = self._claim(ORIGIN)
        self.assertEqual(claimed.status_code, 201, claimed.content)

        after = self._submit()
        self.assertEqual(after.status_code, 202, after.content)
        self.assertEqual(after.json()['status'], 'accepted')

    def test_a_build_from_a_browser_spelling_resolves_the_normalized_claim(self):
        """The claim was typed with a trailing slash and mixed case; the extension sends
        what `location.origin` gave it. Both sides normalize or the claim is decorative."""
        self.assertEqual(self._claim(f'{ORIGIN.upper()}/').status_code, 201)
        self.assertEqual(self._submit().status_code, 202)

    def test_releasing_the_claim_makes_builds_404_again(self):
        row_id = self._claim(ORIGIN).json()['id']
        self.assertEqual(self._submit().status_code, 202)
        self.assertEqual(
            self.client.delete(f'/api/devtools/site-origins/{row_id}/').status_code, 204
        )
        self.assertEqual(self._submit().status_code, 404)


class DeleteReleasesClaimsTests(_Base):
    """The bug: soft-deleting a project left its ProjectSiteOrigin rows squatting the
    globally-unique public origin for the whole purge grace window —
    the successor project's claim 409'd against the user's own dead row, with copy that
    blamed a foreign workspace. Claims are an AUTHORIZATION slot, not recoverable data:
    delete releases them, and a pre-fix stray neither blocks a claim nor resolves."""

    def _delete_project(self, project=None):
        resp = self.client.delete(f'/api/devtools/projects/{(project or self.project).id}/')
        self.assertEqual(resp.status_code, 204, resp.content)

    def test_delete_project_releases_its_origin_claims(self):
        self.assertEqual(self._claim(ORIGIN).status_code, 201)
        self._delete_project()
        self.assertFalse(ProjectSiteOrigin.objects.filter(origin=ORIGIN).exists())

    def test_released_origin_is_claimable_by_a_project_in_the_same_workspace(self):
        self.assertEqual(self._claim(ORIGIN).status_code, 201)
        self._delete_project()
        p2 = Project.objects.create(
            owner=self.user, name='Successor', github_repo='octo/two', workspace=self.workspace
        )
        self.assertEqual(self._claim(ORIGIN, project=p2).status_code, 201)

    def test_released_origin_is_claimable_by_another_workspace(self):
        self.assertEqual(self._claim(ORIGIN).status_code, 201)
        self._delete_project()
        rival = User.objects.create(username='rival2')
        rival_ws = _workspace(rival, 'rival2')
        rp = Project.objects.create(
            owner=rival, name='RivalNew', github_repo='r/new', workspace=rival_ws
        )
        self.client.force_login(rival)
        self.assertEqual(self._claim(ORIGIN, project=rp).status_code, 201)

    def test_a_strayed_public_row_neither_blocks_a_claim_nor_resolves_at_ingest(self):
        # The pre-fix stray, exactly as found in the dev DB: row present, holder
        # soft-deleted OUTSIDE the delete route (so the release in (a) never ran).
        from django.utils import timezone

        from devtools.extension.auth import resolve_origin

        ProjectSiteOrigin.objects.create(project=self.project, origin=ORIGIN)
        Project.objects.filter(pk=self.project.pk).update(deleted_at=timezone.now())
        self.assertIsNone(resolve_origin(self.user, ORIGIN))  # never resolves at ingest
        ws2 = _workspace(self.user, 'acme-two')
        p2 = Project.objects.create(
            owner=self.user, name='Twin', github_repo='octo/twin', workspace=ws2
        )
        resp = self._claim(ORIGIN, project=p2)
        self.assertEqual(resp.status_code, 201, resp.content)
        rows = ProjectSiteOrigin.objects.filter(origin=ORIGIN)
        self.assertEqual([r.project_id for r in rows], [p2.id])  # stray reaped, one holder

    def test_a_strayed_private_row_neither_blocks_a_claim_in_its_scope(self):
        private = 'http://localhost:3000'
        self.assertEqual(self._claim(private).status_code, 201)
        from django.utils import timezone

        Project.objects.filter(pk=self.project.pk).update(deleted_at=timezone.now())
        p2 = Project.objects.create(
            owner=self.user, name='SameScope', github_repo='octo/ss', workspace=self.workspace
        )
        resp = self._claim(private, project=p2)
        self.assertEqual(resp.status_code, 201, resp.content)


class ConflictCopyTests(_Base):
    """The 409 names the holder exactly when the caller can already SEE the holder
    (access_q — every ACTIVE membership, never just the active workspace), and stays
    opaque for a genuinely foreign holder. A member of the holding project's own
    workspace was told a foreign workspace held their own origin."""

    def test_a_holder_in_ANOTHER_of_my_workspaces_is_no_longer_a_conflict(self):
        # The reported shape: three workspaces; the holder lives in w1, the claim is made from a
        # project in another of the caller's workspaces. Under per-workspace scoping those
        # are two scopes, so both claims stand — and `resolve_origin` then has two matches
        # for this user, which is the pre-existing `project_hint` ambiguity path.
        w1 = _workspace(self.user, 'w1')
        _workspace(self.user, 'w3')
        holder = Project.objects.create(
            owner=self.user, name='samvaad', github_repo='o/samvaad', workspace=w1
        )
        ProjectSiteOrigin.objects.create(project=holder, origin=ORIGIN)
        self.assertEqual(self._claim(ORIGIN).status_code, 201)

    def test_a_holder_in_THIS_workspace_still_conflicts_and_is_named(self):
        # The 409 that remains, and the only one a route can now produce: same scope, and
        # therefore a project the caller can see and go and release.
        holder = Project.objects.create(
            owner=self.user, name='samvaad', github_repo='o/samvaad', workspace=self.workspace
        )
        ProjectSiteOrigin.objects.create(project=holder, origin=ORIGIN)
        resp = self._claim(ORIGIN)
        self.assertEqual(resp.status_code, 409, resp.content)
        detail = resp.json()['detail']
        self.assertIn('samvaad', detail)
        self.assertNotIn('another Varic workspace', detail)

    def test_private_conflict_with_an_accessible_holder_names_it(self):
        private = 'http://localhost:3000'
        holder = Project.objects.create(
            owner=self.user, name='DevHolder', github_repo='o/dev', workspace=self.workspace
        )
        ProjectSiteOrigin.objects.create(project=holder, origin=private)
        resp = self._claim(private)
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertIn('DevHolder', resp.json()['detail'])

    def test_the_maintainers_repro_now_claims_instead_of_blaming_a_foreign_workspace(self):
        # The full incident: claim, delete the holder through the API, claim again
        # from the new twin. Pre-fix: 409 + "another Varic workspace". Post-fix: 201.
        self.assertEqual(self._claim(ORIGIN).status_code, 201)
        self.assertEqual(
            self.client.delete(f'/api/devtools/projects/{self.project.id}/').status_code, 204
        )
        ws2 = _workspace(self.user, 'new-home')
        twin = Project.objects.create(
            owner=self.user, name='samvaad-twin', github_repo='o/st', workspace=ws2
        )
        resp = self._claim(ORIGIN, project=twin)
        self.assertEqual(resp.status_code, 201, resp.content)
