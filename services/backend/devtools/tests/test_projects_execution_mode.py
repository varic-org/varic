"""Create-only Project.execution_mode (the v1 extension bridge, phase A).

What this file pins:

  * creating with execution_mode='local' stores LOCAL, even with fully valid credentials,
    and is given no box — a box claiming a local project would refuse every job;
  * omitting the field stays byte-compatible: CLOUD, exactly as before;
  * hosted refuses 'local' outright: a local project lives on the desktop app
    (`test_hosted_refusals`);
  * garbage is a 400, mirroring intelligence_level;
  * execution_mode is create-only — a PATCH carrying it is silently ignored by the
    ninja Schema (unknown field), so the stored plane never moves on a field write.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_projects_execution_mode
"""

import os
from unittest.mock import patch

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from devtools.factories import (
    _PRIMARY_KEY,
    _anthropic_ok,
    _gh_ok,
    give_github,
    mkproject,
    workspace_for,
)
from devtools.models import Project


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
@tag('desktop')
class CreateExecutionModeTests(TestCase):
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

    @override_settings(BOX_RPC_TRANSPORT='inproc')  # a local project is the desktop's
    def test_local_create_with_full_valid_creds_stays_local_and_boxless(self):
        with (
            patch('devtools.api._validate_github_token', return_value=_gh_ok()),
            patch('devtools.api._validate_anthropic_key', return_value=_anthropic_ok()),
        ):
            resp = self._create(
                execution_mode='local',
                anthropic_key='sk-ant-v',
            )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['execution_mode'], 'local')
        project = Project.objects.get(id=resp.json()['id'])
        self.assertEqual(project.execution_mode, Project.ExecutionMode.LOCAL)
        self.assertIsNone(project.box_id)

    def test_default_create_is_cloud(self):
        resp = self._create()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['execution_mode'], 'cloud')
        project = Project.objects.get(id=resp.json()['id'])
        self.assertEqual(project.execution_mode, Project.ExecutionMode.CLOUD)

    @override_settings(BOX_RPC_TRANSPORT='redis')
    def test_hosted_refuses_a_local_create(self):
        resp = self._create(execution_mode='local')
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertEqual(Project.objects.count(), 0)

    def test_invalid_execution_mode_is_400(self):
        resp = self._create(execution_mode='hybrid')
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertEqual(Project.objects.count(), 0)

    @override_settings(BOX_RPC_TRANSPORT='inproc')  # a local project is the desktop's
    def test_local_create_with_blank_repo_is_ok(self):
        # Twins-always (D4): github_repo is a DEFERRED field for local projects —
        # the twin registers before the checkout has a remote. '' stored, '' served.
        resp = self._create(execution_mode='local', github_repo='')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['github_repo'], '')
        project = Project.objects.get(id=resp.json()['id'])
        self.assertEqual(project.github_repo, '')

    def test_cloud_create_with_blank_repo_is_refused(self):
        # Cloud runs clone from github_repo — a blank one is a project that can
        # never run, so the schema refuses it at create.
        resp = self._create(github_repo='')
        self.assertEqual(resp.status_code, 422, resp.content)
        self.assertEqual(Project.objects.count(), 0)

    def test_patch_repo_change_revalidates_github_credential(self):
        # The fine-grained-PAT trap (D4): a token stored against a blank repo has
        # github_valid=False forever unless the repo backfill re-runs validation.
        project = mkproject(
            name='p', github_repo='', owner=self.user, execution_mode=Project.ExecutionMode.LOCAL
        )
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
        project = mkproject(
            name='p', github_repo='', owner=self.user, execution_mode=Project.ExecutionMode.LOCAL
        )
        with patch('devtools.api._revalidate_credential') as reval:
            resp = self.client.patch(
                f'/api/devtools/projects/{project.id}/',
                data={'github_repo': 'octo/hello'},
                content_type='application/json',
            )
        self.assertEqual(resp.status_code, 200, resp.content)
        reval.assert_not_called()

    def test_patch_carrying_execution_mode_changes_nothing(self):
        project = mkproject(
            name='p',
            github_repo='octo/hello',
            owner=self.user,
            execution_mode=Project.ExecutionMode.LOCAL,
        )
        resp = self.client.patch(
            f'/api/devtools/projects/{project.id}/',
            data={'name': 'renamed', 'execution_mode': 'cloud'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        project.refresh_from_db()
        self.assertEqual(project.name, 'renamed')
        self.assertEqual(project.execution_mode, Project.ExecutionMode.LOCAL)
