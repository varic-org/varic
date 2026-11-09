"""Every way a submitted packet used to become a 500 instead of a 400, plus the three
boundary holes beside them.

WHY A SEPARATE FILE from test_extension_ingest.py: that one asserts the DESIGN — closed
envelope, open payloads, the origin→project authorization boundary. This one is a
regression suite for an adversarial pass over the same code on 2026-08-21, where every
case below was reproduced against a running server. Keeping them apart keeps the design
file readable as a statement of intent, and keeps this one honest about what it is: a
list of things that were broken.

The common shape of the 500s: the route reads a RAW DICT rather than a ninja Schema (a
deliberate, documented deviation — the packet must be stored verbatim), and opting out of
Schema validation means the hand-written validator owes the type checks the Schema would
have made. It did not make them, and each miss was reachable by any signed-up user, since
anyone can mint themselves an extension token.

DB-GATED, like its sibling. Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_hardening
"""

import json
import os
from unittest import mock

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from devtools.api.extension_builds import _enqueue_once
from devtools.factories import give_github
from devtools.models import (
    ExtensionBuild,
    ExtensionToken,
    Project,
    ProjectSiteOrigin,
    Workspace,
    WorkspaceMembership,
)
from devtools.models.extension.extension_token import IDLE_TTL, MAX_ACTIVE_PER_USER

from .test_extension_ingest import BUILDS_URL, ORIGIN, packet


class _Base(TestCase):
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
        return self._post_raw(json.dumps(body if body is not None else packet()), token)

    def _post_raw(self, raw, token=None):
        return self.client.post(
            BUILDS_URL,
            data=raw,
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {token or self.token}',
        )


