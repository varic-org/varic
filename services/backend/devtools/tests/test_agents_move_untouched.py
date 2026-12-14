"""Works on stays a choice until the agent is used: a new agent nothing has run or started yet
may move to another project (or none) of its workspace, one that runs where it runs; its worker,
model and sources start over there. After a turn or a trigger, where it works is fixed.

    infra/scripts/backend_tests.sh devtools.tests.test_agents_move_untouched
"""

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from ..agents import FIXED_PROJECT
from ..factories import mkproject, workspace_for
from ..models import Agent, AgentTrigger, AgentTurn


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class MoveUntouchedTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('mover', 'm@t.com', 'pw')
        self.ws = workspace_for(self.user)
        self.client.force_login(self.user)
        self.here = mkproject(name='Here', owner=self.user, execution_mode='local')
        r = self.client.post('/api/agents/', data={'name': 'Helper', 'model': 'm1', 'provider': 'anthropic',
                             'sources': {'ids': [], 'change': []}}, content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        self.agent = r.json()

    def move(self, project_id):
        return self.client.patch(f'/api/agents/{self.agent["id"]}/', data={'project_id': project_id},
                                 content_type='application/json')  # fmt: skip

    def test_an_untouched_agent_moves_and_starts_over_there(self):
        r = self.move(self.here.id)
        self.assertEqual(r.status_code, 200, r.content)
        out = r.json()
        self.assertEqual((out['project_id'], out['provider'], out['model']), (self.here.id, '', ''))
        self.assertEqual(out['sources'], {'ids': None, 'change': []})
        self.assertEqual(Agent.objects.get().box_id, None)
        self.assertEqual(self.move(None).json()['project_id'], None, 'back to no project')

    def test_after_a_turn_it_is_fixed(self):
        AgentTurn.objects.create(agent_id=self.agent['id'], session=1, prompt='hi')
        r = self.move(self.here.id)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(r.json()['detail'], FIXED_PROJECT)
        self.assertIsNone(Agent.objects.get().project_id)

    def test_after_a_trigger_it_is_fixed(self):
        AgentTrigger.objects.create(
            agent_id=self.agent['id'], kind='schedule', config={'every': 60}
        )
        self.assertEqual(self.move(self.here.id).status_code, 400)
        self.assertIsNone(Agent.objects.get().project_id)

    def test_the_project_must_be_its_workspaces_and_run_where_it_runs(self):
        cloud = mkproject(name='Cloud', owner=self.user, execution_mode='cloud')
        r = self.move(cloud.id)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('runs here', r.json()['detail'])
        stranger = User.objects.create_user('s', 's@t.com', 'pw')
        theirs = mkproject(
            name='Theirs', owner=stranger, workspace=workspace_for(stranger), execution_mode='local'
        )
        self.assertEqual(self.move(theirs.id).status_code, 404)
        self.assertEqual(self.move('1').status_code, 400)
        self.assertIsNone(Agent.objects.get().project_id)

    def test_unchanged_project_saves_the_rest_as_before(self):
        r = self.client.patch(f'/api/agents/{self.agent["id"]}/', data={'project_id': None, 'model': 'm2'},
                              content_type='application/json')  # fmt: skip
        self.assertEqual((r.status_code, r.json()['model']), (200, 'm2'))

    def test_a_failing_rest_of_the_update_rolls_the_move_back(self):
        r = self.client.patch(f'/api/agents/{self.agent["id"]}/', data={'project_id': self.here.id, 'name': ''},
                              content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 400, r.content)
        agent = Agent.objects.get()
        self.assertEqual((agent.project_id, agent.model, agent.provider), (None, 'm1', 'anthropic'))
