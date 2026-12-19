"""Taking back a new agent nobody worked on (R869). Run:
infra/scripts/backend_tests.sh devtools.tests.test_agents_take_back"""

import json
import threading
import time
from unittest import skipUnless

from django.contrib.auth.models import User
from django.db import connection, transaction
from django.test import TransactionTestCase, tag
from django.utils import timezone

from devtools import agents, agents_take_back
from devtools.models import Agent, AgentEvent, AgentTrigger, AgentTurn, AgentUsage
from devtools.tests.test_cloud_agents import AgentCase


@tag('desktop')
class TakeBackTests(AgentCase):
    def take_back(self, as_made=None):
        url = f'/api/agents/{self.agent["id"]}/take-back/'
        r = self.post(url, {'as_made': self.agent if as_made is None else as_made})
        self.assertEqual(r.status_code, 200, r.content)
        gone = not Agent.objects.filter(pk=self.agent['id']).exists()
        self.assertEqual(r.json(), {'deleted': gone})
        return gone

    def change(self, **fields):
        Agent.objects.filter(pk=self.agent['id']).update(**fields)

    def test_one_as_it_was_made_goes(self):
        self.change(updated_at=self.user.date_joined)
        self.assertTrue(self.take_back())

    def test_anything_on_it_keeps_it(self):
        row = Agent.objects.get(pk=self.agent['id'])
        other = Agent.objects.create(name='Router', workspace=row.workspace)
        router = {'routes': [{'agent_id': row.id, 'name': 'x'}]}
        made = {
            'a trigger': lambda: AgentTrigger.objects.create(agent=row, kind='webhook', config={}),
            'a route': lambda: AgentTrigger.objects.create(agent=other, kind='router', config=router),
            'a turn': lambda: AgentTurn.objects.create(agent=row, session=1, prompt='x'),
            'a message': lambda: AgentEvent.objects.create(agent=row, source='app', session=1),
            'spend': lambda: AgentUsage.objects.create(agent=row, session=1, ended_at=timezone.now()),
        }  # fmt: skip
        for said, make in made.items():
            with self.subTest(said):
                thing = make()
                self.assertFalse(self.take_back())
                thing.delete()
        fields = {'memory': {'MEMORY.md': 'x'}, 'memory_pending': [{'id': 1}], 'titles': {'1': 'x'},
                  'template': 'notes', 'name': 'N', 'instructions': 'I', 'tools': [], 'model': 'm',
                  'rules': [{'pattern': 'x', 'action': 'ask'}], 'approvals': 'all', 'repos': ['o/r'],
                  'sources': {'ids': [], 'change': []}, 'network': False, 'session': 1,
                  'project_id': None, 'workdir': '/x'}  # fmt: skip
        for key, value in fields.items():
            with self.subTest(key):
                was = getattr(row, key)
                self.change(**{key: value})
                if key != 'workdir':  # a project's agent works in the project
                    self.assertFalse(self.take_back())
                self.change(**{key: was})
        self.assertTrue(self.take_back())

    def test_an_as_made_with_anything_missing_keeps_it(self):
        for key in ('name', 'rules', 'session', 'workspace_id'):
            self.assertFalse(self.take_back({k: v for k, v in self.agent.items() if k != key}))
        self.assertFalse(self.take_back({}))

    def test_not_the_callers_agent_is_a_404(self):
        self.client.force_login(User.objects.create_user('stranger', 's@t.com', 'pw'))
        r = self.post(f'/api/agents/{self.agent["id"]}/take-back/', {'as_made': self.agent})
        self.assertEqual(r.status_code, 404)
        self.assertTrue(Agent.objects.filter(pk=self.agent['id']).exists())


class TakeBackRaceTests(TransactionTestCase):
    """A change already on its way in when the agent is judged is seen, never lost."""

    @skipUnless(connection.vendor == 'postgresql', 'SQLite lets one writer in at a time')
    def test_a_memory_note_landing_meanwhile_keeps_it(self):
        row = Agent.objects.create(name='New')
        made = json.loads(json.dumps(agents.agent_out(row)))
        said = []

        def judge():
            try:
                said.append(agents_take_back.take_back(row, made))
            finally:
                connection.close()

        other = threading.Thread(target=judge)
        with transaction.atomic():
            Agent.objects.select_for_update().get(pk=row.pk)
            Agent.objects.filter(pk=row.pk).update(memory={'MEMORY.md': 'x'})
            other.start()
            time.sleep(0.5)
            self.assertEqual(said, [], 'it waits for the writer')
        other.join(10)
        self.assertEqual((said, Agent.objects.filter(pk=row.pk).exists()), ([False], True))