class MalformedPacketsAre400Tests(_Base):
    """Seven live 500s. Each assertion below is "a stack trace became a sentence"."""

    def test_reused_build_id_with_a_new_key_is_409_not_a_crash(self):
        """(a) — the one that hits real users rather than attackers.

        TWO unique constraints exist, (project, idempotency_key) and (project, build_id).
        The IntegrityError branch assumed the first and re-fetched by key alone, so losing
        on the SECOND raised DoesNotExist inside the handler: a 500.
        """
        self.assertEqual(self._post(packet(idempotency_key='k1')).status_code, 202)
        resp = self._post(packet(idempotency_key='k2'))
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertIn('already used', resp.json()['detail'])
        self.assertEqual(ExtensionBuild.objects.count(), 1)

    def test_build_ids_differing_only_past_char_64_collide_cleanly(self):
        """Same constraint, reached WITHOUT a client bug: build_id is truncated to 64 on
        the way in while idempotency_key is truncated to 128, so two genuinely different
        ids that share a 64-character prefix are one row and two keys."""
        prefix = 'b' * 64
        self.assertEqual(
            self._post(packet(build_id=prefix + 'AAA', idempotency_key='k1')).status_code, 202
        )
        resp = self._post(packet(build_id=prefix + 'ZZZ', idempotency_key='k2'))
        self.assertEqual(resp.status_code, 409, resp.content)

    def test_retry_of_the_same_key_still_returns_the_original_202(self):
        """The 409 above must not have cost idempotency: the SAME key is still a retry."""
        first = self._post(packet(idempotency_key='k1'))
        second = self._post(packet(idempotency_key='k1'))
        self.assertEqual((first.status_code, second.status_code), (202, 202))
        self.assertEqual(first.json()['build_id'], second.json()['build_id'])
        self.assertEqual(ExtensionBuild.objects.count(), 1)

    def test_origin_with_a_long_path_is_accepted_and_stored_normalized(self):
        """(b) — normalize() strips the path so the origin RESOLVED fine, then the raw
        600-char string was written to a varchar(500): DataError, 500."""
        long_origin = f'{ORIGIN}/{"p" * 600}'
        resp = self._post(packet(site={'origin': long_origin}))
        self.assertEqual(resp.status_code, 202, resp.content)
        build = ExtensionBuild.objects.get()
        # The NORMALIZED spelling — the same string ProjectSiteOrigin.origin holds, so the
        # denormalization and the claim can be joined. The raw one is still in the packet.
        self.assertEqual(build.origin, ORIGIN)
        self.assertEqual(build.packet['site']['origin'], long_origin)

    def test_non_string_origin_is_400(self):
        """(c) — a dict reached ProjectSiteOrigin.normalize, which calls .strip() on it."""
        for bad in ({'x': 1}, 7, ['https://a.example.com']):
            with self.subTest(origin=bad):
                resp = self._post(packet(site={'origin': bad}))
                self.assertEqual(resp.status_code, 400, resp.content)
                self.assertIn('site.origin', resp.json()['detail'])

    def test_non_string_page_path_or_url_is_400(self):
        """(c) again, on the adjacent field — found by the review that fixed site.origin,
        left unfixed because it was not on that list, and it is the same defect rather
        than a decision. `page.path` is truncated with a slice (a dict there is
        `TypeError: unhashable type: 'slice'`) and `page.url` is adapted onto a TextField
        (a dict is a psycopg adaptation error). Both were live 500s."""
        for field in ('path', 'url'):
            for bad in ({'x': 1}, 7, ['/pricing']):
                with self.subTest(field=field, value=bad):
                    resp = self._post(packet(page={'path': '/pricing', field: bad}))
                    self.assertEqual(resp.status_code, 400, resp.content)
                    self.assertIn(f'page.{field}', resp.json()['detail'])
        self.assertEqual(ExtensionBuild.objects.count(), 0)

    def test_an_entrys_own_page_path_is_open_payload_and_may_be_anything(self):
        """The envelope's page.path is validated above; an ENTRY's is not — it is open
        payload, so it can be any JSON type. It then becomes a dict key while grouping
        routes, and an unhashable one is a 500. It must be ignored, not rejected: open
        payloads never 400, so the entry inherits the envelope's path instead."""
        resp = self._post(
            packet(
                page={'path': '/pricing'},
                entries=[{'entry_id': 'e_1', 'mode': 'pick', 'page': {'path': {'nope': 1}}}],
            )
        )
        self.assertEqual(resp.status_code, 202, resp.content)
        self.assertEqual([r['path'] for r in resp.json()['routes']], ['/pricing'])
        # Stored verbatim regardless — the packet is the corpus.
        self.assertEqual(
            ExtensionBuild.objects.get().packet['entries'][0]['page']['path'], {'nope': 1}
        )

    def test_nan_and_infinity_are_400(self):
        """(d) — json.loads accepts all three; Postgres jsonb rejects them at INSERT."""
        for bad in (float('nan'), float('inf'), float('-inf')):
            with self.subTest(value=bad):
                resp = self._post(packet(measurement=bad))
                self.assertEqual(resp.status_code, 400, resp.content)
        self.assertEqual(ExtensionBuild.objects.count(), 0)

    def test_deeply_nested_json_is_400(self):
        """(e) — 20k levels is a RecursionError inside json.loads, well under the byte cap."""
        raw = '{"schema":{"envelope":1},"deep":' + '[' * 20000 + ']' * 20000 + '}'
        resp = self._post_raw(raw)
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn('deep', resp.json()['detail'])

    def test_a_packet_at_the_depth_limit_is_still_accepted(self):
        """The bound must not reject anything a real client could send. 60 < 64."""
        nested = {'entry_id': 'e_1', 'mode': 'pick', 'intent': {}}
        node = nested['intent']
        for _ in range(55):
            node['deeper'] = {}
            node = node['deeper']
        self.assertEqual(self._post(packet(entries=[nested])).status_code, 202)

    def test_nul_in_build_id_is_400(self):
        """(f) — 'A string literal cannot contain NUL', raised by the driver."""
        resp = self._post(packet(build_id='bld_\x00_x'))
        self.assertEqual(resp.status_code, 400, resp.content)

    def test_nul_anywhere_in_the_packet_is_400(self):
        """(g) — same byte, jsonb column instead of varchar. Arrives as a legal \\u0000."""
        for body in (
            packet(entries=[{'entry_id': 'e_1', 'note': 'a\x00b'}]),
            packet(**{'we\x00ird': 1}),
            packet(site={'origin': ORIGIN, 'branch': 'ma\x00in'}),
        ):
            with self.subTest(body=list(body)[-1]):
                self.assertEqual(self._post(body).status_code, 400)
        self.assertEqual(ExtensionBuild.objects.count(), 0)


