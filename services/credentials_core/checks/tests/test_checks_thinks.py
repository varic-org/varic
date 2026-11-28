"""Test server notes whether a model thinks before answering, so an agent can set its thinking level.

Run from services/:
    python -m unittest credentials_core.checks.tests.test_checks_thinks -v
"""

import unittest

from credentials_core.checks import readiness, wireshape
from credentials_core.checks.fake_servers_harness import FakeServer

from .test_checks_servers import run


class AReply(unittest.TestCase):
    def test_a_thinking_block_or_reasoning_field_is_seen_on_either_wire(self):
        chat = {'choices': [{'message': {'content': 'hi', 'reasoning_content': 'hm'}}]}
        messages = {
            'content': [{'type': 'thinking', 'thinking': 'hm'}, {'type': 'text', 'text': 'hi'}]
        }
        self.assertTrue(wireshape.parse(chat, chat=True).thought)
        self.assertTrue(wireshape.parse(messages, chat=False).thought)
        self.assertFalse(
            wireshape.parse({'content': [{'type': 'text', 'text': 'hi'}]}, chat=False).thought
        )

    def test_a_stream_is_read_the_same(self):
        chat = [
            {'choices': [{'delta': {'reasoning': 'hm'}}]},
            {'choices': [{'delta': {'content': 'hi'}}]},
        ]
        messages = [
            {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'thinking'}}
        ]
        self.assertTrue(wireshape.from_events(chat, chat=True)[0].thought)
        self.assertTrue(wireshape.from_events(messages, chat=False)[0].thought)
        self.assertFalse(wireshape.from_events(chat[1:], chat=True)[0].thought)


def thinks(fake):
    model = fake.models[0]
    return run(fake)['legacy']['compat']['models'][model]['thinks']


class TheTest(unittest.TestCase):
    def test_records_a_model_that_thinks_and_one_that_does_not(self):
        self.assertTrue(thinks(FakeServer(thinks=100_000)))
        self.assertFalse(thinks(FakeServer()))

    def test_a_saved_connection_names_its_thinking_models(self):
        stored = {
            'compat': {'models': {'qwen': {'thinks': True}, 'llama': {'thinks': False}, 'old': {}}}
        }
        self.assertEqual(readiness.thinking(stored), ['qwen'])
        self.assertEqual(readiness.thinking({}), [])

    def test_a_saved_connection_names_each_model_s_window(self):
        stored = {'compat': {'models': {'qwen': {'window': 32768}, 'llama': {'window': None}}}}
        self.assertEqual(readiness.windows(stored), {'qwen': 32768})
        self.assertEqual(readiness.windows({}), {})


if __name__ == '__main__':
    unittest.main()
