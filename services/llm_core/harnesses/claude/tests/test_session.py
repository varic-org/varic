"""A session is one conversation: a follow-up is answered by the same connected agent.

The SDK client is stubbed at its class; everything else -- the toolset, the hook, the turn
assembly -- is the real code.

Run: PYTHONPATH=services python -m unittest llm_core.harnesses.claude.tests.test_session -v
"""

import asyncio
import os
import threading
import unittest
from unittest import mock

from claude_agent_sdk import AssistantMessage, TextBlock, ToolUseBlock

from ..session import ClaudeSession


def _stub(log):
    class StubClient:
        """Answers from everything it has heard, so memory is observable in the reply."""

        def __init__(self, options=None):
            self.options = options
            self.heard = []
            self.release = asyncio.Event()
            log['clients'] = log.get('clients', 0) + 1

        async def connect(self):
            log['connects'] = log.get('connects', 0) + 1

        async def query(self, prompt, *_a, **_k):
            self.heard.append(prompt)

        def receive_response(self):
            async def gen():
                if self.heard[-1] == 'tool':
                    yield AssistantMessage(
                        content=[
                            TextBlock(text='Let me build it:'),
                            ToolUseBlock(id='toolu_9', name='run', input={}),
                        ],
                        model='m',
                    )
                    return
                if self.heard[-1] == 'hang':
                    await self.release.wait()
                    yield AssistantMessage(content=[TextBlock(text='stopped')], model='m')
                    return
                yield AssistantMessage(
                    content=[TextBlock(text='heard: ' + ' | '.join(self.heard))], model='m'
                )

            return gen()

        async def interrupt(self):
            log['interrupts'] = log.get('interrupts', 0) + 1
            self.release.set()

        async def disconnect(self):
            log['disconnects'] = log.get('disconnects', 0) + 1

    return StubClient


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.log = {}
        for patch in (
            mock.patch.dict(os.environ, {'VARIC_ALLOW_AMBIENT_AUTH': '1'}),
            mock.patch('claude_agent_sdk.ClaudeSDKClient', _stub(self.log)),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.said = []
        self.session = ClaudeSession(
            system='s',
            model='m',
            tool_call_cap=5,
            cap_message='cap',
            on_delta=self.said.append,
            on_round=lambda text, ids: self.rounds.append((text, ids)),
        )
        self.rounds = []
        self.addCleanup(self.session.close)

    def test_a_message_names_the_tool_calls_its_words_introduce(self):
        self.session.say('tool')
        self.assertEqual(self.rounds, [('Let me build it:', ['toolu_9'])])

    def test_a_follow_up_is_answered_with_memory_of_the_first_message(self):
        self.session.say('the app runs on port 5174')
        second = self.session.say('which port?')
        self.assertIn('5174', second.text)
        self.assertEqual(self.log['connects'], 1, 'the second message reconnected')
        self.assertEqual(self.said[-1], second.text)

    def test_interrupt_ends_the_turn_in_flight_and_the_session_keeps_going(self):
        box = {}
        t = threading.Thread(target=lambda: box.update(r=self.session.say('hang')))
        t.start()
        while not self.log.get('connects'):
            t.join(0.01)
        t.join(0.2)
        self.session.interrupt()
        t.join(5)
        self.assertEqual(box['r'].text, 'stopped')
        self.assertIn('hang', self.session.say('still there?').text)

    def test_connect_starts_the_cli_before_the_first_message_and_only_once(self):
        self.session.connect()
        self.assertEqual(self.log['connects'], 1)
        self.session.connect()
        self.session.say('hi')
        self.assertEqual((self.log['connects'], self.log['clients']), (1, 1))

    def test_end_cli_kills_the_process_and_leaves_the_loop_to_end_the_turn(self):
        from .. import agent_sdk

        self.session.end_cli()  # nothing connected yet: nothing to end, nothing raised
        self.session.connect()
        with mock.patch.object(agent_sdk, '_kill_cli_subprocess') as kill:
            self.session.end_cli()
        kill.assert_called_once_with(self.session._client)
        # The loop is still running: the turn can end, and close still disconnects.
        self.assertIn('hi', self.session.say('hi').text)

    def test_close_disconnects_and_refuses_another_message(self):
        self.session.say('hi')
        self.session.close()
        self.assertEqual(self.log['disconnects'], 1)
        with self.assertRaises(RuntimeError):
            self.session.say('again')

    def test_close_does_not_wait_out_a_turn_that_will_not_end(self):
        # Setup's Stop lets go of a turn and closes behind it; a turn the interrupt never
        # reached held the lock for the whole completion ceiling (an hour).
        from .. import session as session_mod

        t = threading.Thread(target=lambda: self.session.say('hang'), daemon=True)
        t.start()
        while not self.log.get('connects'):
            t.join(0.01)
        with mock.patch.object(session_mod, '_INTERRUPT_S', 0.3):
            closer = threading.Thread(target=self.session.close, daemon=True)
            closer.start()
            closer.join(3)
        self.assertFalse(closer.is_alive(), 'close waited on the turn')


if __name__ == '__main__':
    unittest.main()
