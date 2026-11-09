"""PUT /workspaces/{id}/ai-keys/ with {keys: {...}}: the create wizard's keys in ONE write that
lands whole or not at all (R616) -- one PUT per key raced on the WorkspaceCredential row and a
refusal left some keys on the workspace and the rest on the project.

Run: bash infra/scripts/backend_tests.sh devtools.tests.test_workspace_keys_2
"""

import httpx
from django.contrib.auth.models import User
from django.test import Client, TestCase, tag

from .. import workspace_keys
from ..credresolve import resolved_keys
from ..factories import workspace_for
from ..models import WorkspaceCredential


def _vendor(refuses=()):
    def fetch(login):
        if login.provider in refuses:
            raise httpx.HTTPStatusError('no', request=None, response=httpx.Response(401))
        return []

    from unittest import mock

    return mock.patch.object(workspace_keys.agent_models, 'fetch', side_effect=fetch)


@tag('desktop')
class SeveralKeysInOneWriteTest(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user('owner', 'o@t.com', 'pw')
        self.ws = workspace_for(self.owner)
        self.url = f'/api/devtools/workspaces/{self.ws.id}/ai-keys/'
        self.client = Client()
        self.client.force_login(self.owner)

    def _put(self, keys):
        return self.client.put(self.url, data={'keys': keys}, content_type='application/json')

    def _held(self):
        return {p: k for p, (k, _) in resolved_keys(None, workspace=self.ws).items()}

    def test_every_key_lands_in_one_write(self):
        with _vendor():
            r = self._put({'openai': 'sk-oai', 'google': 'g-key', 'anthropic': 'sk-ant'})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            {k['provider'] for k in r.json()['keys']}, {'openai', 'google', 'anthropic'}
        )
        self.assertEqual(
            WorkspaceCredential.objects.get(workspace=self.ws).extra_provider_keys,
            {'openai': 'sk-oai', 'google': 'g-key'},
        )

    def test_one_refusal_lands_none_and_names_the_vendor(self):
        with _vendor(refuses={'google'}):
            r = self._put({'openai': 'sk-oai', 'anthropic': 'sk-ant', 'google': 'bad'})
        self.assertEqual(r.status_code, 400)
        self.assertIn('refused that key', r.json()['detail'])
        self.assertEqual(self._held(), {})

    def test_an_empty_or_malformed_body_is_refused(self):
        self.assertEqual(self._put({}).status_code, 400)
        self.assertEqual(self._put(['openai']).status_code, 400)

    def test_no_vendor_check_runs_inside_the_write_transaction(self):
        """A check inside `atomic()` held the desktop's SQLite write lock across each vendor
        round-trip (up to 15 s apiece), stalling every other writer past its busy timeout."""
        from unittest import mock

        from django.db import connection

        outside = len(connection.atomic_blocks)  # TestCase's own blocks
        depths = []

        def fetch(login):
            depths.append(len(connection.atomic_blocks))
            return []

        with mock.patch.object(workspace_keys.agent_models, 'fetch', side_effect=fetch):
            r = self._put({'openai': 'sk-oai', 'anthropic': 'sk-ant', 'google': 'g'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(depths, [outside] * 3)
