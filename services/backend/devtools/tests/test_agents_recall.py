"""DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_recall"""

import os
import re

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

    def test_a_long_chat_shows_its_end_and_says_what_was_left_out(self):
        self.make(4, 'start', 'a' * 9000)
        self.make(4, 'finish', 'last words')
        out = self.search(chat=4)
        self.assertIn('last words', out)
        self.assertNotIn('Message: start', out)
        self.assertRegex(out, r'\d+ characters before this are left out.*before=\d+')

    def test_a_chat_read_with_a_query_shows_the_part_around_the_match(self):
        self.make(4, 'start', 'a' * 9000 + ' needle ' + 'b' * 9000)
        self.make(4, 'finish', 'last words')
        out = self.search(chat=4, query='needle')
        self.assertIn('needle', out)
        self.assertNotIn('last words', out)
        self.assertNotIn('Message: start', out)
        self.assertIn('characters before this are left out', out)
        self.assertIn('characters after this are left out', out)

    def test_before_pages_a_chat_back_from_its_end(self):
        self.make(4, 'start', 'a' * 100 + ' early ' + 'b' * 9000)
        self.make(4, 'finish', 'last words')
        end = self.search(chat=4)
        before = int(re.search(r'before=(\d+)', end).group(1))
        out = self.search(chat=4, before=before)
        self.assertIn('Message: start', out)
        self.assertNotIn('last words', out)

    def test_the_part_of_the_asking_chat_its_replay_left_out_always_has_a_place(self):
        self.make(9, 'deploy script, the old plan', 'seen')
        for _ in range(9):
            self.make(9, 'more', 'x' * 3000)
        self.make(9, 'deploy script again', 'replayed')
        self.asking.delete()
        self.asking = self.make(9, 'where is it?', '', status=Status.RUNNING)
        for chat in range(10, 22):
            self.make(chat, 'deploy script', 'other chat')
        out = self.search(query='deploy script')
        self.assertIn('chat 9 (this chat, the part not replayed)', out)
        self.assertIn('the old plan', out)
        self.assertNotIn('deploy script again', out)
        self.assertEqual(out.count('\nMessage: '), agents_recall.SHOWN)

    def test_an_asking_chat_replayed_whole_is_not_searched(self):
        self.make(9, 'deploy script earlier', 'seen')
        self.assertEqual(
            self.search(query='deploy script'), 'Nothing in your chats says deploy script.'
        )

    def test_a_chat_gives_one_hit_the_newest(self):
        self.make(1, 'deploy script one', 'old')
        self.make(1, 'deploy script two', 'new')
        out = self.search(query='deploy script')
        self.assertEqual(out.count('chat 1'), 1)
        self.assertIn('deploy script two', out)

    def test_scheduled_runs_rank_below_chats(self):
        self.make(1, 'deploy script', 'chat')
        self.make(2, 'deploy script', 'run', settings={'job': {'id': 5}})
        out = self.search(query='deploy script')
        self.assertLess(out.index('chat 1'), out.index('chat 2'))

    def test_no_chat_with_every_word_falls_back_to_the_best_matching_words(self):
        self.make(1, 'deploy script', 'two of three')
        self.make(2, 'deploy only', 'one of three')
        out = self.search(query='deploy script zebra')
        self.assertIn('No chat has all of these words', out)
        self.assertLess(out.index('chat 1'), out.index('chat 2'))

    def test_no_query_and_an_unknown_chat_are_errors(self):
        with self.assertRaisesRegex(ValueError, 'Give a query'):
            self.search()
        with self.assertRaisesRegex(ValueError, 'no chat 77'):
            self.search(chat=77)
        self.make(6, 'hidden', 'x', source='review')
        with self.assertRaisesRegex(ValueError, 'no chat 6'):
            self.search(chat=6)