class InactiveUserTests(_Base):
    """(E) — offboarding did not stop the extension for up to the token's 90-day life."""

    def test_deactivated_users_token_is_401(self):
        self.assertEqual(self._post().status_code, 202)
        self.user.is_active = False
        self.user.save(update_fields=['is_active'])
        self.assertEqual(self._post(packet(build_id='b2', idempotency_key='k2')).status_code, 401)

    def test_deactivated_user_cannot_reach_any_extension_route(self):
        self.user.is_active = False
        self.user.save(update_fields=['is_active'])
        resp = self.client.get(
            '/api/devtools/extension/whoami/', HTTP_AUTHORIZATION=f'Bearer {self.token}'
        )
        self.assertEqual(resp.status_code, 401)


class PollTests(_Base):
    """(F) — the 202 advertised a poll URL that 404'd, because no GET route existed."""

    def _poll(self, build_id, token=None):
        return self.client.get(
            f'{BUILDS_URL}{build_id}/', HTTP_AUTHORIZATION=f'Bearer {token or self.token}'
        )

    def test_the_url_the_202_hands_out_actually_resolves(self):
        accepted = self._post()
        self.assertEqual(accepted.status_code, 202, accepted.content)
        poll_url = accepted.json()['poll']
        resp = self.client.get(poll_url, HTTP_AUTHORIZATION=f'Bearer {self.token}')
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(body['build_id'], accepted.json()['build_id'])
        self.assertEqual(body['status'], ExtensionBuild.Status.ACCEPTED)
        self.assertEqual(body['routes'], accepted.json()['routes'])

    def test_poll_needs_a_token(self):
        self._post()
        self.assertEqual(self.client.get(f'{BUILDS_URL}{packet()["build_id"]}/').status_code, 401)

    def test_another_tenants_build_is_404_not_403(self):
        other = User.objects.create(username='other')
        ws = Workspace.objects.create(name='w2', slug='w2', created_by=other)
        WorkspaceMembership.objects.create(
            workspace=ws, user=other, status=WorkspaceMembership.Status.ACTIVE
        )
        p2 = Project.objects.create(owner=other, name='p2', github_repo='o/r', workspace=ws)
        theirs = ExtensionBuild.objects.create(
            project=p2,
            build_id='bld_theirs',
            idempotency_key='k',
            origin='https://theirs.example.com',
        )
        self.assertEqual(self._poll(theirs.build_id).status_code, 404)

    def test_a_soft_deleted_projects_build_is_404(self):
        self._post()
        self.project.deleted_at = timezone.now()
        self.project.save(update_fields=['deleted_at'])
        self.assertEqual(self._poll(packet()['build_id']).status_code, 404)

    def test_the_poll_carries_the_project_so_the_extension_can_link_to_the_build(self):
        # WITHOUT IT the extension's `See the build ↗` has nowhere to go: the panel knows a
        # build id and an origin, and the app's URL is scoped by project. The 202 cannot
        # carry it either — it can, but the RUN it would pair with does not exist yet.
        self._post()
        body = self._poll(packet()['build_id']).json()
        self.assertEqual(body['project_id'], self.project.id)

    def test_a_build_with_no_workflow_run_answers_run_id_None_rather_than_omitting_it(self):
        # THE FALLBACK PATH IS A REAL ONE. With no active Pointer workflow the build runs
        # down the arc's own celery task and no WorkflowRun row is ever written. `None` is
        # the answer that says so, and the link degrades to the Workflows tab with no run
        # selected — never to a link that 404s.
        self._post()
        body = self._poll(packet()['build_id']).json()
        self.assertIn('run_id', body)
        self.assertIsNone(body['run_id'])


class EnqueueLeaseTests(_Base):
    """(G) — the finally cleared the lease unconditionally, including one it did not own."""

    def test_a_stale_reclaimers_lease_survives_the_original_workers_finally(self):
        self._post()
        build = ExtensionBuild.objects.get()
        # The original worker's lease is already gone (its own submit cleared it). Simulate
        # worker A running again while worker B reclaims the lease mid-flight: B's stamp
        # lands while A is inside the atomic block, and A's finally must not erase it.
        other_worker_stamp = timezone.now() + timezone.timedelta(seconds=1)

        def steal(*_args, **_kwargs):
            ExtensionBuild.objects.filter(pk=build.pk).update(enqueue_started_at=other_worker_stamp)

        with mock.patch('devtools.api.extension_builds.logger.info', side_effect=steal):
            _enqueue_once(build)

        build.refresh_from_db()
        self.assertEqual(build.enqueue_started_at, other_worker_stamp)

    def test_the_lease_is_cleared_when_this_worker_does_own_it(self):
        self._post()
        build = ExtensionBuild.objects.get()
        _enqueue_once(build)
        build.refresh_from_db()
        self.assertIsNone(build.enqueue_started_at)


