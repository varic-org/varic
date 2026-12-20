"""What a create needs is keyed on the workspace kind, never on a field the client sends.

  * team (a Varic server): a repository, since its runs clone it; a blank one is refused;
  * personal (the desktop's backend): a folder on this computer; none is refused;
  * a create naming `execution_mode` (the retired per-project field) is unaffected by it.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_project_create_kind
"""

import os
from unittest.mock import patch

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from devtools.factories import _PRIMARY_KEY, give_github, mkproject, workspace_for
from devtools.models import Project


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
@tag('desktop')
class CreateByKindTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('em_u', 'em@t.com', 'pw')
        workspace_for(self.user)
        self.client.force_login(self.user)

    def _create(self, **extra):
        return self.client.post(
            '/api/devtools/projects/',
            data={'name': 'p', 'github_repo': 'octo/hello', **extra},
            content_type='application/json',
        )

    @override_settings(BOX_RPC_TRANSPORT='redis')
    def test_a_team_create_needs_a_repository(self):
        resp = self._create(github_repo='')
        self.assertEqual(resp.status_code, 422, resp.content)
        self.assertEqual(Project.objects.count(), 0)
        resp = self._create(execution_mode='local')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertNotIn('execution_mode', resp.json())

    @override_settings(BOX_RPC_TRANSPORT='inproc')
    def test_a_personal_create_needs_a_folder(self):
        resp = self._create()
        self.assertEqual(resp.status_code, 422, resp.content)
        self.assertIn('repo_path is required', resp.content.decode())
        self.assertEqual(Project.objects.count(), 0)

    def test_patch_repo_change_revalidates_github_credential(self):
        # The fine-grained-PAT trap (D4): a token stored against a blank repo has
        # github_valid=False forever unless the repo backfill re-runs validation.
        project = mkproject(name='p', github_repo='', owner=self.user)
        give_github(project, 'ghp_x')
        with patch('devtools.api._revalidate_credential') as reval:
            resp = self.client.patch(
                f'/api/devtools/projects/{project.id}/',
                data={'github_repo': 'octo/hello'},
                content_type='application/json',
            )
        self.assertEqual(resp.status_code, 200, resp.content)
        reval.assert_called_once()
        with patch('devtools.api._revalidate_credential') as reval:
            self.client.patch(
                f'/api/devtools/projects/{project.id}/',
                data={'name': 'renamed'},
                content_type='application/json',
            )
        reval.assert_not_called()

    def test_patch_repo_change_without_token_never_revalidates(self):
        project = mkproject(name='p', github_repo='', owner=self.user)
        with patch('devtools.api._revalidate_credential') as reval:
            resp = self.client.patch(
                f'/api/devtools/projects/{project.id}/',
                data={'github_repo': 'octo/hello'},
                content_type='application/json',
            )
        self.assertEqual(resp.status_code, 200, resp.content)
        reval.assert_not_called()
