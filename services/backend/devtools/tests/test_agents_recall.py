"""DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_recall"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from devtools import agents_recall
from devtools.models import Agent, AgentTurn
from devtools.tests.test_cloud_agents import AgentCase

Status = AgentTurn.Status


class RecallTests(AgentCase):
    def setUp(self):
        super().setUp()
        self.row = Agent.objects.get(pk=self.agent['id'])
        self.asking = self.make(9, 'where is the deploy script?', '', status=Status.RUNNING)

    def make(self, session, prompt, answer, status=Status.DONE, **fields):
        return AgentTurn.objects.create(agent=self.row, session=session, prompt=prompt,
                                        final_text=answer, status=status, **fields)  # fmt: skip

    def search(self, **args):
        return agents_recall.tool(self.asking, 'search_chats', args)

    def test_a_query_finds_turns_holding_all_its_words_newest_first(self):
        self.make(1, 'How do I deploy staging?', 'Run the deploy script.')
        self.make(2, 'Deploy prod', 'Use the pipeline, not the script.')
        self.make(3, 'Deploy only', 'Nothing about it.')
        out = self.search(query='deploy script')
        self.assertLess(out.index('chat 2'), out.index('chat 1'))
        self.assertNotIn('chat 3', out)
        self.assertIn('Message: Deploy prod\nYou answered: Use the pipeline', out)

    def test_review_turns_and_the_asking_turn_are_left_out(self):
        self.make(1, 'deploy script notes', 'ok', source='review', origin='Memory review')
        self.make(2, 'deploy script running', '', status=Status.RUNNING)
        self.make(3, 'deploy script', 'seen')
        self.asking.final_text = 'deploy script'
        self.asking.status = Status.DONE
        self.asking.save()
        out = self.search(query='deploy script')
        self.assertIn('chat 3', out)
        for gone in ('chat 1', 'chat 2', 'chat 9'):
            self.assertNotIn(gone, out)

    def test_a_query_that_matches_nothing_says_so(self):
        self.assertEqual(self.search(query='zebra'), 'Nothing in your chats says zebra.')

    def test_a_chat_is_read_in_order(self):
        self.make(4, 'first', 'one')
        self.make(4, 'second', 'two')
        self.make(5, 'other chat', 'x')
        out = self.search(chat=4)
        self.assertLess(out.index('Message: first'), out.index('Message: second'))
        self.assertIn('You answered: two', out)
        self.assertNotIn('other chat', out)

    def test_a_long_chat_keeps_its_end(self):
        self.make(4, 'start', 'a' * 9000)
        self.make(4, 'finish', 'last words')
        out = self.search(chat=4)
        self.assertTrue(out.endswith('(the start is cut: this is its end)'))
        self.assertIn('last words', out)
        self.assertNotIn('Message: start', out)

    def test_no_query_and_an_unknown_chat_are_errors(self):
        with self.assertRaisesRegex(ValueError, 'Give a query'):
            self.search()
        with self.assertRaisesRegex(ValueError, 'no chat 77'):
            self.search(chat=77)
        self.make(6, 'hidden', 'x', source='review')
        with self.assertRaisesRegex(ValueError, 'no chat 6'):
            self.search(chat=6)
