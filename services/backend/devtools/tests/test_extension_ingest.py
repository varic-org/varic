"""Chrome extension ingest: the closed envelope, the authorization boundary, the early
rejects, and the absence of a spend ceiling.

The load-bearing assertion in this file is the NEGATIVE one — that a packet full of
fields this backend has never heard of is accepted, stored whole and warned about. That
property is what lets the extension ship on Chrome Web Store timescales while the
backend ships hourly (plan D3), and it is the one a well-meaning "let's validate the
input" change would silently destroy.

DB-GATED: Django TestCases needing the Postgres `db` host (docker compose).

Run:
    cd services/backend && DJANGO_SETTINGS_MODULE=config.settings \
        python -m unittest devtools.tests.test_extension_ingest -v
"""

import json
import os
from datetime import timedelta

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from devtools.extension import ingest as extension_ingest
from devtools.extension.auth import resolve_origin
from devtools.factories import give_github, project_connections
from devtools.models import (
    ExtensionBuild,
    ExtensionToken,
    Project,
    ProjectSiteOrigin,
    RunnerToken,
    Workspace,
    WorkspaceMembership,
)

ORIGIN = 'https://app.customer.com'
BUILDS_URL = '/api/devtools/extension/builds/'


def packet(**over):
    """A minimal VALID packet, plus a pile of things this backend has never heard of."""
    base = {
        'schema': {'envelope': 1, 'client': '0.3.2'},
        'v': 1,
        'build_id': 'bld_01J8XW9K3M2Q7R',
        'idempotency_key': 'bld_01J8XW9K3M2Q7R',
        'site': {'origin': ORIGIN, 'branch': 'main'},
        'page': {'url': f'{ORIGIN}/settings/billing', 'path': '/settings/billing'},
        'targets': {'t_7': {'target_id': 't_7', 'selectors': {'css': 'div.plan-card'}}},
        'entries': [
            {'entry_id': 'e_1', 'mode': 'pick', 'targets': ['t_7'], 'intent': {'note': 'tighter'}}
        ],
    }
    base.update(over)
    return base


class ExtensionIngestTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='designer')
        self.workspace = Workspace.objects.create(name='w', slug='w', created_by=self.user)
        WorkspaceMembership.objects.create(
            workspace=self.workspace, user=self.user, status=WorkspaceMembership.Status.ACTIVE
        )
        self.project = Project.objects.create(
            owner=self.user, name='p', github_repo='octo/hello', workspace=self.workspace
        )
        give_github(self.project, 'ghp_x')
        ProjectSiteOrigin.objects.create(project=self.project, origin=ORIGIN, created_by=self.user)
        self.token_row, self.token = ExtensionToken.mint(self.user, 'Work Chrome')

    def _post(self, body=None, token=None):
        return self.client.post(
            BUILDS_URL,
            data=json.dumps(body if body is not None else packet()),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {token or self.token}',
        )

    # ── the closed envelope, open payloads ────────────────────────────────────
    def test_unknown_fields_are_accepted_and_stored_verbatim(self):
        body = packet(
            teleport_mode={'wat': True},
            entries=[
                {
                    'entry_id': 'e_1',
                    'mode': 'pick',
                    'unheard_of': [1, 2, 3],
                    'intent': {'nested': {'also_new': 'yes'}},
                }
            ],
        )
        resp = self._post(body)
        self.assertEqual(resp.status_code, 202, resp.content)
        build = ExtensionBuild.objects.get(build_id=body['build_id'])
        # VERBATIM: the stored packet is the bytes that arrived, not a projection.
        self.assertEqual(build.packet, body)
        self.assertEqual(build.packet['entries'][0]['unheard_of'], [1, 2, 3])
        codes = {w['code'] for w in resp.json()['warnings']}
        self.assertIn('unknown_field', codes)

    def test_unknown_mode_warns_but_never_rejects(self):
        body = packet(entries=[{'entry_id': 'e_1', 'mode': 'holographic_scrub'}])
        resp = self._post(body)
        self.assertEqual(resp.status_code, 202, resp.content)
        warnings = resp.json()['warnings']
        self.assertIn('unknown_mode', {w['code'] for w in warnings})
        stored = ExtensionBuild.objects.get(build_id=body['build_id'])
        self.assertEqual(stored.packet['entries'][0]['mode'], 'holographic_scrub')

    def test_higher_envelope_version_warns_but_never_rejects(self):
        body = packet(schema={'envelope': 9, 'client': '9.9.9'})
        resp = self._post(body)
        self.assertEqual(resp.status_code, 202, resp.content)
        self.assertIn('server_older_than_client', {w['code'] for w in resp.json()['warnings']})

    def test_missing_envelope_field_is_the_one_thing_that_400s(self):
        body = packet()
        del body['schema']
        self.assertEqual(self._post(body).status_code, 400)

    # ── idempotency ───────────────────────────────────────────────────────────
    def test_retry_returns_the_same_build_id_and_202(self):
        first = self._post()
        second = self._post()
        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 202)
        self.assertEqual(first.json()['build_id'], second.json()['build_id'])
        self.assertEqual(ExtensionBuild.objects.count(), 1)

    # ── the authorization boundary ────────────────────────────────────────────
    def test_unmapped_origin_is_404_not_403(self):
        body = packet(site={'origin': 'https://someone-elses.example.com'})
        resp = self._post(body)
        self.assertEqual(resp.status_code, 404, resp.content)

    def test_origin_owned_by_another_workspace_is_404_not_403(self):
        other = User.objects.create(username='other')
        ws = Workspace.objects.create(name='w2', slug='w2', created_by=other)
        WorkspaceMembership.objects.create(
            workspace=ws, user=other, status=WorkspaceMembership.Status.ACTIVE
        )
        p2 = Project.objects.create(owner=other, name='p2', github_repo='o/r', workspace=ws)
        ProjectSiteOrigin.objects.create(project=p2, origin='https://theirs.example.com')
        resp = self._post(packet(site={'origin': 'https://theirs.example.com'}))
        self.assertEqual(resp.status_code, 404, resp.content)

    def test_soft_deleted_project_is_rejected(self):
        self.project.deleted_at = timezone.now()
        self.project.save(update_fields=['deleted_at'])
        # The origin row SURVIVES the soft delete on purpose — this asserts the explicit
        # deleted_at guard in resolve_origin, not the absence of a mapping.
        self.assertTrue(ProjectSiteOrigin.objects.filter(origin=ORIGIN).exists())
        self.assertEqual(self._post().status_code, 404)

    def test_membership_join_never_duplicates_the_resolved_project(self):
        """`.distinct()` in resolve_origin, and why the obvious test for it cannot be
        written today.

        access_q's docstring says outright that "callers must .distinct() — the
        membership join is multi-valued", and resolve_origin does. But the duplicate it
        guards against is CURRENTLY UNCONSTRUCTIBLE: WorkspaceMembership carries
        unique(workspace, user), so a user holds at most one membership row per
        workspace and the join fans out to exactly one. The invited/left/re-invited case
        reuses the row rather than adding one.

        So this asserts the two things that ARE true and are what would change: the
        constraint exists (it is the only reason the join is single-valued), and the
        resolution returns exactly one project. Relax that constraint — e.g. to make it
        conditional on status, so history is kept per join — and this test is where the
        breakage surfaces, with .distinct() already in place to absorb it.
        """
        from django.db import IntegrityError, transaction

        names = {c.name for c in WorkspaceMembership._meta.constraints}
        self.assertIn('unique_workspace_membership', names)
        with self.assertRaises(IntegrityError), transaction.atomic():
            WorkspaceMembership.objects.create(
                workspace=self.workspace,
                user=self.user,
                status=WorkspaceMembership.Status.ACTIVE,
            )
        self.assertEqual(
            ProjectSiteOrigin.objects.filter(
                Project.access_q(self.user, 'project__'), origin=ORIGIN
            ).count(),
            1,
        )
        resolved = resolve_origin(self.user, ORIGIN)
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved[0].id, self.project.id)
        self.assertEqual(self._post().status_code, 202)

    def test_project_hint_is_never_trusted(self):
        resp = self._post(packet(site={'origin': ORIGIN, 'project_hint': 99999}))
        self.assertEqual(resp.status_code, 202, resp.content)
        self.assertIn('project_hint_mismatch', {w['code'] for w in resp.json()['warnings']})
        self.assertEqual(ExtensionBuild.objects.get().project_id, self.project.id)

    # ── early rejects ─────────────────────────────────────────────────────────
    def test_local_execution_project_with_creds_is_accepted(self):
        """FLIPS the old cloud-only reject (D-A1's pre-authorized reversal, 2026-08-29).

        The 400 existed because a build accepted for a local project would sit
        ACCEPTED forever with nothing to move it. The 24h extension reaper
        (devtools.tasks.extension) now owns that case, so a local project with a
        GitHub credential gets the same 202 a cloud one does — its own varic-runner
        claims the envelope through the ordinary claim endpoints."""
        self.project.execution_mode = Project.ExecutionMode.LOCAL
        self.project.save(update_fields=['execution_mode'])
        resp = self._post()
        self.assertEqual(resp.status_code, 202, resp.content)
        self.assertEqual(ExtensionBuild.objects.filter(project=self.project).count(), 1)

    def test_missing_github_credential_is_rejected_at_accept(self):
        # "No credential" is now the absence of a CONNECTION: `ProjectCredential`
        # survives the consolidation holding app-env and vendor keys, so deleting it
        # would leave the GitHub token exactly where it is (Step 6b).
        project_connections(self.project).delete()
        resp = self._post()
        self.assertEqual(resp.status_code, 403, resp.content)
        self.assertEqual(ExtensionBuild.objects.count(), 0)

    def test_local_project_without_creds_is_still_rejected(self):
        """A creds-less local run never pushes (runner/main.py hard-fails it), so a 202
        here would promise a pull request that cannot exist. The un-gate removed the
        execution-mode reject, never the credential one."""
        self.project.execution_mode = Project.ExecutionMode.LOCAL
        self.project.save(update_fields=['execution_mode'])
        # "No credential" is now the absence of a CONNECTION: `ProjectCredential`
        # survives the consolidation holding app-env and vendor keys, so deleting it
        # would leave the GitHub token exactly where it is (Step 6b).
        project_connections(self.project).delete()
        resp = self._post()
        self.assertEqual(resp.status_code, 403, resp.content)
        self.assertEqual(ExtensionBuild.objects.count(), 0)

    # ── the runner_offline warning (local projects only, never a reject) ──────
    def _warning_codes(self, resp):
        self.assertEqual(resp.status_code, 202, resp.content)
        return {w['code'] for w in resp.json()['warnings']}

    def _go_local(self, last_seen_at=None, token=False):
        self.project.execution_mode = Project.ExecutionMode.LOCAL
        self.project.save(update_fields=['execution_mode'])
        if token or last_seen_at is not None:
            RunnerToken.objects.create(project=self.project, last_seen_at=last_seen_at)

    def test_local_project_with_no_runner_token_warns_runner_offline_first(self):
        """FIRST, not just present: the panel renders only warnings[0]'s detail in
        full, so runner_offline must outrank e.g. a project_hint mismatch — "your
        runner is off" is the sentence the designer needs, server-side only."""
        self._go_local()
        resp = self._post(packet(site={'origin': ORIGIN, 'project_hint': 99999}))
        codes = [w['code'] for w in resp.json()['warnings']]
        self.assertIn('project_hint_mismatch', codes)
        self.assertEqual(codes[0], 'runner_offline', f'runner_offline buried: {codes}')

    def test_local_project_whose_runner_never_checked_in_warns(self):
        self._go_local(token=True)  # token exists, last_seen_at never stamped
        self.assertIn('runner_offline', self._warning_codes(self._post()))

    def test_local_project_with_a_stale_checkin_warns(self):
        self._go_local(last_seen_at=timezone.now() - timedelta(minutes=11))
        self.assertIn('runner_offline', self._warning_codes(self._post()))

    def test_local_project_with_a_recent_checkin_does_not_warn(self):
        self._go_local(last_seen_at=timezone.now() - timedelta(minutes=2))
        self.assertNotIn('runner_offline', self._warning_codes(self._post()))

    def test_cloud_project_never_warns_runner_offline(self):
        # No RunnerToken at all — the fleet's liveness is not this warning's business.
        self.assertNotIn('runner_offline', self._warning_codes(self._post()))

    def test_there_is_no_daily_ceiling_any_more(self):
        """REPLACES `test_daily_ceiling_is_enforced`.

        The ceiling (OQ-7, 20 agent runs per project per rolling 24h) was removed
        outright, after it stopped ordinary testing with a 429. This pins the removal
        rather than deleting the test: a ceiling that
        creeps back in unnoticed would refuse a designer's build for a reason nobody chose
        this time either. What it protected — an unbounded spend on the project's own key —
        is now protected by nothing, which is stated at the site in api_extension_builds.py.
        """
        for n in range(25):
            body = packet(build_id=f'bld_{n}', idempotency_key=f'k_{n}')
            self.assertEqual(self._post(body).status_code, 202, f'build {n} was refused')
        self.assertEqual(ExtensionBuild.objects.count(), 25)

    def test_a_build_may_cover_several_pages_of_one_origin(self):
        """REPLACES an assertion that a two-page build is a 400.

        That rule was never enforced against our own client and its failure was silent: a
        designer marking up /a, walking to /b in the same tab and marking again produced
        marks that all claimed the ENVELOPE's page, so the ingest saw one route, the cap
        never tripped, and /b's marks were resolved against /a's route. The route is what
        pins which instance of a shared component was meant, so that was a confident edit
        to a page nobody was looking at. Marks carry their own page now, and the arc
        resolves every route.
        """
        body = packet(
            entries=[
                {'entry_id': 'e_1', 'mode': 'pick', 'page': {'path': '/a'}},
                {'entry_id': 'e_2', 'mode': 'pick', 'page': {'path': '/b'}},
            ]
        )
        resp = self._post(body)
        self.assertEqual(resp.status_code, 202, resp.content)
        self.assertEqual([r['path'] for r in resp.json()['routes']], ['/a', '/b'])

    def test_past_the_page_cap_the_build_is_refused_with_a_reason(self):
        """One build is still one branch and one pull request. A PR spanning more pages
        than a reviewer can hold in their head is the thing the cap protects."""
        over = extension_ingest.MAX_ROUTES + 1
        body = packet(
            entries=[
                {'entry_id': f'e_{n}', 'mode': 'pick', 'page': {'path': f'/p{n}'}}
                for n in range(over)
            ]
        )
        resp = self._post(body)
        self.assertEqual(resp.status_code, 400)
        self.assertIn(str(over), resp.json()['detail'])
        self.assertIn('press Build more than once', resp.json()['detail'])

    def test_oversized_packet_is_rejected(self):
        body = packet(note='x' * (1024 * 1024 + 10))
        self.assertEqual(self._post(body).status_code, 400)

    # ── the token ─────────────────────────────────────────────────────────────
    def test_no_token_is_401(self):
        resp = self.client.post(
            BUILDS_URL, data=json.dumps(packet()), content_type='application/json'
        )
        self.assertEqual(resp.status_code, 401)

    def test_revoked_and_expired_tokens_are_401(self):
        self.token_row.revoked_at = timezone.now()
        self.token_row.save(update_fields=['revoked_at'])
        self.assertEqual(self._post().status_code, 401)
        self.token_row.revoked_at = None
        self.token_row.expires_at = timezone.now() - timezone.timedelta(days=1)
        self.token_row.save(update_fields=['revoked_at', 'expires_at'])
        self.assertEqual(self._post().status_code, 401)

    def test_plaintext_token_is_never_stored(self):
        self.assertNotEqual(self.token_row.token_hash, self.token)
        self.assertFalse(ExtensionToken.objects.filter(token_hash=self.token).exists())

    def test_a_superseded_entry_is_not_reported_as_work(self):
        """`routes[].entry_ids` is the WORK, and the 202 is a promise about it.

        A re-capture supersedes an earlier entry, which stays in the packet as provenance
        and is excluded from `active_entries` — so nothing downstream will ever resolve it,
        ticket it or skip it. Reporting it here told the designer a mark was received that
        the pull request can never account for.
        """
        body = packet(
            entries=[
                {'entry_id': 'e_1', 'mode': 'pick'},
                {'entry_id': 'e_2', 'mode': 'pick', 'supersedes': 'e_1'},
            ]
        )
        resp = self._post(body)
        self.assertEqual(resp.status_code, 202, resp.content)
        self.assertEqual(resp.json()['routes'][0]['entry_ids'], ['e_2'])

    def test_a_superseded_entry_is_still_stored_as_provenance(self):
        body = packet(
            entries=[
                {'entry_id': 'e_1', 'mode': 'pick'},
                {'entry_id': 'e_2', 'mode': 'pick', 'supersedes': 'e_1'},
            ]
        )
        self._post(body)
        row = ExtensionBuild.objects.get(build_id=body['build_id'])
        self.assertEqual([e['entry_id'] for e in row.packet['entries']], ['e_1', 'e_2'])

    def test_routes_are_grouped_by_page(self):
        resp = self._post()
        routes = resp.json()['routes']
        self.assertEqual(len(routes), 1)
        self.assertEqual(routes[0]['path'], '/settings/billing')
        self.assertEqual(routes[0]['entry_ids'], ['e_1'])

    def test_a_non_string_entry_id_never_500s_the_accept_or_the_poll(self):
        """OPEN PAYLOADS — and `entry_id` is one of them.

        `ExtensionRouteOut.entry_ids` is `list[str]`, which pydantic v2 REJECTS an int for
        rather than coercing, and the 202 is composed AFTER the row has committed. So an
        `entry_id` of `7` was a 500 on the accept and a 500 on every poll afterwards, since
        the poll re-serialises the same stored `routes`. Nothing about the packet was
        unstorable; only the response shape said so.
        """
        body = packet(entries=[{'entry_id': 7, 'mode': 'pick'}, {'mode': 'pick'}])
        resp = self._post(body)
        self.assertEqual(resp.status_code, 202, resp.content)
        ids = resp.json()['routes'][0]['entry_ids']
        self.assertTrue(all(isinstance(i, str) for i in ids), ids)
        poll = self.client.get(
            f'{BUILDS_URL}{body["build_id"]}/', HTTP_AUTHORIZATION=f'Bearer {self.token}'
        )
        self.assertEqual(poll.status_code, 200, poll.content)

    def test_an_unbounded_entry_id_is_capped_before_it_becomes_a_key(self):
        """The id is a dict key here and a `varchar` downstream. A client — or a model
        writing a packet — may send any length, and neither of those places wants it."""
        body = packet(entries=[{'entry_id': 'x' * 4000, 'mode': 'pick'}])
        resp = self._post(body)
        self.assertEqual(resp.status_code, 202, resp.content)
        entry_id = resp.json()['routes'][0]['entry_ids'][0]
        self.assertEqual(len(entry_id), extension_ingest.MAX_ENTRY_ID)


class SiteOriginTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='u')
        self.project = Project.objects.create(owner=self.user, name='p', github_repo='o/r')

    def test_origin_is_normalized_on_save(self):
        row = ProjectSiteOrigin.objects.create(
            project=self.project, origin='HTTPS://App.Customer.COM/settings/?a=1'
        )
        self.assertEqual(row.origin, 'https://app.customer.com')

    def test_origin_is_globally_unique(self):
        from django.db import IntegrityError

        other = Project.objects.create(owner=self.user, name='p2', github_repo='o/r2')
        ProjectSiteOrigin.objects.create(project=self.project, origin=ORIGIN)
        with self.assertRaises(IntegrityError):
            ProjectSiteOrigin.objects.create(project=other, origin=ORIGIN)

    def test_ssrf_shaped_origins_are_refused(self):
        from devtools.urlguard import UrlGuardError

        for bad in ('http://127.0.0.1:8000', 'file:///etc/passwd', 'http://169.254.169.254'):
            with self.assertRaises(UrlGuardError, msg=bad):
                ProjectSiteOrigin.objects.create(project=self.project, origin=bad)


class EntryRefTests(TestCase):
    """The ONE name a mark is known by, and the property the whole namespace exists for:
    two marks that differ must not end up under one name.

    The positional fallback was reserved to close exactly that collision (two nameless
    marks, one verdict row, one outcome between them). The 64-character cap re-opened it by
    a different door: `entry_id` is open payload, so two ids that agree for 64 characters
    and differ afterwards were truncated onto ONE ref — and the ref is the identity key on
    the verdict row, the key `sink.rows` holds, and the key `extension_rehydrate.pairs_for`
    pairs on. The cap itself is not the bug: `ExtensionVerdict.entry_id` really is 64 wide.
    """

    def _long(self, tail):
        return 'e_' + 'x' * 70 + tail

    def test_two_ids_that_differ_only_past_the_cap_get_different_refs(self):
        self.assertNotEqual(
            extension_ingest.entry_ref(self._long('a'), 0),
            extension_ingest.entry_ref(self._long('b'), 1),
        )

    def test_a_capped_ref_still_fits_the_verdict_column(self):
        ref = extension_ingest.entry_ref(self._long('a'), 0)
        self.assertEqual(len(ref), extension_ingest.MAX_ENTRY_ID)

    def test_a_capped_ref_is_the_same_name_wherever_it_is_computed(self):
        """Both ends compute it independently, from the same id at the same position, and
        a name that depended on anything else would put the two ends back out of step."""
        self.assertEqual(
            extension_ingest.entry_ref(self._long('a'), 0),
            extension_ingest.entry_ref(self._long('a'), 0),
        )

    def test_a_capped_ref_still_shows_the_id_it_came_from(self):
        """It is read by a human debugging a build, so it keeps the front of the id."""
        self.assertTrue(extension_ingest.entry_ref(self._long('a'), 0).startswith('e_xxx'))

    def test_a_short_id_is_untouched(self):
        self.assertEqual(extension_ingest.entry_ref('e_1', 3), 'e_1')

    def test_the_positional_namespace_is_still_reserved(self):
        self.assertEqual(extension_ingest.entry_ref('e#3', 0), 'e#0')
        self.assertEqual(extension_ingest.entry_ref('', 2), 'e#2')
        self.assertEqual(extension_ingest.entry_ref(7, 1), 'e#1')

    def test_a_client_cannot_send_a_ref_that_claims_a_capped_ids_name(self):
        """The capped shape is reserved for the same reason the positional one is: a name
        the client can also send is a name two marks can share."""
        stolen = extension_ingest.entry_ref(self._long('a'), 0)
        self.assertEqual(extension_ingest.entry_ref(stolen, 5), 'e#5')
