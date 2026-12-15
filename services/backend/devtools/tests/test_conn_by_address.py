"""Add MCP server: the body the dialog sends is accepted, on the plane that runs on this computer.

Run via preflight's backend gate:
    infra/scripts/backend_tests.sh devtools.tests.test_conn_by_address
"""

import json

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from ..factories import mkproject

CONNECTIONS = '/api/agent/workflow/connections/'


class AddMcpServerBody(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('addr_user', 'addr@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.client.force_login(self.user)

    def _post(self, url, secrets=None, scope=None):
        # byte for byte what `writeByAddress` sends: scopeParams + http + byAddressConfig
        return self.client.post(
            CONNECTIONS,
            data=json.dumps(
                {
                    **(scope or {'project_id': self.project.id}),
                    'integration': 'http',
                    'name': 'local mcp',
                    'public_config': {'transport': 'http', 'url': url},
                    'secrets': secrets or {},
                }
            ),
            content_type='application/json',
        )

    @override_settings(BOX_RPC_TRANSPORT='inproc')
    def test_localhost_address_saves_on_this_computer(self):
        r = self._post('http://localhost:8791/mcp')
        self.assertEqual(r.status_code, 200, r.content)

    def test_localhost_address_is_refused_with_a_sentence_in_the_cloud(self):
        r = self._post('http://localhost:8791/mcp')
        self.assertEqual(r.status_code, 422, r.content)
        # R797: loopback is this server's own address, never reached whatever the scheme.
        self.assertIn('never connects there', r.json()['detail'])

    @override_settings(BOX_RPC_TRANSPORT='inproc')
    def test_workspace_integrations_page_saves_localhost_too(self):
        ws = self.project.workspace
        r = self._post('http://localhost:8791/mcp', scope={'workspace_id': ws.id})
        self.assertEqual(r.status_code, 200, r.content)
