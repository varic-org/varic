"""What a create needs is keyed on the workspace kind, never on a field the client sends.

  * team (a Varic server): a repository, since its runs clone it; a blank one is refused;
  * personal (the desktop's backend): a folder on this computer; none is refused;
  * a create naming `execution_mode` (the retired per-project field) is unaffected by it.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_project_create_kind
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from devtools.factories import _PRIMARY_KEY, repos_listed, workspace_for
from devtools.models import Project


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
@tag('desktop')
class CreateByKindTests(TestCase):
    def setUp(self):
        repos_listed(self)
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
