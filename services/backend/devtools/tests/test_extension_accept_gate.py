"""The accept gate's repo check (twins-always, D4).

A SEPARATE FILE from test_extension_ingest.py for a mechanical reason its siblings
share: both accept-path suites (`test_extension_ingest`, `test_extension_hardening`)
sit at the 500-line ratchet ceiling, so the accept-gate's own checks get their own
topic file going forward.

What it pins: a repo-less twin (twins-always registers before the checkout has a
remote) CAN hold a GitHub token, so the credential gate alone would 202 the build —
and the run then silently produces no PR, because delivery has no repository to
open one on. The accept gate refuses honestly, with the remedy in the copy.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_accept_gate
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
    ExtensionBuild,
    ExtensionToken,
    Project,
    ProjectSiteOrigin,
    Workspace,
    WorkspaceMembership,
)
from devtools.tests.extension_builder_case import setUpModule  # noqa: F401
from devtools.tests.test_extension_ingest import BUILDS_URL, ORIGIN, packet


class ExtensionAcceptGateTests(TestCase):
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

    def _post(self):
        return self.client.post(
            BUILDS_URL,
            data=json.dumps(packet()),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )

    def test_blank_repo_is_rejected_at_accept(self):
        self.project.github_repo = ''
        self.project.save(update_fields=['github_repo'])
        resp = self._post()
        self.assertEqual(resp.status_code, 403, resp.content)
        self.assertIn('repository', resp.json()['detail'])
        self.assertIn('origin', resp.json()['detail'])  # the remedy names the fix
        self.assertEqual(ExtensionBuild.objects.count(), 0)

    def test_repo_with_credential_is_still_accepted(self):
        resp = self._post()
        self.assertEqual(resp.status_code, 202, resp.content)
        self.assertEqual(ExtensionBuild.objects.count(), 1)
