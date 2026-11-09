"""A setup turn the API refused ends the run with that refusal, never as the agent's answer.

Self-host e2e, 2026-10-03: an Anthropic key out of credit came back as the CLI's own text,
"Credit balance is too low", shown as what the agent said with "Not finished — reply below".
The session and the turn assembly are the real code; only the SDK client is stubbed.

Run: PYTHONPATH=services python3 -m unittest setup_engine.tests.test_model_refused -v
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from unittest import mock

from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from llm_core.runtime.scrub import AuthoredRefusal
from setup_engine.conversation import Conversation
from setup_engine.home_harness import isolate_home

_REFUSAL = 'Credit balance is too low'


class _OutOfCredit:
    def __init__(self, options=None):
        self.options = options

    async def connect(self):
        pass

    async def query(self, prompt, *_a, **_k):
        pass

    def receive_response(self):
        async def gen():
            yield AssistantMessage(
                content=[TextBlock(text=_REFUSAL)], model='m', error='billing_error'
            )
            yield ResultMessage(
                subtype='success',
                duration_ms=1,
                duration_api_ms=1,
                is_error=True,
                num_turns=1,
                session_id='s',
                result=_REFUSAL,
            )

        return gen()

    async def interrupt(self):
        pass

    async def disconnect(self):
        pass


class ModelRefusedTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.repo, True)
        with open(os.path.join(self.repo, 'package.json'), 'w') as fh:
            fh.write('{}')
        patch = mock.patch('claude_agent_sdk.ClaudeSDKClient', _OutOfCredit)
        patch.start()
        self.addCleanup(patch.stop)

    def test_out_of_credit_fails_the_run_with_the_credit_sentence(self):
        events = []
        conv = Conversation(
            self.repo,
            model='claude-haiku-4-5',
            oauth_token='k',
            on_event=events.append,
            idle_s=0.1,
        )
        with self.assertRaises(AuthoredRefusal) as got:
            conv.run('')
        self.assertIn('out of API credit', str(got.exception))
        self.assertFalse(
            [e for e in events if _REFUSAL in str(e)], 'the refusal was shown as an answer'
        )
        kinds = {e['event'] for e in events}
        self.assertFalse(kinds & {'said', 'waiting', 'done'}, kinds)


if __name__ == '__main__':
    unittest.main()
