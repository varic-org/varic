"""An agent with no project on the desktop profile: its workspace has a "This computer" box
before any local project exists, the box agent the app starts is minted for it, and the turn
runs here, in the agent's scratch folder, on the workspace's credential.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_projectless_local
"""

import os
import tempfile
from unittest import skipUnless

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, tag
from django.utils import timezone

from .. import agents, agents_box, agents_inbox, execution, workspace_keys
from ..factories import workspace_for
from ..models import Agent, HostWork, WorkerHost

APP_TOKEN = getattr(settings, 'VARIC_HOST_TOKEN', '')
TOKEN = 'sk-ant-oat-FAKE-not-a-real-token'


@tag('desktop')
@skipUnless(APP_TOKEN, 'desktop profile only: hosted has no VARIC_HOST_TOKEN')
class ProjectlessHereTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.ws = workspace_for(self.user)
        self.agent = Agent.objects.create(
            workspace=self.ws, name='Solo', provider='anthropic', model='m'
        )

    def mint(self):
        r = self.client.post(
            '/api/devtools/host/local-box/',
            {},
            'application/json',
            HTTP_X_VARIC_HOST_TOKEN=APP_TOKEN,
        )
        self.assertEqual(r.status_code, 200, r.content)
        return {row['box_id']: row['token'] for row in r.json()}

    def test_the_app_starts_a_box_agent_for_a_workspace_with_no_project(self):
        tokens = self.mint()
        here = WorkerHost.objects.get(workspace=self.ws, this_computer=True)
        self.assertEqual(list(tokens), [here.id])
        self.assertIn('agents', WorkerHost.objects.get(pk=here.pk).work_kinds)
        self.assertEqual(self.mint().keys(), tokens.keys())  # one per workspace, not one per ask

    def test_the_turn_runs_here_in_its_scratch_folder_on_the_workspace_subscription(self):
        if not settings.MODEL_ACCESS_SUBSCRIPTION_STORE:
            self.skipTest('no subscription store here')
        workspace_keys.save(self.user, self.ws, workspace_keys.SUBSCRIPTION, TOKEN)
        bearer = self.mint()[execution.of_agent(self.agent).box.id]
        WorkerHost.objects.filter(this_computer=True).update(last_seen_at=timezone.now())
        work = agents_inbox.post(agents_inbox.Source.APP, agent=Agent.objects.get(pk=self.agent.pk),
                                 text='hi').turn.work  # fmt: skip
        self.assertEqual((work.project_id, work.pinned_to.this_computer), (None, True))
        r = self.client.get('/api/devtools/host/next-work/?kinds=agents&protocol=2&caps=projectless',
                            HTTP_AUTHORIZATION=f'Bearer {bearer}')  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        spec = agents_box.spec(HostWork.objects.get(pk=r.json()['work_id']))
        self.assertEqual((spec['folder'], spec['project_id']), ('', None))
        self.assertEqual(spec['login'], {'provider': 'anthropic', 'oauth': TOKEN})

    def test_it_works_in_the_folder_the_person_picked(self):
        with tempfile.TemporaryDirectory() as picked:
            agents.update(self.agent, {'workdir': picked})
            agent = Agent.objects.get(pk=self.agent.pk)
            self.assertEqual(execution.folder(execution.of_agent(agent)), os.path.realpath(picked))
            self.assertEqual(agents.agent_out(agent)['workdir'], os.path.realpath(picked))
        agents.update(agent, {'name': 'Solo again', 'workdir': agent.workdir})
        self.assertEqual(Agent.objects.get(pk=agent.pk).name, 'Solo again')
        with self.assertRaisesMessage(ValueError, 'There is no folder at'):
            agents.update(agent, {'workdir': picked + '-other'})
        agents.update(agent, {'workdir': ''})
        self.assertEqual(execution.folder(execution.of_agent(agent)), '')
