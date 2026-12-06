"""Agents live in the workspace: the project is optional, the name is unique within the
workspace (any case), "Runs on" is one of its boxes, and deleting a project asks what happens
to its agents.

    infra/scripts/backend_tests.sh devtools.tests.test_workspace_agents
"""

from importlib import import_module

from django.contrib.auth.models import User
from django.test import TestCase, tag
from django.utils import timezone

from ..factories import mint_host, mkproject, workspace_for
from ..models import Agent, AgentTurn, HostWork, WorkspaceCredential, WorkspaceMembership

renames = import_module('devtools.migrations.0168_agent_workspace_names').renames


def _box(ws, name):
    host, bearer = mint_host(
        ws, name=name, work_kinds=['setup', 'agents'], last_seen_at=timezone.now()
    )
    host.bearer = bearer
    return host


class Case(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ws-agents', 'w@t.com', 'pw')
        self.ws = workspace_for(self.user)
        self.client.force_login(self.user)

    def post(self, url, body):
        return self.client.post(url, data=body, content_type='application/json')

    def patch(self, url, body):
        return self.client.patch(url, data=body, content_type='application/json')

    def create(self, **body):
        return self.post('/api/agents/', {'name': 'Helper', **body})


@tag('desktop')
class ProjectlessAgentTests(Case):
    def test_an_agent_needs_no_project_and_lands_in_the_active_workspace(self):
        r = self.create()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()['project_id'], r.json()['workspace_id']), (None, self.ws.id))
        self.assertEqual(Agent.objects.get().workspace_id, self.ws.id)

    def test_members_of_its_workspace_see_it_and_no_one_else_does(self):
        agent = self.create().json()
        mate = User.objects.create_user('mate', 'm@t.com', 'pw')
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=mate,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        stranger = User.objects.create_user('stranger', 's@t.com', 'pw')
        workspace_for(stranger)
        self.client.force_login(mate)
        self.assertEqual([a['id'] for a in self.client.get('/api/agents/').json()], [agent['id']])
        self.client.force_login(stranger)
        self.assertEqual(self.client.get('/api/agents/').json(), [])
        self.assertEqual(self.client.get(f'/api/agents/{agent["id"]}/').status_code, 404)

    def test_the_list_narrows_to_one_workspace(self):
        self.create()
        other = workspace_for(User.objects.create_user('o', 'o@t.com', 'pw'))
        WorkspaceMembership.objects.create(
            workspace=other, user=self.user, status=WorkspaceMembership.Status.ACTIVE
        )
        self.create(name='There', workspace_id=other.id)
        names = [a['name'] for a in self.client.get(f'/api/agents/?workspace_id={other.id}').json()]
        self.assertEqual(names, ['There'])

    def test_a_workspace_the_person_is_not_in_is_refused(self):
        other = workspace_for(User.objects.create_user('o', 'o@t.com', 'pw'))
        self.assertEqual(self.create(workspace_id=other.id).status_code, 403)

    def test_an_agent_with_no_project_never_gets_a_worktree(self):
        agent = self.create(worktree=True).json()
        self.assertFalse(agent['worktree'])
        self.assertFalse(
            self.patch(f'/api/agents/{agent["id"]}/', {'worktree': True}).json()['worktree']
        )

    def test_an_agent_can_still_work_on_a_project(self):
        project = mkproject(name='P', owner=self.user, execution_mode='cloud')
        r = self.create(project_id=project.id, worktree=True)
        self.assertEqual(
            (r.json()['project_id'], r.json()['workspace_id']), (project.id, self.ws.id)
        )
        self.assertTrue(r.json()['worktree'])


@tag('desktop')
class UniqueNameTests(Case):
    def test_the_same_name_in_any_case_is_refused_in_one_workspace(self):
        self.create(name='Helper')
        project = mkproject(name='P', owner=self.user, execution_mode='cloud')
        for body in ({'name': 'helper'}, {'name': ' HELPER ', 'project_id': project.id}):
            r = self.create(**body)
            self.assertEqual(r.status_code, 400, r.content)
            self.assertIn('already has an agent named', r.json()['detail'])

    def test_a_rename_onto_a_taken_name_is_refused(self):
        self.create(name='One')
        two = self.create(name='Two').json()
        r = self.patch(f'/api/agents/{two["id"]}/', {'name': 'one'})
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(self.patch(f'/api/agents/{two["id"]}/', {'name': 'Two'}).status_code, 200)

    def test_another_workspace_may_use_the_name(self):
        self.create(name='Helper')
        other = User.objects.create_user('o', 'o@t.com', 'pw')
        workspace_for(other)
        self.client.force_login(other)
        self.assertEqual(self.create(name='Helper').status_code, 200)

    def test_the_upgrade_renames_the_later_duplicates(self):
        rows = [(1, 7, 'Bot'), (2, 7, 'bot'), (3, 8, 'Bot'), (4, 7, 'Bot (2)'), (5, 7, 'BOT')]
        self.assertEqual(renames(rows), {2: 'bot (3)', 5: 'BOT (4)'})
        self.assertEqual(renames([(1, 7, 'x' * 200), (2, 7, 'X' * 200)]), {2: 'X' * 196 + ' (2)'})


