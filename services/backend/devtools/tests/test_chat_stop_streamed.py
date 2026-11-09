"""Stop hangs up on a user's server mid-answer: a chat round on the `endpoint` provider is read
as a stream (`llm_core.providers.sse`), so the turn's Stop is heard while the model is still
writing, not after the whole answer has arrived.

    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_stop_streamed
"""

import threading
import time
from unittest import mock

from django.test import SimpleTestCase, tag

from credentials_core.checks import fake_servers_harness as fake
from llm_core.providers import base, target

from .. import chat_detach
from ..chat_vendor_rounds import run_rounds

HOST = 'http://127.0.0.1:8080'
ASK = [{'role': 'user', 'content': 'count from 1 to 500'}]


@tag('desktop')
class StopHangsUpAStreamedRound(SimpleTestCase):
    def setUp(self):
        base._SERVER_FACTS.clear()
        self.addCleanup(base._SERVER_FACTS.clear)
        target.resolve(
            'endpoint', '', base_url=HOST, execution_mode='local', wire='chat-completions'
        )
        self.turn = chat_detach.Turn('streamed')
        chat_detach._here.turn = self.turn
        self.addCleanup(delattr, chat_detach._here, 'turn')

    def rounds(self):
        return run_rounds(
            'endpoint', 'endpoint/qwen3:8b', '', list(ASK), system='', reader=None,
            base_url=HOST, tools=[],
        )  # fmt: skip

    def test_stop_mid_answer_ends_the_turn_now(self):
        threading.Timer(0.3, self.turn.stop).start()
        started = time.monotonic()
        with fake.serving(fake.FakeServer()), self.assertRaises(chat_detach.Stopped):
            list(self.rounds())
        # The whole answer takes 10 s to stream; Stop is heard within a tick of being pressed.
        self.assertLess(time.monotonic() - started, 2)

    def test_an_unstopped_round_streams_the_whole_answer(self):
        with fake.serving(fake.FakeServer()), mock.patch.object(fake, 'PACE_S', 0.001):
            frames = list(self.rounds())
        self.assertTrue(frames)
        said = ''.join(f for f in frames)
        self.assertIn('500', said)
