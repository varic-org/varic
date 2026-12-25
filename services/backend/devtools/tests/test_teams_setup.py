"""Connecting Teams: once per Cloud workspace, checked with Microsoft, the bad field named; one
tenant per workspace and a tenant in one workspace; refused on a personal workspace; Waiting
for Teams until Teams really reaches the server.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_teams_setup
"""

from unittest import mock

from django.db import IntegrityError, transaction

from devtools import teams_client, teams_setup, teams_status
from devtools.factories import workspace_for
from devtools.tests.test_cloud_agents import AgentCase
from devtools.tests.test_teams_auth import APP, TENANT, TeamsCase, message

OTHER_TENANT = '44444444-4444-4444-4444-444444444444'
GUID_SECRET = '55555555-5555-5555-5555-555555555555'


class TeamsConnectTests(AgentCase):
    def setUp(self):
        super().setUp()
        self.got = []
        p = mock.patch('devtools.teams_client.token',
                       side_effect=lambda *a, **k: self.got.append(a) or 'tok')  # fmt: skip
        self.token = p.start()
        self.addCleanup(p.stop)
        cloud = mock.patch('devtools.local_box.on_this_computer', return_value=False)
        cloud.start()  # a server Microsoft reaches, whichever profile runs the test
        self.addCleanup(cloud.stop)

    def connect(self, app_id=APP, tenant_id=TENANT, secret='v4lue~secret', workspace=None):
        ws = workspace or self.project.workspace
        return self.client.put(f'/api/agents/teams/?workspace_id={ws.id}',
                               data={'app_id': app_id, 'tenant_id': tenant_id, 'secret': secret},
                               content_type='application/json')  # fmt: skip

    def refused_by_microsoft(self, code, secret='v4lue~secret'):
        self.token.side_effect = teams_client.TeamsError(f'AADSTS{code}: no', code=code)
        r = self.connect(secret=secret)
        self.assertEqual(r.status_code, 400, r.content)
        return r.json()

    def test_a_bot_microsoft_gives_a_token_for_is_saved_and_waits_for_teams(self):
        r = self.connect()
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(
            (body['connected'], body['listening'], body['waiting']), (True, False, True)
        )
        self.assertEqual(body['reason'], teams_status.WAITING)
        self.assertTrue(body['endpoint'].endswith('/api/agents/teams/messages/'))
        self.assertEqual(self.got, [(TENANT, APP, 'v4lue~secret')])

    def test_each_refusal_names_the_field_to_fix(self):
        self.assertEqual(self.refused_by_microsoft('7000215')['code'], 'secret')
        said = self.refused_by_microsoft('7000215', secret=GUID_SECRET)
        self.assertEqual(said['detail'], teams_setup.SECRET_ID)
        self.assertEqual(self.refused_by_microsoft('7000222')['code'], 'secret')
        self.assertEqual(self.refused_by_microsoft('700016')['code'], 'app_id')
        self.assertEqual(self.refused_by_microsoft('90002')['code'], 'tenant_id')

    def test_a_multi_tenant_or_malformed_id_is_refused_before_microsoft_is_asked(self):
        self.assertEqual(self.connect(tenant_id='common').json()['code'], 'tenant_id')
        self.assertEqual(self.connect(app_id='my-bot').json()['code'], 'app_id')
        self.assertEqual(self.got, [])

    def test_a_personal_workspace_is_refused_with_the_reason(self):
        with mock.patch('devtools.local_box.on_this_computer', return_value=True):
            r = self.connect()
            status = self.client.get('/api/agents/teams/').json()
        self.assertEqual(r.json(), {'detail': teams_setup.PERSONAL, 'code': 'workspace',
                                    'microsoft': ''})  # fmt: skip
        self.assertEqual((status['available'], status['unavailable_reason']),
                         (False, teams_setup.PERSONAL))  # fmt: skip

    def test_a_tenant_connected_in_another_workspace_is_refused(self):
        from django.contrib.auth.models import User

        other = workspace_for(User.objects.create_user('teams-other', 'o@t.com', 'pw'))
        from agentbuilder.models import Connection

        Connection.objects.create(owner=self.user, workspace=other, integration='teams',
                                  name='Teams', public_config={'tenant_id': TENANT})  # fmt: skip
        self.assertEqual(self.connect().json()['code'], 'taken')

    def test_a_workspace_holds_one_tenant(self):
        self.connect()
        self.assertEqual(self.connect(tenant_id=OTHER_TENANT).json()['code'], 'other_tenant')
        from agentbuilder.models import Connection

        with self.assertRaises(IntegrityError), transaction.atomic():
            Connection.objects.create(owner=self.user, workspace=self.project.workspace,
                                      integration='teams', name='Second')  # fmt: skip

    def test_a_blank_secret_keeps_the_saved_one_and_all_blank_disconnects(self):
        self.connect()
        self.assertEqual(self.connect(secret='').status_code, 200)
        self.assertEqual(self.got[-1][2], 'v4lue~secret')
        r = self.connect(app_id='', tenant_id='', secret='')
        self.assertFalse(r.json()['connected'])

    def test_the_generic_integrations_save_is_held_to_the_same_rules(self):
        body = {'integration': 'teams', 'name': 'Teams', 'workspace_id': self.project.workspace_id,
                'public_config': {'tenant_id': 'common', 'app_id': APP},
                'secrets': {'client_secret': 'x'}}  # fmt: skip
        r = self.post('/api/agent/workflow/connections/', body)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('single-tenant', r.json()['detail'])
        with mock.patch('devtools.local_box.on_this_computer', return_value=True):
            body['public_config']['tenant_id'] = TENANT
            r = self.post('/api/agent/workflow/connections/', body)
        self.assertEqual(r.json()['detail'], teams_setup.PERSONAL)


class TeamsListeningTests(TeamsCase):
    def test_it_is_listening_once_teams_has_reached_the_server(self):
        url = f'/api/agents/teams/?workspace_id={self.project.workspace_id}'
        self.assertEqual(self.client.get(url).json()['reason'], teams_status.WAITING)
        self.deliver(message(mention=False, text='hello'))
        body = self.client.get(url).json()
        self.assertEqual((body['listening'], body['reason']), (True, ''))
