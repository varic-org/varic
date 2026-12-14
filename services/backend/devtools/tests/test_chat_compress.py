"""A chat's history sized for the model picked this turn (`chat_compress`).

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_chat_compress
"""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from .. import chat_compress
from ..api import core_chat
from ..factories import mkproject
from ..models import DevToolsConversation, DevToolsMessage

#: 4,000 characters: about 1,000 of the units a window is counted in.
BIG = 'x' * 4_000


class _Chat(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('compress-u', 'c@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user)
        self.conv = DevToolsConversation.objects.create(
            owner=self.user, project=self.project, workspace=self.project.workspace
        )
        self.at = timezone.now() - timedelta(days=1)
        self.asked = []

        def summarise(project, system, prompt, model='', workspace=None):
            self.asked.append(prompt)
            return f'- summary {len(self.asked)}'

        fake = patch.object(core_chat, '_summarise', side_effect=summarise)
        fake.start()
        self.addCleanup(fake.stop)

    def say(self, role, content):
        self.at += timedelta(seconds=1)
        return DevToolsMessage.objects.create(
            conversation=self.conv, role=role, content=content, timestamp=self.at
        )

    def exchanges(self, n, size=BIG):
        for i in range(n):
            self.say('user', f'q{i} {size}')
            self.say('assistant', f'a{i} {size}')

    def send(self, window, **kw):
        sent = chat_compress.build(self.conv, window, **kw)
        self.conv.refresh_from_db()
        return sent


class Compresses(_Chat):
    def test_under_the_allowance_everything_goes_word_for_word(self):
        self.exchanges(3)
        self.say('user', 'next')
        sent = self.send(200_000)
        self.assertEqual(len(sent), 7)
        self.assertEqual(self.asked, [])

    def test_the_newest_part_is_kept_by_size_and_starts_with_a_question(self):
        # 32k window: allowance 16,000, newest 3,200 kept -> the last exchange and the question.
        self.exchanges(20)
        self.say('user', 'next')
        sent = self.send(32_000)
        self.assertEqual(sent[0]['content'], chat_compress.SUMMARY_LEAD + '- summary 1')
        self.assertEqual([m['content'][:3] for m in sent[2:]], ['q19', 'a19', 'nex'])
        self.assertEqual(self.conv.compact_summary, '- summary 1')
        self.assertEqual(self.conv.compaction_log[-1]['window'], 32_000)

    def test_over_the_threshold_even_the_last_exchange_folds_leaving_the_question(self):
        self.exchanges(5, size='y' * 40_000)
        self.say('user', 'next')
        sent = self.send(32_000)
        self.assertEqual([m['content'] for m in sent[2:]], ['next'])

    def test_a_smaller_model_picked_mid_chat_is_sent_a_summary(self):
        self.exchanges(10)
        self.say('user', 'next')
        self.assertEqual(len(self.send(200_000)), 21)
        sent = self.send(32_000)
        self.assertIn('[Summary', sent[0]['content'])
        self.assertEqual(len(self.asked), 1)

    def test_a_later_fold_continues_from_the_stored_summary(self):
        self.exchanges(20)
        self.say('user', 'next')
        self.send(32_000)
        self.exchanges(20)
        self.say('user', 'again')
        self.send(32_000)
        self.assertIn('Existing summary:\n- summary 1', self.asked[-1])
        self.assertEqual(len(self.conv.compaction_log), 2)


class Restores(_Chat):
    def test_a_bigger_model_gets_the_whole_history_back(self):
        self.exchanges(20)
        self.say('user', 'next')
        self.send(32_000)
        sent = self.send(200_000)
        self.assertEqual(len(sent), 41)
        self.assertNotIn('[Summary', sent[0]['content'])
        self.assertEqual(self.conv.compact_summary, '- summary 1')  # kept, never deleted

    def test_only_once_it_fills_under_eighty_percent_of_the_allowance(self):
        # ~40,000 of history: a 64k window allows 48,000, 80% of it is 38,400.
        self.exchanges(20)
        self.say('user', 'next')
        self.send(32_000)
        sent = self.send(64_000)
        self.assertIn('[Summary', sent[0]['content'])
        self.assertTrue(chat_compress.Plan(self.conv, 64_000).compressed)
        self.assertFalse(chat_compress.Plan(self.conv, 200_000).compressed)

    def test_a_summary_asked_for_on_this_model_stays(self):
        self.exchanges(10)
        self.say('user', 'next')
        self.assertNotIn('[Summary', self.send(64_000)[0]['content'])
        self.send(64_000, force=True)
        self.assertIn('[Summary', self.send(64_000)[0]['content'])


class SummaryInPieces(_Chat):
    def test_a_tiny_summarising_model_is_asked_in_pieces_folded_into_one(self):
        self.exchanges(20)
        self.say('user', 'next')
        with patch.object(chat_compress, 'summary_window', return_value=4_096):
            self.send(32_000)
        self.assertGreater(len(self.asked), 5)
        for prompt in self.asked:
            self.assertLess(len(prompt) // 4, 2_048)
        self.assertIn('Existing summary:\n- summary 1', self.asked[1])
        self.assertEqual(self.conv.compact_summary, f'- summary {len(self.asked)}')

    def test_a_failed_summary_sends_the_full_history(self):
        self.exchanges(20)
        self.say('user', 'next')
        core_chat._summarise.side_effect = RuntimeError('down')
        with self.assertLogs('varic.devtools', level='ERROR'):
            sent = self.send(48_000)
        self.assertEqual(len(sent), 41)
        self.assertEqual(self.conv.compact_summary, '')

    def test_a_summary_that_fails_once_is_asked_again(self):
        self.exchanges(20)
        self.say('user', 'next')
        core_chat._summarise.side_effect = [RuntimeError('busy'), '- summary after a retry']
        with self.assertLogs('varic.devtools', level='WARNING'):
            sent = self.send(32_000)
        self.assertEqual(sent[0]['content'], chat_compress.SUMMARY_LEAD + '- summary after a retry')

    def test_a_failed_summary_that_cannot_fit_is_refused_in_plain_words(self):
        self.exchanges(20)
        self.say('user', 'next')
        core_chat._summarise.side_effect = RuntimeError('down')
        with (
            self.assertLogs('varic.devtools', level='ERROR'),
            self.assertRaises(chat_compress.Overflow) as refused,
        ):
            self.send(32_000)
        self.assertEqual(str(refused.exception), chat_compress.NOT_SUMMARISED)
        self.assertEqual(core_chat._summarise.call_count, 2, 'asked once more before refusing')


class KeptRolesAreLabelled(_Chat):
    def test_a_system_row_after_a_summary_is_the_assistants_labelled_and_merged(self):
        self.exchanges(20)
        self.say('system', 'ticket created')
        self.say('user', 'next')
        sent = self.send(32_000)
        self.assertEqual({m['role'] for m in sent}, {'user', 'assistant'})
        self.assertEqual(sent[-2]['content'], f'a19 {BIG}\n\n**[System]** ticket created')
        roles = [m['role'] for m in sent]
        self.assertTrue(all(a != b for a, b in zip(roles, roles[1:], strict=False)))


class WholePrompt(_Chat):
    def test_the_instructions_and_tools_count_toward_the_threshold(self):
        # 64k: threshold 48,000. ~20,000 of history fits alone, not beside 30,000 of tools.
        self.exchanges(10)
        self.say('user', 'next')
        self.assertNotIn('[Summary', self.send(64_000)[0]['content'])
        self.assertIn('[Summary', self.send(64_000, overhead=30_000)[0]['content'])

    def test_keep_zero_folds_everything_but_the_waiting_question(self):
        self.exchanges(3)
        self.say('user', 'next')
        sent = self.send(200_000, force=True, keep=0)
        self.assertEqual([m['content'] for m in sent[1:]], [chat_compress.SUMMARY_ACK, 'next'])


class SaysWhatIsTooBig(_Chat):
    def plan(self, overhead=0):
        return chat_compress.Plan(self.conv, 8_192, overhead)

    def test_instructions_and_tools_bigger_than_the_room(self):
        self.say('user', 'hi')
        self.assertEqual(
            chat_compress.refusal(self.plan(overhead=5_000)), chat_compress.NO_ROOM_FOR_INSTRUCTIONS
        )

    def test_a_first_message_too_long_on_its_own(self):
        self.say('user', 'y' * 40_000)
        self.assertEqual(chat_compress.refusal(self.plan()), chat_compress.MESSAGE_TOO_LONG)

    def test_a_long_conversation(self):
        self.exchanges(3)
        self.say('user', 'next')
        self.assertEqual(chat_compress.refusal(self.plan()), chat_compress.TOO_LONG)
        for sentence in (chat_compress.NO_ROOM_FOR_INSTRUCTIONS, chat_compress.MESSAGE_TOO_LONG):
            self.assertNotIn('token', sentence.lower())
            self.assertNotIn('even summarised', sentence)


class AfterARestore(_Chat):
    def test_a_restored_history_can_be_compressed_without_asking_again(self):
        self.exchanges(20)
        self.say('user', 'next')
        self.send(32_000)
        self.assertTrue(chat_compress.Plan(self.conv, 200_000).restored)
        self.assertTrue(chat_compress.Plan(self.conv, 200_000).can_compress)
        sent = self.send(200_000, force=True)
        self.assertIn('[Summary', sent[0]['content'])
        self.assertEqual(len(self.asked), 1)  # the stored summary, not a new one
        self.assertIn('[Summary', self.send(200_000)[0]['content'])


class TwoFoldsRacing(_Chat):
    def test_the_slower_fold_neither_loses_an_entry_nor_moves_the_point_back(self):
        self.exchanges(20)
        self.say('user', 'next')
        stale = DevToolsConversation.objects.get(pk=self.conv.pk)
        self.send(32_000)
        through = self.conv.compact_through_id
        sent = chat_compress.build(stale, 32_000, force=True, keep=0)
        self.conv.refresh_from_db()
        self.assertEqual(self.conv.compact_through_id, through)
        self.assertEqual(len(self.conv.compaction_log), 1)
        self.assertIn('- summary 1', sent[0]['content'])


class TinyWindow(_Chat):
    """An 8k model: its compression point is 4,096, ~2,000 of it instructions and tools."""

    WINDOW, OVERHEAD = 8_192, 2_000

    def turn(self, question, overhead=OVERHEAD):
        self.say('user', question)
        sent = self.send(self.WINDOW, overhead=overhead)
        self.say('assistant', 'r' * 400)
        return sent

    def test_short_turns_are_not_summarised_every_send(self):
        for i in range(12):
            self.turn(f'q{i} ' + 'z' * 400)
        log = self.conv.compaction_log or []
        self.assertIn(len(log), (1, 2))
        self.assertEqual(len(self.asked), len(log))
        self.assertEqual(len({e['through_id'] for e in log}), len(log))

    def test_the_answer_keeps_room_when_the_last_exchange_is_large(self):
        self.turn('u1 ' + 'y' * 6_000)
        self.turn('u2 ' + 'y' * 6_000)
        self.say('user', 'u3 ' + 'y' * 3_200)
        sent = self.send(self.WINDOW, overhead=self.OVERHEAD)
        self.assertEqual(sent[-1]['content'][:3], 'u3 ')
        self.assertEqual(len(sent), 3)
        left = self.WINDOW - self.OVERHEAD - chat_compress._count(sent)
        self.assertGreater(left, 2_000)

    def test_instructions_past_the_point_send_the_history_as_it_is(self):
        # ~4,400 of instructions and tools: no summary brings the prompt under 4,096.
        for i in range(8):
            sent = self.turn(f'q{i} ' + 'z' * 2_000, overhead=4_400)
        self.assertEqual((self.asked, len(sent)), ([], 15))
        self.assertFalse(chat_compress.Plan(self.conv, self.WINDOW, 4_400).folds)

    def test_instructions_bigger_than_the_window_are_refused(self):
        self.say('user', 'hi')
        with self.assertRaises(chat_compress.Overflow) as refused:
            self.send(self.WINDOW, overhead=9_000)
        self.assertEqual(refused.exception.message, chat_compress.NO_ROOM_FOR_INSTRUCTIONS)

    def test_a_huge_first_message_is_the_message_not_the_instructions(self):
        self.say('user', 'y' * 15_600)
        plan = chat_compress.Plan(self.conv, self.WINDOW, 4_400)
        self.assertEqual(chat_compress.refusal(plan), chat_compress.MESSAGE_TOO_LONG)