class OriginSpellingTests(TestCase):
    """(D) — a near-miss spelling was a second claimable row, i.e. a tenant-boundary hole."""

    SPELLINGS = (
        'https://app.customer.com',
        'https://app.customer.com/',
        'https://APP.Customer.com',
        'https://app.customer.com:443',
        'https://app.customer.com.',
        'https://app.customer.com.:443/pricing?a=1#x',
    )

    def setUp(self):
        self.user = User.objects.create(username='u')
        self.project = Project.objects.create(owner=self.user, name='p', github_repo='o/r')

    def test_every_spelling_collapses_to_one_claim(self):
        for spelling in self.SPELLINGS:
            with self.subTest(spelling=spelling):
                self.assertEqual(ProjectSiteOrigin.normalize(spelling), ORIGIN)

    def test_a_squatter_cannot_claim_a_near_miss_of_a_held_domain(self):
        from django.db import IntegrityError, transaction

        ProjectSiteOrigin.objects.create(project=self.project, origin=ORIGIN)
        squatter = Project.objects.create(owner=self.user, name='p2', github_repo='o/r2')
        for spelling in self.SPELLINGS:
            with self.subTest(spelling=spelling):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    ProjectSiteOrigin.objects.create(project=squatter, origin=spelling)

    def test_a_non_default_port_is_still_a_different_origin(self):
        """The collapsing must not go too far: :8443 is genuinely another origin."""
        self.assertEqual(
            ProjectSiteOrigin.normalize('https://app.customer.com:8443'),
            'https://app.customer.com:8443',
        )
        self.assertEqual(
            ProjectSiteOrigin.normalize('http://app.customer.com:80'), 'http://app.customer.com'
        )
        self.assertEqual(
            ProjectSiteOrigin.normalize('http://app.customer.com:443'),
            'http://app.customer.com:443',
        )

    def test_an_unparseable_port_does_not_raise(self):
        """urlsplit defers port parsing, so reading .port on untrusted input threw a bare
        ValueError from inside the resolve path — a 500 on the submit route."""
        self.assertEqual(ProjectSiteOrigin.normalize('https://h:abc'), 'https://h:abc')


class TokenCapTests(_Base):
    """(H) — there is NO cap on live extension tokens, and that is deliberate.

    There was one: ten per user, refused at mint with a 409. It stopped ordinary sign-in
    mid-test, because the extension holds its token in `chrome.storage.session` and every
    reload signs the user out — eleven tokens, six never used once. Removed outright.

    This class survives the removal so the removal is pinned. A cap that creeps back would
    refuse a working install for a reason nobody chose, which is exactly how it went the
    first time.
    """

    def _mint(self, label='Chrome extension'):
        self.client.force_login(self.user)
        return self.client.post(
            '/api/devtools/extension/token/',
            data=json.dumps({'label': label}),
            content_type='application/json',
        )

    def _live(self):
        return ExtensionToken.objects.filter(
            user=self.user, revoked_at__isnull=True, expires_at__gt=timezone.now()
        )

    def test_there_is_no_cap(self):
        self.assertIsNone(MAX_ACTIVE_PER_USER)

    def test_signing_in_again_always_works_however_many_tokens_are_live(self):
        for _ in range(24):
            ExtensionToken.mint(self.user, 'Chrome extension')
        resp = self._mint()
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(self._live().count(), 26)  # 24 + the one from _Base + this one

    def test_nothing_is_revoked_behind_the_designers_back(self):
        # The removed cap had a reclaim step that revoked a token to make room. With no cap
        # there is no room to make, and a sign-in must never invalidate another browser's
        # credential as a side effect.
        rows = [ExtensionToken.mint(self.user, 'Chrome extension')[0] for _ in range(5)]
        self.assertEqual(self._mint().status_code, 201)
        for row in rows:
            row.refresh_from_db()
            self.assertIsNone(row.revoked_at)


