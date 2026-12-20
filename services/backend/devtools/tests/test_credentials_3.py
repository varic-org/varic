from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from credentials_core import VALIDATED_AT, VALIDATION_ERROR

from ..credresolve import anthropic_key_for, github_token_for, preferred_rows
from ..credresolve.write import rung_for
from ..factories import workspace_for
from ..models import Project, ProjectCredential


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='redis')
class CreateProjectCredentialTest(TestCase):
    """M0: create_project validates stored credentials AFTER commit, reusing
    _revalidate_credential. Contract: validation only FLAGS status — it must
    NEVER block or fail project creation, and the secret is always persisted.

    Validators are patched so the suite is hermetic (no real GitHub/Anthropic
    HTTP). These tests mirror the established store-but-flag contract that
    put_credentials already guarantees (test_d1_store_but_flag_on_github_failure).
    """

    def setUp(self):
        self.user = User.objects.create_user('cp_user', 'cp@test.com', 'pw123456')
        workspace_for(self.user)
        self.client.force_login(self.user)

    def _create(self, name='Proj', repo='owner/repo', github_token=None, anthropic_key=None):
        body = {'name': name, 'github_repo': repo}
        if github_token is not None:
            body['github_token'] = github_token
        if anthropic_key is not None:
            body['anthropic_key'] = anthropic_key
        return self.client.post(
            '/api/devtools/projects/',
            data=body,
            content_type='application/json',
        )

    def _stamp(self, project_id, integration='github'):
        """The validation record for the credential that ACTS. It lives on the connection
        now (Step 6b), not in a `ProjectCredential` column: a gate reading "is set" off one
        record and "was validated" off another is the two-store defect wearing a different
        hat."""
        own, workspace = rung_for(Project.objects.get(pk=project_id), integration, None)
        rows = preferred_rows(own, integration, workspace)
        return rows[0].public_config if rows else {}

    @patch('devtools.api._validate_anthropic_key')
    def test_bad_key_still_creates_project_and_flags_invalid(self, mock_anth):
        """BLOCKER-class contract: a bad key must NOT block creation. Project is returned (200)
        and the credential is marked invalid on its own record."""
        mock_anth.return_value = (False, 'Anthropic rejected the API key.')

        resp = self._create(anthropic_key='sk-ant-bad')
        self.assertEqual(resp.status_code, 200, resp.content)
        project_id = resp.json()['id']
        self.assertEqual(anthropic_key_for(Project.objects.get(pk=project_id)), 'sk-ant-bad')
        self.assertIsNone(self._stamp(project_id, 'anthropic')[VALIDATED_AT])
        self.assertIn('rejected', self._stamp(project_id, 'anthropic')[VALIDATION_ERROR])

    def test_a_github_token_on_create_is_refused(self):
        """GitHub is the workspace's (R617): connected in Integrations, never by a project."""
        resp = self._create(github_token='ghp_token')
        self.assertEqual(resp.status_code, 422, resp.content)
        self.assertFalse(Project.objects.filter(name='Proj').exists())

    @patch('devtools.api._validate_anthropic_key')
    def test_validation_exception_never_blocks_creation(self, mock_anth):
        """Network down / validator throws: create_project must still return 200
        and persist the secret. The bare except in create_project guards this."""
        mock_anth.side_effect = RuntimeError('network exploded')

        resp = self._create(anthropic_key='sk-ant-token')
        self.assertEqual(resp.status_code, 200, resp.content)
        project_id = resp.json()['id']
        self.assertEqual(anthropic_key_for(Project.objects.get(pk=project_id)), 'sk-ant-token')
        # Validation never completed, so nothing stamped the row: silence, not a failure.
        self.assertNotIn(VALIDATED_AT, self._stamp(project_id, 'anthropic'))

    @patch('devtools.api._validate_anthropic_key')
    @patch('devtools.api._validate_github_token')
    def test_no_credentials_skips_validation_and_creates_no_row(self, mock_gh, mock_anth):
        """No secrets provided -> cred stays None -> no validation, no row."""
        resp = self._create()
        self.assertEqual(resp.status_code, 200, resp.content)
        project_id = resp.json()['id']
        self.assertFalse(ProjectCredential.objects.filter(project_id=project_id).exists())
        mock_gh.assert_not_called()
        mock_anth.assert_not_called()

    @patch('devtools.api._validate_anthropic_key')
    @patch('devtools.api._validate_github_token')
    def test_a_whitespace_only_token_writes_nothing_at_all(self, mock_gh, mock_anth):
        """EDGE: `github_token='   '` is truthy, so a writer that only checked truthiness
        would mint a connection holding whitespace — an identity that authenticates nothing
        and that every surface would then report as connected. `.strip()` is what stops it,
        and nothing at all is written."""
        resp = self._create(github_token='   ')
        self.assertEqual(resp.status_code, 200, resp.content)
        project_id = resp.json()['id']
        project = Project.objects.get(pk=project_id)
        self.assertEqual(preferred_rows(None, 'github', project.workspace), [])
        self.assertIsNone(github_token_for(project))
        self.assertIsNone(anthropic_key_for(project))
        self.assertFalse(ProjectCredential.objects.filter(project_id=project_id).exists())
        # validators never invoked (nothing to validate)
        mock_gh.assert_not_called()
        mock_anth.assert_not_called()
