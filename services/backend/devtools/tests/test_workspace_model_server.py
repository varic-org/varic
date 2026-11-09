"""The workspace's own model server acts for the workspace AI Chat as a project's acts for its
chat: its word on tools, its measured window, and its models in the picker -- members only.

    infra/scripts/backend_tests.sh devtools.tests.test_workspace_model_server
"""

from django.contrib.auth.models import User
from django.test import Client, TestCase, tag

from .. import chat_vendor_rounds
from ..factories import workspace_for
from ..model_catalog_gen import ENDPOINT_PREFIX, ENDPOINT_PROVIDER
from ..models import WorkspaceCredential

SERVER = 'https://gpu.acme.example/v1'


@tag('desktop')
class WorkspaceModelServerTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ws-server', 'w@t.com', 'pw')
        self.ws = workspace_for(self.user)
        cred = WorkspaceCredential.objects.create(workspace=self.ws)
        cred.endpoint = {
            'base_url': SERVER,
            'auth_token': 'sk-ws',
            'models': ['qwen-7b'],
            'tool_support': 'no-tools',
            'compat': {'models': {'qwen-7b': {'window': 32768}}},
        }
        cred.save()

    def test_a_no_tools_workspace_server_withdraws_the_tools(self):
        self.assertTrue(chat_vendor_rounds.can_tool(None, ENDPOINT_PROVIDER, model=''))
        self.assertFalse(
            chat_vendor_rounds.can_tool(None, ENDPOINT_PROVIDER, workspace=self.ws, model='')
        )

    def test_the_window_is_the_workspace_servers(self):
        model = f'{ENDPOINT_PREFIX}qwen-7b'
        self.assertIsNone(chat_vendor_rounds.vendor_window(None, model))
        self.assertEqual(chat_vendor_rounds.vendor_window(None, model, workspace=self.ws), 32768)

    def _picker(self, client, **params):
        resp = client.get('/api/devtools/harnesses/', params)
        self.assertEqual(resp.status_code, 200, resp.content)
        return [m['id'] for m in resp.json()['models'] if m['provider'] == ENDPOINT_PROVIDER]

    def test_the_picker_lists_the_workspace_servers_models_to_its_members_alone(self):
        member = Client()
        member.force_login(self.user)
        self.assertEqual(self._picker(member), [])
        self.assertEqual(
            self._picker(member, workspace_id=self.ws.id), [f'{ENDPOINT_PREFIX}qwen-7b']
        )
        stranger = Client()
        stranger.force_login(User.objects.create_user('s', 's@t.com', 'pw'))
        self.assertEqual(self._picker(stranger, workspace_id=self.ws.id), [])
