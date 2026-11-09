"""`prompts.transcript.flatten`: a messages list as the one prompt a CLI harness takes.

Run from services/:
    python -m unittest llm_core.tests.test_transcript -v
"""

import unittest

from llm_core.prompts import transcript


class Flatten(unittest.TestCase):
    def test_one_user_message_is_just_that_message(self):
        self.assertEqual(transcript.flatten([{'role': 'user', 'content': 'hello'}]), 'hello')

    def test_prior_turns_are_labelled_and_the_newest_is_last(self):
        messages = [
            {'role': 'user', 'content': 'first'},
            {'role': 'assistant', 'content': 'answer'},
            {'role': 'user', 'content': 'second'},
        ]
        self.assertEqual(
            transcript.flatten(messages), 'User: first\n\nAssistant: answer\n\nUser: second'
        )

    def test_text_blocks_are_said_and_an_empty_message_is_skipped(self):
        messages = [
            {
                'role': 'user',
                'content': [{'type': 'text', 'text': 'a'}, {'type': 'text', 'text': 'b'}],
            },
            {'role': 'assistant', 'content': ''},
            {'role': 'user', 'content': 'c'},
        ]
        self.assertEqual(transcript.flatten(messages), 'User: a\n\nb\n\nUser: c')
        self.assertEqual(transcript.flatten([]), '')

    def test_what_cannot_be_said_is_named_once_each(self):
        messages = [
            {'role': 'user', 'content': [{'type': 'image'}, {'type': 'text', 'text': 'x'}]},
            {'role': 'user', 'content': [{'type': 'image'}, {'type': 'document'}]},
            {'role': 'user', 'content': 'plain'},
        ]
        self.assertEqual(transcript.unsayable(messages), ['image', 'document'])
        self.assertEqual(transcript.unsayable([{'role': 'user', 'content': 'plain'}]), [])


if __name__ == '__main__':
    unittest.main()
