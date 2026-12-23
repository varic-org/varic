from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from agentbuilder.models import Connection

from ..credresolve import anthropic_key_for, github_token_for
from ..factories import (
    _PRIMARY_KEY,
    _anthropic_ok,
    _gh_fail,
    _gh_ok,
    give_github,
    mkproject,
    project_connections,
)
from ..models import Project, ProjectCredential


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
    @patch('devtools.code_hosts.github.repo_access')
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
    @patch('devtools.code_hosts.github.repo_access')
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

    # ── GitHub is the workspace's (R617) ─────────────────────────────────
    def test_a_github_token_on_the_project_route_is_refused_and_stores_nothing(self):
        resp = self.client.put(
            self._url(), data={'github_token': 'ghp_badscope'}, content_type='application/json'
        )
        self.assertEqual(resp.status_code, 422, resp.content)
        self.assertIsNone(github_token_for(self._fresh()))
        self.assertFalse(project_connections(self.project_a).filter(integration='github').exists())

    @patch('devtools.api._validate_anthropic_key')
    @patch('devtools.code_hosts.github.repo_access')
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
    @patch('devtools.code_hosts.github.repo_access')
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
    @patch('devtools.code_hosts.github.repo_access')
    def test_revalidate_flips_invalid_to_valid(self, mock_gh, mock_anth):
        # First store with a repository the token cannot push to.
        mock_gh.return_value = _gh_fail()
        mock_anth.return_value = _anthropic_ok()
        give_github(self.project_a, 'ghp_x')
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