@tag('desktop')
class RunsOnTests(Case):
    def setUp(self):
        super().setUp()
        self.a, self.b = _box(self.ws, 'a'), _box(self.ws, 'b')
        self.ws.default_box = self.a
        self.ws.save(update_fields=['default_box'])
        WorkspaceCredential.objects.create(
            workspace=self.ws, extra_provider_keys={'openrouter': 'sk-or-ws'}
        )

    def test_runs_on_must_be_a_box_of_its_workspace(self):
        foreign = _box(workspace_for(User.objects.create_user('o', 'o@t.com', 'pw')), 'x')
        r = self.create(box_id=foreign.id)
        self.assertEqual(r.status_code, 400, r.content)
        r = self.create(box_id=self.b.id)
        self.assertEqual(r.json()['box_id'], self.b.id)

    def test_an_agent_in_a_project_runs_on_the_projects_box(self):
        project = mkproject(name='P', owner=self.user, execution_mode='cloud')
        self.assertEqual(self.create(project_id=project.id, box_id=self.b.id).status_code, 400)

    def test_changing_runs_on_moves_its_queued_work(self):
        agent = self.create(provider='openrouter', model='acme/m').json()
        r = self.post(f'/api/agents/{agent["id"]}/turns/', {'prompt': 'hi'})
        self.assertEqual(r.status_code, 200, r.content)
        work = AgentTurn.objects.get(pk=r.json()['turn_id']).work
        self.assertEqual(work.pinned_to_id, self.a.id)
        self.assertEqual(
            self.patch(f'/api/agents/{agent["id"]}/', {'box_id': self.b.id}).status_code, 200
        )
        work.refresh_from_db()
        self.assertEqual(work.pinned_to_id, self.b.id)
        self.patch(f'/api/agents/{agent["id"]}/', {'box_id': None})
        work.refresh_from_db()
        self.assertEqual(work.pinned_to_id, self.a.id)

    def test_running_work_stays_where_it_is(self):
        agent = self.create(provider='openrouter', model='acme/m').json()
        r = self.post(f'/api/agents/{agent["id"]}/turns/', {'prompt': 'hi'})
        work = AgentTurn.objects.get(pk=r.json()['turn_id']).work
        HostWork.objects.filter(pk=work.pk).update(state=HostWork.State.RUNNING, host=self.a)
        self.patch(f'/api/agents/{agent["id"]}/', {'box_id': self.b.id})
        work.refresh_from_db()
        self.assertEqual(work.pinned_to_id, self.a.id)


@tag('desktop')
class DeleteProjectTests(Case):
    def setUp(self):
        super().setUp()
        self.project = mkproject(name='P', owner=self.user, execution_mode='cloud')
        self.agent = self.create(name='Kept', project_id=self.project.id).json()
        self.url = f'/api/devtools/projects/{self.project.id}/'

    def test_without_a_choice_it_refuses_and_names_the_agents(self):
        r = self.client.delete(self.url)
        self.assertEqual(r.status_code, 409, r.content)
        self.assertEqual(r.json()['agents'], [{'id': self.agent['id'], 'name': 'Kept'}])
        self.assertIn('Kept', r.json()['detail'])
        self.project.refresh_from_db()
        self.assertIsNone(self.project.deleted_at)

    def test_detach_keeps_the_agents_with_no_project(self):
        self.assertEqual(self.client.delete(self.url + '?agents=detach').status_code, 204)
        agent = Agent.objects.get(pk=self.agent['id'])
        self.assertEqual((agent.project_id, agent.workspace_id), (None, self.ws.id))
        self.assertEqual([a['id'] for a in self.client.get('/api/agents/').json()], [agent.id])

    def test_a_running_turn_refuses_either_choice(self):
        AgentTurn.objects.create(
            agent_id=self.agent['id'], session=1, prompt='hi', status=AgentTurn.Status.RUNNING
        )
        for choice in ('delete', 'detach'):
            r = self.client.delete(self.url + f'?agents={choice}')
            self.assertEqual(r.status_code, 409, (choice, r.content))
            self.assertIn('Stop the running turn', r.json()['detail'])
        self.project.refresh_from_db()
        self.assertIsNone(self.project.deleted_at)
        self.assertTrue(Agent.objects.filter(pk=self.agent['id']).exists())

    def test_delete_takes_the_agents_with_it(self):
        self.assertEqual(self.client.delete(self.url + '?agents=delete').status_code, 204)
        self.assertFalse(Agent.objects.exists())

    def test_a_project_with_no_agents_needs_no_choice(self):
        Agent.objects.all().delete()
        self.assertEqual(self.client.delete(self.url).status_code, 204)

    def test_an_unknown_choice_is_refused(self):
        self.assertEqual(self.client.delete(self.url + '?agents=maybe').status_code, 409)
        self.assertTrue(Agent.objects.filter(project=self.project).exists())

    def test_the_project_list_names_its_agents_so_delete_asks_once(self):
        rows = {p['id']: p for p in self.client.get('/api/devtools/projects/').json()}
        self.assertEqual(rows[self.project.id]['agents'], ['Kept'])
        Agent.objects.all().delete()
        rows = {p['id']: p for p in self.client.get('/api/devtools/projects/').json()}
        self.assertEqual(rows[self.project.id]['agents'], [])
