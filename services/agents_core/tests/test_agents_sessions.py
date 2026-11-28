import unittest

from agents_core import sessions


def past(n, answer='ok'):
    return [{'prompt': f'q{i}', 'final_text': answer} for i in range(n)]


class HistoryTests(unittest.TestCase):
    def test_no_past_leaves_the_prompt_alone(self):
        self.assertEqual(sessions.with_history('hi', []), 'hi')

    def test_a_short_past_is_written_out_in_full(self):
        out = sessions.with_history('now', past(2))
        self.assertTrue(out.startswith('Conversation so far:\nUser: q0\nYou: ok\nUser: q1'))
        self.assertTrue(out.endswith('User: now'))
        self.assertNotIn('search_chats', out)

    def test_a_long_answer_keeps_its_head_and_its_end(self):
        out = sessions.with_history(
            'now', [{'prompt': 'q', 'final_text': 'HEAD ' + 'x' * 20000 + ' END'}]
        )
        self.assertIn('HEAD', out)
        self.assertIn(' END', out)
        self.assertRegex(out, r'\[… \d+ chars left out …\]')
        self.assertLess(len(out), sessions.MAX_HISTORY)

    def test_the_oldest_exchanges_go_first_and_the_model_is_told_where_to_read_them(self):
        out = sessions.with_history('now', past(400, 'y' * 500))
        self.assertLessEqual(len(out), sessions.MAX_HISTORY + 1000)
        self.assertNotIn('User: q0\n', out)
        self.assertIn('User: q399\n', out)
        self.assertIn('older part of this chat is left out', out)
        self.assertIn('search_chats', out)
        self.assertTrue(out.endswith('User: now'))
