"""Migrations devtools 0225 + agentbuilder 0035: every saved choice of Opus 5.5 or Sonnet 5.5
moves to 5.6, and nothing else does.

    infra/scripts/backend_tests.sh devtools.tests.test_0225_claude_5_6
"""

from importlib import import_module

from django.apps import apps
from django.contrib.auth.models import User
from django.test import TestCase, tag

from agentbuilder.models import WorkflowDefinition
from devtools.models import Agent, AgentTrigger, DevToolsConversation, Project, Workspace

devtools = import_module('devtools.migrations.0225_claude_5_6')
steps = import_module('agentbuilder.migrations.0035_steps_on_claude_5_6')

OPUS, SONNET = 'claude-opus-5-5', 'claude-sonnet-5-5'


@tag('desktop')
class SavedChoicesMove(TestCase):
    def test_each_saved_choice_moves_and_others_stay(self):
        user = User.objects.create_user('own', 'own@t.com', 'pw')
        ws = Workspace.objects.create(name='W', model=SONNET)
        moved = Project.objects.create(
            name='A', owner=user, workspace=ws, model=OPUS, decision_model=f'llm:anthropic/{SONNET}'
        )
        other = Project.objects.create(
            name='B', owner=user, workspace=ws, model='gpt-6.2-sol', decision_model='gpt-6-luna'
        )
        chat = DevToolsConversation.objects.create(owner=user, workspace=ws, model=OPUS)
        agent = Agent.objects.create(name='R', workspace=ws, provider='anthropic', model=SONNET)
        trigger = AgentTrigger.objects.create(agent=agent, config={'model': OPUS, 'routes': [1]})
        flow = WorkflowDefinition.objects.create(
            name='F',
            owner=user,
            project=moved,
            nodes=[
                {'id': 'a', 'type': 'agent', 'config': {'cfg': {'model': SONNET}}},
                {'id': 'b', 'type': 'agent', 'config': {'cfg': {'model': 'tier:cheap'}}},
            ],
        )

        devtools.forward(apps, None)
        steps.forwards(apps, None)

        for row in (ws, moved, other, chat, agent, trigger, flow):
            row.refresh_from_db()
        self.assertEqual((ws.model, moved.model), ('claude-sonnet-5-6', 'claude-opus-5-6'))
        self.assertEqual(moved.decision_model, 'llm:anthropic/claude-sonnet-5-6')
        self.assertEqual((other.model, other.decision_model), ('gpt-6.2-sol', 'gpt-6-luna'))
        self.assertEqual((chat.model, agent.model), ('claude-opus-5-6', 'claude-sonnet-5-6'))
        self.assertEqual(trigger.config, {'model': 'claude-opus-5-6', 'routes': [1]})
        self.assertEqual(
            [n['config']['cfg']['model'] for n in flow.nodes], ['claude-sonnet-5-6', 'tier:cheap']
        )
