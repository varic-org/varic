"""One person, two workspaces: lists show the active one's rows alone, and a new session (the
app restarting) opens the one last made active.

Run:
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_active_workspace
"""

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from ..api.workspaces import create_workspace_with_owner
from ..factories import mkproject, workspace_for
from ..models import Agent, AgentTrigger, Workspace, WorkspaceMembership


@tag('desktop')
class ActiveWorkspaceScopesLists(TestCase):
    def setUp(self):
        self.me = User.objects.create_user('me', 'me@example.com', 'pw')
        self.first = workspace_for(self.me)
        self.second = Workspace.objects.create(name='Second', slug='second', created_by=self.me)
        WorkspaceMembership.objects.create(
            workspace=self.second,
            user=self.me,
            role=WorkspaceMembership.Role.OWNER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        self.p1 = mkproject(owner=self.me, name='p1', workspace=self.first)
        self.p2 = mkproject(owner=self.me, name='p2', workspace=self.second)
        a1 = Agent.objects.create(workspace=self.first, name='a1')
        a2 = Agent.objects.create(workspace=self.second, name='a2')
        for agent in (a1, a2):
            AgentTrigger.objects.create(agent=agent, kind='schedule', config={'cron': '0 9 * * *'})
        self.client.force_login(self.me)

    def activate(self, ws, client=None):
        r = (client or self.client).post(f'/api/devtools/workspaces/{ws.id}/activate/')
        self.assertEqual(r.status_code, 200)

    def listed(self, client=None):
        c = client or self.client
        projects = {p['name'] for p in c.get('/api/devtools/projects/').json()}
        agents = {a['name'] for a in c.get('/api/agents/').json()} - {'General'}
        triggers = {t['agent_name'] for t in c.get('/api/agents/triggers/').json()}
        return projects, agents, triggers

    def test_lists_show_the_active_workspace_alone(self):
        self.activate(self.second)
        self.assertEqual(self.listed(), ({'p2'}, {'a2'}, {'a2'}))
        self.activate(self.first)
        self.assertEqual(self.listed(), ({'p1'}, {'a1'}, {'a1'}))

    def test_a_new_session_opens_the_workspace_last_made_active(self):
        self.activate(self.second)
        again = self.client_class()
        again.force_login(self.me)
        active = [w['id'] for w in again.get('/api/devtools/workspaces/').json() if w['is_active']]
        self.assertEqual(active, [self.second.id])
        self.assertEqual(self.listed(again), ({'p2'}, {'a2'}, {'a2'}))


@tag('desktop')
class NoWorkspaceListsNothing(TestCase):
    def test_a_caller_in_no_workspace_sees_no_rows_not_workspace_less_ones(self):
        me = User.objects.create_user('loner', 'loner@example.com', 'pw')
        mkproject(owner=me, name='stray', workspace=None)
        Agent.objects.create(workspace=None, name='stray-agent', created_by=me)
        self.client.force_login(me)
        self.assertEqual(self.client.get('/api/devtools/projects/').json(), [])
        self.assertEqual(self.client.get('/api/agents/').json(), [])
        self.assertEqual(self.client.get('/api/agents/triggers/').json(), [])
        self.assertEqual(self.client.get('/api/agents/triggers/fires/').json(), [])


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class EveryPersonalWorkspaceHasGeneral(TestCase):
    def test_each_new_workspace_is_made_with_its_own_general_agent(self):
        me = User.objects.create_user('solo', 'solo@example.com', 'pw')
        first, _ = create_workspace_with_owner(me, 'One', 'one-ws')
        second, _ = create_workspace_with_owner(me, 'Two', 'two-ws')
        for ws in (first, second):
            self.assertEqual(
                list(Agent.objects.filter(workspace=ws).values_list('name', 'template')),
                [('General', Agent.GENERAL)],
            )

    @override_settings(BOX_RPC_TRANSPORT='redis')
    def test_a_team_workspace_on_a_server_gets_none(self):
        me = User.objects.create_user('lead', 'lead@example.com', 'pw')
        ws, _ = create_workspace_with_owner(me, 'Team', 'team-ws')
        self.assertFalse(Agent.objects.filter(workspace=ws).exists())
