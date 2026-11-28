"""DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_review"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from devtools import agents, agents_review
from devtools.models import Agent, AgentTurn
from devtools.tests.test_cloud_agents import AgentCase, _bearer

Status = AgentTurn.Status


class ReviewTests(AgentCase):
    def setUp(self):
        super().setUp()
        self.set(tools=['read', 'write'], session=2)  # chats 1 and 2 are the ones made below

    def set(self, **fields):
        Agent.objects.filter(pk=self.agent['id']).update(**fields)

    def finish_turns(self, count, session=1, **fields):
        agent = Agent.objects.get(pk=self.agent['id'])
        for i in range(count - 1):
            AgentTurn.objects.create(agent=agent, session=session, prompt=f'q{i}',
                                     final_text=f'a{i}', status=Status.DONE, **fields)  # fmt: skip
        last = AgentTurn.objects.create(agent=agent, session=session, prompt='last',
                                        status=Status.RUNNING, **fields)  # fmt: skip
        with self.captureOnCommitCallbacks(execute=True):
            agents.settle(last, Status.DONE, 'a-last')

    def reviews(self):
        return AgentTurn.objects.filter(origin='Memory review')

    def test_the_tenth_finished_turn_starts_one_review_of_those_turns(self):
        self.finish_turns(9)
        self.assertFalse(self.reviews().exists())
        self.set(tools=['read', 'write', 'bash'])
        self.finish_turns(10, session=2)
        review = self.reviews().get()
        self.assertEqual(review.source, 'review')
        self.assertEqual(review.settings['tools'], ['read'])
        self.assertEqual((review.settings['review'], review.settings['approvals']), (True, 'all'))
        for text in ('Message: q0', 'You answered: a8', 'Message: last', 'You answered: a-last'):
            self.assertIn(text, review.prompt)
        self.assertNotEqual(review.session, 2)

    def finish_with_calls(self, count, session=1, name='bash'):
        agent = Agent.objects.get(pk=self.agent['id'])
        turn = AgentTurn.objects.create(agent=agent, session=session, prompt='work',
                                        status=Status.RUNNING)  # fmt: skip
        for seq in range(count):
            turn.steps.create(seq=seq, kind='tool_call', name=name, payload={'id': str(seq)})
        with self.captureOnCommitCallbacks(execute=True):
            agents.settle(turn, Status.DONE, 'done')

    def test_a_short_tool_heavy_chat_is_reviewed_once_per_span_of_calls(self):
        self.finish_with_calls(agents_review.REVIEW_STEPS - 1)
        self.assertFalse(self.reviews().exists())
        self.finish_with_calls(1)
        self.assertEqual(self.reviews().count(), 1)
        self.finish_with_calls(1)
        self.assertEqual(self.reviews().count(), 1)
        self.finish_with_calls(agents_review.REVIEW_STEPS)
        self.assertEqual(self.reviews().count(), 2)

    def test_a_chat_that_already_saved_to_memory_or_skills_is_not_reviewed(self):
        self.finish_with_calls(agents_review.REVIEW_STEPS - 1)
        self.finish_with_calls(1, name='mcp__varic__memory')
        self.assertFalse(self.reviews().exists())
        self.finish_with_calls(agents_review.REVIEW_STEPS)
        self.assertEqual(self.reviews().count(), 1)

    def test_the_review_prompt_holds_the_grounding_rules(self):
        self.finish_turns(10)
        prompt = self.reviews().get().prompt
        for rule in (
            'grounded in this chat',
            'never infer a person',
            'one-off request',
            'never save a setup failure',
            'correction',
            'patch the skill that was used',
        ):
            self.assertIn(rule, prompt.lower())

    def test_the_review_sees_the_tool_calls_of_each_turn_and_which_failed(self):
        agent = Agent.objects.get(pk=self.agent['id'])
        turn = AgentTurn.objects.create(agent=agent, session=1, prompt='q', status=Status.DONE)
        self.assertEqual(agents_review._did(turn), '')
        for seq, (kind, name, payload) in enumerate(
            [
                ('tool_call', 'bash', {'id': 'a', 'args': {'command': 'ls'}}),
                ('tool_result', 'bash', {'id': 'a', 'error': True}),
                ('tool_call', 'read', {'id': 'b', 'args': {'path': 'x.md'}}),
                ('tool_result', 'read', {'id': 'b', 'error': False}),
            ]
        ):
            turn.steps.create(seq=seq, kind=kind, name=name, payload=payload)
        self.assertEqual(agents_review._did(turn), 'Your tool calls:\n'
                         '- bash {"command": "ls"} (failed)\n- read {"path": "x.md"}\n')  # fmt: skip
        for _ in range(9):
            AgentTurn.objects.create(agent=agent, session=2, prompt='q', status=Status.DONE)
        AgentTurn.objects.filter(session=2).first().steps.create(
            seq=0, kind='tool_call', name='grep', payload={'id': 'c', 'args': {'pattern': 'x'}}
        )
        self.finish_turns(1, session=2)
        self.assertIn(
            'Your tool calls:\n- grep {"pattern": "x"}\nYou answered:', self.reviews().get().prompt
        )

    def test_these_turns_are_never_reviewed(self):
        self.finish_turns(10, session=1, settings={'job': {'id': 1, 'report_to': 99}})
        self.finish_turns(10, session=2, origin='proactive')
        self.finish_turns(10, session=3, source='review')
        self.assertFalse(self.reviews().exists())

    def test_an_agent_without_a_sandbox_or_write_tools_is_reviewed_too(self):
        self.set(sandbox=False, tools=['read', 'grep'])
        self.finish_turns(10)
        self.assertEqual(self.reviews().get().settings['tools'], ['read', 'grep'])

    def test_settling_a_review_deletes_its_chat(self):
        self.finish_turns(10)
        review = self.reviews().get()
        review.status = Status.RUNNING
        review.save(update_fields=['status'])
        agents.settle(review, Status.DONE, 'Nothing to save.')
        self.assertFalse(AgentTurn.objects.filter(session=review.session).exists())

    def test_a_review_runs_fresh_with_no_slack_or_varic_tools_but_memory(self):
        self.finish_turns(10)
        work_id = self.claim()
        spec = self.client.get(
            f'/api/devtools/host/work/{work_id}/agent/', **_bearer(self.box)
        ).json()
        self.assertTrue(spec['fresh'])
        self.assertEqual(spec['varic_tools'], ['memory'])
        self.assertTrue(spec['agent']['review'])
        self.assertIn('tools in this turn: memory, skill.', spec['agent']['instructions'])
        self.assertNotIn('In Slack you are', spec['agent']['instructions'])