class TokenNamesTheAccountTests(_Base):
    """The mint says WHOSE account the token acts as — and it is not the label.

    The connect page used to echo its own request body back at the extension: it POSTed
    `{'label': 'Chrome extension'}` and read `label` out of the reply as the account name,
    so the panel greeted every designer with "Signed in as Chrome extension". A label is
    cosmetic and caller-chosen; the one thing a designer must be able to check before their
    marks open a pull request is which ACCOUNT it opens under, and only the server knows
    that. A wrong name there is worse than no name.
    """

    def _mint(self, label='Chrome extension'):
        self.client.force_login(self.user)
        return self.client.post(
            '/api/devtools/extension/token/',
            data=json.dumps({'label': label}),
            content_type='application/json',
        )

    def test_the_mint_names_the_signed_in_account(self):
        self.user.email = 'designer@example.com'
        self.user.save(update_fields=['email'])
        resp = self._mint()
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.json()['account'], 'designer@example.com')

    def test_an_account_with_no_address_falls_back_to_its_username(self):
        # Signup writes username=email, but a user made by hand in admin can have no
        # address at all — and an empty greeting is the same defect wearing a blank face.
        self.assertEqual(self.user.email, '')
        self.assertEqual(self._mint().json()['account'], 'designer')

    def test_the_account_is_never_the_label_the_caller_sent(self):
        self.user.email = 'designer@example.com'
        self.user.save(update_fields=['email'])
        body = self._mint(label='Work Chrome').json()
        self.assertEqual(body['label'], 'Work Chrome')
        self.assertEqual(body['account'], 'designer@example.com')

    def test_the_listing_does_not_repeat_it(self):
        # Widening the mint is defensible — its recipient IS the account holder, proved by
        # the session that minted it. Repeating identity on every row of every listing is
        # not the same trade, and this pins that the widening stayed one field wide.
        self.client.force_login(self.user)
        rows = self.client.get('/api/devtools/extension/tokens/').json()
        self.assertNotIn('account', rows[0])


class IdleTokensStopBeingLiveTests(_Base):
    """(I) — a 90-day TTL on a credential whose real life is ONE BROWSER SESSION.

    `chrome.storage.session` is cleared when the browser exits, so every restart mints a
    token nothing retires; with no cap (H) and no revoke they only accumulated for a quarter,
    and a dev database reached 59. `last_used_at` was already on the model to answer "is this
    still in use" and nothing read it. A token untouched for IDLE_TTL is now dead, which
    retires the abandoned ones without refusing a sign-in or touching the browser beside it.
    """

    HOUR = timezone.timedelta(hours=1)

    def _age(self, row, **fields):
        ExtensionToken.objects.filter(pk=row.pk).update(**fields)
        row.refresh_from_db()

    def test_a_token_nobody_has_used_for_the_idle_window_is_dead(self):
        self._age(self.token_row, created_at=timezone.now() - IDLE_TTL - self.HOUR)
        self.assertFalse(self.token_row.is_live())
        self.assertEqual(self._post().status_code, 401)

    def test_a_token_still_in_use_survives_far_past_the_idle_window(self):
        now = timezone.now()
        self._age(self.token_row, created_at=now - timezone.timedelta(days=60), last_used_at=now)
        self.assertTrue(self.token_row.is_live())
        self.assertEqual(self._post().status_code, 202)

    def test_a_freshly_minted_token_is_live_before_it_has_ever_been_used(self):
        # Idle measured from `last_used_at` ALONE would 401 every token the instant it was
        # minted: the page hands it over and nothing calls the API until Build.
        self.assertIsNone(self.token_row.last_used_at)
        self.assertTrue(self.token_row.is_live())

    def test_the_listing_agrees_with_the_auth_path_row_for_row(self):
        # Two spellings of "live" that drift apart offer a designer a dead token to revoke.
        now, stale = timezone.now(), timezone.now() - IDLE_TTL - self.HOUR
        rows = [ExtensionToken.mint(self.user, 'x')[0] for _ in range(3)]
        self._age(rows[0], created_at=stale)
        self._age(rows[1], created_at=stale, last_used_at=now)
        self._age(rows[2], expires_at=now - self.HOUR)
        pks = {r.pk for r in ExtensionToken.objects.filter(ExtensionToken.live_q())}
        for row in rows:
            self.assertEqual(row.pk in pks, row.is_live(), row.token_prefix)
