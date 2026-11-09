import json as _json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from agentbuilder.models import Connection

from ..credresolve import anthropic_key_for, github_token_for
from ..factories import (
    _PRIMARY_KEY,
    _anthropic_ok,
    _gh_fail,
    _gh_ok,
    give_anthropic,
    give_github,
    mkproject,
    project_connections,
)
from ..models import (
    DevToolsTicket,
    Project,
    ProjectCredential,
    RunnerToken,
)


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class CredentialApiTest(TestCase):
    """Owner-facing credential endpoints: GET status / PUT / revalidate.

    Validators are patched so the suite is hermetic and exercises both the
    success and failure branches.
    """

    def setUp(self):
        self.user_a = User.objects.create_user('cred_a', 'a@test.com', 'pwA')
        self.user_b = User.objects.create_user('cred_b', 'b@test.com', 'pwB')
        self.project_a = mkproject(
            name='A',
            github_repo='ownerA/repoA',
            owner=self.user_a,
        )
        self.project_b = mkproject(
            name='B',
            github_repo='ownerB/repoB',
            owner=self.user_b,
        )
        self.client.force_login(self.user_a)

    def _url(self, pid=None):
        return f'/api/devtools/projects/{pid or self.project_a.id}/credentials/'

    def _fresh(self):
        """Project A as the NEXT request would load it. The resolver reads connection rows
        and the reverse caches on the test's own instance, so asking through `self.project_a`
        can answer about state the endpoint has already changed."""
        return Project.objects.get(pk=self.project_a.pk)

    # ── GET status, no row ────────────────────────────────────────────────
    def test_get_status_no_row_is_200_all_false(self):
        resp = self.client.get(self._url())
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertFalse(body['github_set'])
        self.assertFalse(body['anthropic_set'])
        self.assertFalse(body['github_valid'])
        self.assertFalse(body['anthropic_valid'])
        # github_repo comes from the Project, not a credential row.
        self.assertEqual(body['github_repo'], 'ownerA/repoA')
        # No row should have been created by a read.
        self.assertFalse(ProjectCredential.objects.filter(project=self.project_a).exists())

    # ── PUT partial writes ────────────────────────────────────────────────
    @patch('devtools.api._validate_anthropic_key')
    @patch('devtools.api._validate_github_token')
    def test_put_partial_writes_do_not_clobber(self, mock_gh, mock_anth):
        mock_gh.return_value = _gh_ok()
        mock_anth.return_value = _anthropic_ok()

        # 1. The workspace holds GitHub (R617). Anthropic stays unset.
        give_github(self.project_a, 'ghp_first', validated=True)
        resp = self.client.get(self._url())
        body = resp.json()
        self.assertTrue(body['github_set'])
        self.assertFalse(body['anthropic_set'])

        self.assertEqual(github_token_for(self._fresh()), 'ghp_first')
        self.assertIsNone(anthropic_key_for(self._fresh()))

        # 2. Set only anthropic_key. github must NOT be clobbered.
        resp = self.client.put(
            self._url(),
            data={'anthropic_key': 'sk-ant-second'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertTrue(body['github_set'])
        self.assertTrue(body['anthropic_set'])

        self.assertEqual(github_token_for(self._fresh()), 'ghp_first')  # preserved
        self.assertEqual(anthropic_key_for(self._fresh()), 'sk-ant-second')

    @patch('devtools.api._validate_anthropic_key')
    @patch('devtools.api._validate_github_token')
    def test_put_blank_string_does_not_overwrite_existing(self, mock_gh, mock_anth):
        """Adversarial: a blank/whitespace github_token must not wipe a stored one."""
        mock_gh.return_value = _gh_ok()
        mock_anth.return_value = _anthropic_ok()
        give_github(self.project_a, 'ghp_keep', validated=True)
        resp = self.client.put(
            self._url(), data={'github_token': '   '}, content_type='application/json'
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(github_token_for(self._fresh()), 'ghp_keep')

    @patch('devtools.api._validate_anthropic_key')
    @patch('devtools.api._validate_github_token')
    def test_put_writes_github_repo_to_project_not_credential(self, mock_gh, mock_anth):
        mock_gh.return_value = _gh_ok()
        mock_anth.return_value = _anthropic_ok()
        resp = self.client.put(
            self._url(),
            data={'github_repo': 'newowner/newrepo'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.project_a.refresh_from_db()
        self.assertEqual(self.project_a.github_repo, 'newowner/newrepo')
        self.assertEqual(resp.json()['github_repo'], 'newowner/newrepo')

    # ── GitHub is the workspace's (R617) ─────────────────────────────────
    def test_a_github_token_on_the_project_route_is_refused_and_stores_nothing(self):
        resp = self.client.put(
            self._url(), data={'github_token': 'ghp_badscope'}, content_type='application/json'
        )
        self.assertEqual(resp.status_code, 422, resp.content)
        self.assertIsNone(github_token_for(self._fresh()))
        self.assertFalse(project_connections(self.project_a).filter(integration='github').exists())

    @patch('devtools.api._validate_anthropic_key')
    @patch('devtools.api._validate_github_token')
    def test_a_key_anthropic_was_not_reached_about_is_saved_not_rejected(self, mock_gh, mock_anth):
        """A network failure while saving is not Anthropic refusing the key. The key is
        stored and reads as not checked -- what a key nobody has asked about reads as, and
        what a run may proceed on -- with no rejection recorded. A real refusal still is."""
        from .. import api

        mock_gh.return_value = _gh_ok()
        put = lambda data: self.client.put(self._url(), data=data, content_type='application/json')  # noqa: E731
        give_github(self.project_a, 'ghp_ok', validated=True)
        mock_anth.return_value = (False, 'Anthropic rejected the API key (authentication failed).')
        body = put({'anthropic_key': 'sk-ant-dead'}).json()
        self.assertFalse(body['anthropic_valid'])
        self.assertIn('rejected', body['last_validation_error'])
        self.assertFalse(api._credentials_valid(self._fresh()))

        mock_anth.return_value = (None, 'Could not validate Anthropic key (APIConnectionError).')
        resp = put({'anthropic_key': 'sk-ant-unasked'})
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertTrue(body['anthropic_set'])
        self.assertTrue(body['anthropic_valid'])
        self.assertEqual(body['last_validation_error'], '')
        self.assertIsNone(body['anthropic_validated_at'])
        self.assertEqual(anthropic_key_for(self._fresh()), 'sk-ant-unasked')
        row = Connection.objects.get(project=self.project_a, integration='anthropic')
        self.assertNotIn('validated_at', row.public_config)
        self.assertNotIn('validation_error', row.public_config)
        self.assertTrue(api._credentials_valid(self._fresh()))

    # ── Secrets never echoed ──────────────────────────────────────────────
    @patch('devtools.api._validate_anthropic_key')
    @patch('devtools.api._validate_github_token')
    def test_secrets_never_echoed_in_any_owner_response(self, mock_gh, mock_anth):
        mock_gh.return_value = _gh_ok()
        mock_anth.return_value = _anthropic_ok()
        secret_gh = 'ghp_DO_NOT_ECHO_123'
        secret_anth = 'sk-ant-DO_NOT_ECHO_456'

        give_github(self.project_a, secret_gh, validated=True)
        put_resp = self.client.put(
            self._url(), data={'anthropic_key': secret_anth}, content_type='application/json'
        )
        get_resp = self.client.get(self._url())
        reval_resp = self.client.post(
            f'/api/devtools/projects/{self.project_a.id}/credentials/revalidate/',
            content_type='application/json',
        )
        for resp in (put_resp, get_resp, reval_resp):
            raw = resp.content.decode()
            self.assertNotIn(secret_gh, raw)
            self.assertNotIn(secret_anth, raw)
            self.assertNotIn('_enc', raw)
            self.assertNotIn('github_token_enc', raw)
            self.assertNotIn('anthropic_key_enc', raw)

    def test_project_out_has_no_secret_fields(self):
        resp = self.client.get(f'/api/devtools/projects/{self.project_a.id}/')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        for key in body.keys():
            self.assertNotIn('token', key.lower())
            self.assertNotIn('key', key.lower())
            self.assertNotIn('_enc', key.lower())

    # ── revalidate ────────────────────────────────────────────────────────
    def test_revalidate_404_when_no_row(self):
        resp = self.client.post(
            f'/api/devtools/projects/{self.project_a.id}/credentials/revalidate/',
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 404)

    @patch('devtools.api._validate_anthropic_key')
    @patch('devtools.api._validate_github_token')
    def test_revalidate_flips_invalid_to_valid(self, mock_gh, mock_anth):
        # First store with a FAILING github validator.
        mock_gh.return_value = _gh_fail()
        mock_anth.return_value = _anthropic_ok()
        give_github(self.project_a, 'ghp_x', validated=False, error='bad')
        self.client.put(
            self._url(), data={'anthropic_key': 'sk-ant-x'}, content_type='application/json'
        )
        status = self.client.get(self._url()).json()
        self.assertFalse(status['github_valid'])

        # Now the validator passes; revalidate should flip github_valid True.
        mock_gh.return_value = _gh_ok(['repo'])
        resp = self.client.post(
            f'/api/devtools/projects/{self.project_a.id}/credentials/revalidate/',
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertTrue(body['github_valid'])
        self.assertEqual(body['github_token_scopes'], ['repo'])
        self.assertEqual(body['last_validation_error'], '')

    # ── ownership ─────────────────────────────────────────────────────────
    def test_cannot_get_other_users_project_credentials(self):
        resp = self.client.get(self._url(self.project_b.id))
        self.assertEqual(resp.status_code, 404)

    def test_cannot_put_other_users_project_credentials(self):
        resp = self.client.put(
            self._url(self.project_b.id),
            data={'github_token': 'ghp_hijack'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 404)
        # No credential row should have been created for project B.
        self.assertFalse(ProjectCredential.objects.filter(project=self.project_b).exists())

    def test_unauthenticated_get_credentials_401(self):
        self.client.logout()
        resp = self.client.get(self._url())
        self.assertEqual(resp.status_code, 401)


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
@tag('desktop')
class RunnerCredentialsTest(TestCase):
    """GET /runner/credentials/ — bearer-token-auth, project derived SOLELY from
    the token, no project_id param, returns decrypted values + no-store, isolates
    projects."""

    def setUp(self):
        self.user_a = User.objects.create_user('rc_a', 'a@test.com', 'pwA')
        self.user_b = User.objects.create_user('rc_b', 'b@test.com', 'pwB')
        self.project_a = mkproject(
            name='A',
            github_repo='ownerA/repoA',
            default_branch='develop',
            owner=self.user_a,
        )
        self.project_b = mkproject(
            name='B',
            github_repo='ownerB/repoB',
            owner=self.user_b,
        )
        self.token_a = RunnerToken.objects.create(project=self.project_a).token
        self.token_b = RunnerToken.objects.create(project=self.project_b).token

    def _get(self, token):
        return self.client.get(
            '/api/devtools/runner/credentials/',
            HTTP_AUTHORIZATION=f'Bearer {token}',
        )

    def test_404_when_no_row(self):
        resp = self._get(self.token_a)
        self.assertEqual(resp.status_code, 404)

    def test_returns_decrypted_values_and_no_store(self):
        give_github(self.project_a, 'ghp_runner')
        give_anthropic(self.project_a, 'sk-ant-runner')

        resp = self._get(self.token_a)
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(body['github_token'], 'ghp_runner')
        self.assertEqual(body['anthropic_key'], 'sk-ant-runner')
        self.assertEqual(body['github_repo'], 'ownerA/repoA')
        self.assertEqual(body['default_branch'], 'develop')
        self.assertEqual(resp['Cache-Control'], 'no-store')

    def test_token_for_project_a_cannot_read_project_b(self):
        # Store distinct secrets on both projects.
        give_github(self.project_a, 'ghp_AAA')
        give_github(self.project_b, 'ghp_BBB')

        # Token A must only ever see project A's secret.
        body_a = self._get(self.token_a).json()
        self.assertEqual(body_a['github_token'], 'ghp_AAA')
        self.assertNotIn('ghp_BBB', _json.dumps(body_a))

        body_b = self._get(self.token_b).json()
        self.assertEqual(body_b['github_token'], 'ghp_BBB')

    def test_endpoint_takes_no_project_id_param(self):
        """Passing ?project_id=B must NOT redirect token A to project B's creds.
        The project is derived solely from the bearer token."""
        give_github(self.project_a, 'ghp_AAA')
        give_github(self.project_b, 'ghp_BBB')

        resp = self.client.get(
            f'/api/devtools/runner/credentials/?project_id={self.project_b.id}',
            HTTP_AUTHORIZATION=f'Bearer {self.token_a}',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['github_token'], 'ghp_AAA')  # still A

    def test_no_token_is_401(self):
        resp = self.client.get('/api/devtools/runner/credentials/')
        self.assertEqual(resp.status_code, 401)

    def test_bad_token_is_401(self):
        resp = self._get('deadbeef-not-a-real-token')
        self.assertEqual(resp.status_code, 401)


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class CredentialRunGateTest(TestCase):
    """D2 run gate — only enforced when CREDENTIAL_RUN_GATE_ENFORCED is True.
    Gates both POST /tickets/{id}/run/ and the ready->queued status PATCH."""

    def setUp(self):
        self.user = User.objects.create_user('gate', 'g@test.com', 'pw')
        self.project = mkproject(
            name='G',
            github_repo='owner/repo',
            owner=self.user,
        )
        self.client.force_login(self.user)

    def _make_ticket(self, tid='GE-001'):
        return DevToolsTicket.objects.create(
            id=tid,
            agent='',
            type='feature',
            status='ready',
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
        )

    def _run_url(self, tid):
        return f'/api/devtools/tickets/{tid}/run/?project_id={self.project.id}'

    def _patch_url(self, tid):
        return f'/api/devtools/tickets/{tid}/?project_id={self.project.id}'

    def _set_valid_creds(self):
        with (
            patch('devtools.api._validate_github_token', return_value=_gh_ok()),
            patch('devtools.api._validate_anthropic_key', return_value=_anthropic_ok()),
        ):
            give_github(self.project, 'ghp_v', validated=True)
            self.client.put(
                f'/api/devtools/projects/{self.project.id}/credentials/',
                data={'anthropic_key': 'sk-ant-v'},
                content_type='application/json',
            )

    # ── gate OFF (default) ────────────────────────────────────────────────
    @override_settings(CREDENTIAL_RUN_GATE_ENFORCED=False)
    def test_gate_off_run_allowed_without_creds(self):
        t = self._make_ticket()
        resp = self.client.post(self._run_url(t.id), content_type='application/json')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['status'], 'queued')

    # ── gate ON, no valid creds → 403 on BOTH paths ───────────────────────
    @override_settings(CREDENTIAL_RUN_GATE_ENFORCED=True)
    def test_gate_on_no_creds_blocks_run_endpoint(self):
        t = self._make_ticket()
        resp = self.client.post(self._run_url(t.id), content_type='application/json')
        self.assertEqual(resp.status_code, 403, resp.content)
        t.refresh_from_db()
        self.assertEqual(t.status, 'ready')  # unchanged

    @override_settings(CREDENTIAL_RUN_GATE_ENFORCED=True)
    def test_gate_on_no_creds_blocks_ready_to_queued_patch(self):
        t = self._make_ticket()
        resp = self.client.patch(
            self._patch_url(t.id),
            data={'current_status': 'ready', 'new_status': 'queued'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 403, resp.content)
        t.refresh_from_db()
        self.assertEqual(t.status, 'ready')

    @override_settings(CREDENTIAL_RUN_GATE_ENFORCED=True)
    def test_gate_on_partial_creds_blocks(self):
        """Only GitHub valid (no anthropic) must still block."""
        with patch('devtools.api._validate_github_token', return_value=_gh_ok()):
            self.client.put(
                f'/api/devtools/projects/{self.project.id}/credentials/',
                data={'github_token': 'ghp_v'},
                content_type='application/json',
            )
        t = self._make_ticket()
        resp = self.client.post(self._run_url(t.id), content_type='application/json')
        self.assertEqual(resp.status_code, 403, resp.content)

    # ── gate ON, both creds valid → allowed on BOTH paths ─────────────────
    @override_settings(CREDENTIAL_RUN_GATE_ENFORCED=True)
    def test_gate_on_valid_creds_allows_run_endpoint(self):
        self._set_valid_creds()
        t = self._make_ticket()
        resp = self.client.post(self._run_url(t.id), content_type='application/json')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['status'], 'queued')

    @override_settings(CREDENTIAL_RUN_GATE_ENFORCED=True)
    def test_gate_on_valid_creds_allows_ready_to_queued_patch(self):
        self._set_valid_creds()
        t = self._make_ticket('GE-002')
        resp = self.client.patch(
            self._patch_url(t.id),
            data={'current_status': 'ready', 'new_status': 'queued'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        t.refresh_from_db()
        self.assertEqual(t.status, 'queued')
