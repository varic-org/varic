"""Which server a model runs on. Every connected server, in the order it is tried (the
project's own, then its workspace's: `servers_for`), and ONE rule picks the one a model runs on
(`pick_server`).

    infra/scripts/backend_tests.sh devtools.tests.test_server_routing
"""

from django.contrib.auth.models import User
from django.test import TestCase

from ..credresolve import pick_server, servers_for
from ..factories import mkproject, workspace_for
from ..models import DevToolsHarness, ProjectCredential, WorkspaceCredential

TEAM_KEY = 'team-server-key-0123456789'
OWN_KEY = 'own-server-key-0123456789'
READY = {'v': 2, 'models': {'llama3': {'verdict': 'ready'}}}


class ServerOrderTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('m', 'm@example.com', 'pw')
        self.ws = workspace_for(self.user)
        row = WorkspaceCredential.of(self.ws, create=True)
        row.endpoint = {
            'base_url': 'https://team.example',
            'auth_token': TEAM_KEY,
            'models': ['llama3'],
            'checks': READY,
        }
        row.save()
        self.project = mkproject(name='P', owner=self.user)
        cred, _ = ProjectCredential.objects.get_or_create(project=self.project)
        # Its own server lists the model too, untested: the workspace's is where it passed.
        cred.endpoint = {
            'base_url': 'https://own.example',
            'auth_token': OWN_KEY,
            'models': ['llama3'],
        }
        cred.save()
        self.project.harness = DevToolsHarness.objects.create(
            id='zz-l',
            name='L',
            owner=self.user,
            worker_model='endpoint/llama3',
            review_model='endpoint/llama3',
        )
        self.project.save()
        self.project.refresh_from_db()  # fmt: skip

    def test_every_server_in_the_order_it_is_tried_and_one_rule_picks(self):
        listed = servers_for(self.project)
        self.assertEqual([(s['base_url'], whose) for s, whose in listed],
                         [('https://own.example', 'project'), ('https://team.example', 'workspace')])  # fmt: skip
        self.assertEqual(
            pick_server([s for s, _ in listed], 'endpoint/llama3')['base_url'],
            'https://team.example',
        )
