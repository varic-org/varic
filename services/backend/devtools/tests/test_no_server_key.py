"""The server's own environment never pays for a user (owner, 2026-10-19: "My key should not be
used from any user").

A vendor key in the backend's, worker's or runner's process environment is never spent: a
project or workspace with no key of its own is refused by name, and the variables are gone from
the process once settings load, so no SDK or CLI child can pick them up either.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_no_server_key
"""

import os
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from ninja.errors import HttpError

from agentbuilder import run_builder
from config import settings_common

from .. import api, chat_workspace
from ..api import credential_source
from ..factories import mkproject, workspace_for

ENV = {name: f'sk-server-{name}' for name in settings_common.VENDOR_KEY_ENV}


@override_settings(BOX_RPC_TRANSPORT='redis')
class TheServersKeyIsNeverSpent(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('nk', 'nk@t.com', 'pw')
        self.project = mkproject(
            owner=self.user, name='P', github_repo='o/r', execution_mode='cloud'
        )
        env = mock.patch.dict(os.environ, ENV)
        env.start()
        self.addCleanup(env.stop)

    def test_every_vendor_key_variable_is_listed(self):
        self.assertTrue(
            {'ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'GEMINI_API_KEY', 'GOOGLE_API_KEY'}
            <= set(settings_common.VENDOR_KEY_ENV)
        )

    def test_a_project_with_no_key_is_refused_by_name(self):
        with self.assertRaises(HttpError) as caught:
            api._resolve_anthropic_key(self.project)
        self.assertEqual(caught.exception.status_code, 400)
        self.assertIn('No Anthropic API key', str(caught.exception))

    def test_a_workflow_run_has_no_key(self):
        self.assertIsNone(run_builder._anthropic_key(self.project))

    def test_the_workspace_chat_is_refused_by_name(self):
        with self.assertRaisesMessage(HttpError, 'No Anthropic API key'):
            chat_workspace.claude_key(workspace_for(self.user))

    def test_no_refusal_names_a_shared_key(self):
        self.assertEqual(credential_source.anthropic_source(self.project), '')

    def test_the_credentials_status_claims_no_platform_key(self):
        self.client.force_login(self.user)
        body = self.client.get(f'/api/devtools/projects/{self.project.id}/credentials/').json()
        self.assertNotIn('platform_anthropic', body)
        self.assertFalse(body['anthropic_set'])
