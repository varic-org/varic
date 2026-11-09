"""The tool-call CEILING, and what must not escape the runner while it is armed.

  • THE CEILING RIDES THE RUNNER CONSTRUCTOR (frozen `run_turn` signatures), exactly like
    effort and thinking: chat arms it, everyone else stays unbounded.

  • THE REAL `_run_async` MACHINERY — bounded connect/query, bounded `__anext__`, bounded
    teardown plus force-kill — driven at the asyncio level against a stub client. No
    subprocess, and no fake `TimeoutError`: a timeout test that raises its own timeout
    proves only that `except` works.

  • THE RESERVED CHAT-ONLY EMISSIONS (`tool_result` / `thinking_done` / `cap_notice`) must
    never reach a non-chat `on_status` consumer. Preview's agent-edit collector appends every
    (name, arg) it sees, so a leak would write thinking content into its tool_lines.

Run from the repo root:
    .venv/bin/python -m unittest llm_core.tests.test_chat_ceiling -v
"""

import os
import time
import unittest

from llm_core import agent_sdk as agent_sdk_module
from llm_core.harnesses.claude.agent_sdk import (
    _ALLOWED_TOOLS,
)


class CeilingSeamTest(unittest.TestCase):
    """The ceiling rides the runner CONSTRUCTOR (frozen run_turn signatures),
    exactly like effort/thinking: chat arms it, everyone else stays unbounded."""

    def setUp(self):
        agent_sdk_module.set_runner_factory(None)

    def test_claude_runner_binds_the_ceiling(self):
        runner = agent_sdk_module.get_runner(model='claude-haiku-4-5-20251001', turn_ceiling_s=123)
        self.assertEqual(runner._inner._turn_ceiling_s, 123)

    def test_codex_runner_binds_the_ceiling(self):
        runner = agent_sdk_module.get_runner(model='gpt-5.6-luna', turn_ceiling_s=456)
        self.assertEqual(runner._inner._turn_ceiling_s, 456)

    def test_default_is_unbounded(self):
        # Non-chat consumers construct without the arg — byte-identical behavior.
        runner = agent_sdk_module.get_runner(model='claude-haiku-4-5-20251001')
        self.assertIsNone(runner._inner._turn_ceiling_s)

    def test_tool_results_flag_defaults_off_and_binds(self):
        # F6: the reserved-name ('tool_result', …) on_status frames are opt-in —
        # a non-chat caller passing on_status (preview's agent-edit collector)
        # keeps a byte-identical callback stream.
        runner = agent_sdk_module.get_runner(model='claude-haiku-4-5-20251001')
        self.assertFalse(runner._inner._tool_results)
        runner = agent_sdk_module.get_runner(model='claude-haiku-4-5-20251001', tool_results=True)
        self.assertTrue(runner._inner._tool_results)

    def test_env_ceiling_is_clamped_below_the_join_cap(self):
        # F2: past _run_coro_blocking's join cap the thread is ABANDONED and
        # nothing kills the CLI — a ceiling above it could never tear down.
        self.assertLessEqual(
            agent_sdk_module.CHAT_TURN_CEILING_S, agent_sdk_module.COMPLETION_TOTAL_S
        )


class RunAsyncCeilingTest(unittest.TestCase):
    """The REAL _run_async ceiling machinery (bounded connect/query, bounded
    __anext__, bounded teardown + force-kill), driven at the asyncio level with
    a stub client — no subprocess, no fake TimeoutError."""

    def _stub(self, *, stuck_connect=False):
        import asyncio

        class StuckStream:
            def __aiter__(self):
                return self

            async def __anext__(self):
                await asyncio.sleep(3600)  # a mute stream that never ends

        class StuckClient:
            def __init__(self, options=None):
                pass

            async def connect(self):
                if stuck_connect:
                    await asyncio.sleep(3600)  # the wedged-spawn case

            async def query(self, *_a, **_k):
                pass

            def receive_response(self):
                return StuckStream()

            async def disconnect(self):
                await asyncio.sleep(3600)  # wedged teardown too

        return StuckClient

    def _run(self, stub):
        import asyncio
        from unittest import mock

        runner = agent_sdk_module._AgentSDKRunner(turn_ceiling_s=0.2)
        killed = []
        # Ambient opt-in: _sdk_env refuses a credential-less call otherwise
        # (the refusal itself is pinned elsewhere; this test is about the loop).
        with (
            mock.patch.dict(os.environ, {'VARIC_ALLOW_AMBIENT_AUTH': '1'}),
            mock.patch('claude_agent_sdk.ClaudeSDKClient', stub),
            mock.patch.object(agent_sdk_module, '_DISCONNECT_TIMEOUT_S', 0.2),
            mock.patch.object(agent_sdk_module, '_kill_cli_subprocess', killed.append),
        ):
            t0 = time.monotonic()
            with self.assertRaises(TimeoutError) as ctx:
                asyncio.run(
                    runner._run_async(
                        'p', 's', 'claude-haiku-4-5-20251001', None, 5, 'cap', None, None
                    )
                )
            elapsed = time.monotonic() - t0
        return ctx.exception, elapsed, killed

    def test_mute_stream_trips_the_ceiling_and_teardown_is_bounded(self):
        exc, elapsed, killed = self._run(self._stub())
        self.assertIn('exceeded the total ceiling', str(exc))
        # ceiling 0.2s + bounded disconnect 0.2s — nowhere near the 3600s sleeps.
        self.assertLess(elapsed, 5)
        # The wedged disconnect() fell through to the force-kill.
        self.assertEqual(len(killed), 1)

    def test_wedged_connect_trips_the_ceiling_too(self):
        # F2: connect+query run under the SAME deadline — a wedged subprocess
        # spawn is the FB-14 case the ceiling advertises.
        exc, elapsed, killed = self._run(self._stub(stuck_connect=True))
        self.assertIn('exceeded the total ceiling', str(exc))
        self.assertLess(elapsed, 5)
        self.assertEqual(len(killed), 1)


class RunAsyncReservedFrameIsolationTest(unittest.TestCase):
    """The reserved chat-only emissions (tool_result / thinking_done /
    cap_notice) must NEVER reach a non-chat on_status consumer — preview's
    agent-edit collector appends every (name, arg) it sees, so a leak would
    write thinking content into its tool_lines. This drives the REAL _run_async
    gate (result_cb = ... if self._tool_results ...) at the asyncio level with
    a stub client that plays the CLI's role (invokes the PreToolUse hook,
    streams a ThinkingBlock message). The FakeRunner in this file mirrors only
    the chat configuration; this pins the other half."""

    RESERVED = {'tool_result', 'thinking_done', 'cap_notice'}

    def _run(self, tool_results):
        import asyncio
        from unittest import mock

        from claude_agent_sdk import AssistantMessage, TextBlock, ThinkingBlock

        statuses = []

        class StubClient:
            def __init__(self, options=None):
                self._options = options

            async def connect(self):
                pass

            async def query(self, *_a, **_k):
                pass

            def receive_response(self):
                options = self._options

                async def _gen():
                    # The CLI fires the PreToolUse hook once per tool call —
                    # the stub plays that role. Cap is 2, so the third call is
                    # the cap deny (the cap_notice emission point).
                    hook = options.hooks['PreToolUse'][0].hooks[0]
                    for _ in range(3):
                        await hook(
                            {'tool_name': _ALLOWED_TOOLS[1], 'tool_input': {'pattern': 'x'}},
                            None,
                            None,
                        )
                    # A thinking round (the thinking_done emission point).
                    yield AssistantMessage(
                        content=[
                            ThinkingBlock(thinking='private thought', signature='s'),
                            TextBlock(text='the answer'),
                        ],
                        model='claude-test',
                    )

                return _gen()

            async def disconnect(self):
                pass

        runner = agent_sdk_module._AgentSDKRunner(tool_results=tool_results)
        with (
            mock.patch.dict(os.environ, {'VARIC_ALLOW_AMBIENT_AUTH': '1'}),
            mock.patch('claude_agent_sdk.ClaudeSDKClient', StubClient),
        ):
            asyncio.run(
                runner._run_async(
                    'p',
                    's',
                    'claude-test',
                    None,
                    2,
                    'CAP MESSAGE VERBATIM',
                    lambda name, arg: statuses.append(name),
                    None,
                )
            )
        return statuses

    def test_non_chat_consumer_never_sees_reserved_frames(self):
        names = self._run(tool_results=False)
        # The stream is live and the spy works: allowed-tool starts + the
        # liveness indicator DO arrive...
        self.assertEqual(names.count('grep_code'), 2)  # exactly the cap
        self.assertIn('thinking', names)
        # ...but none of the three reserved chat-only names ever do.
        self.assertEqual(self.RESERVED & set(names), set())

    def test_chat_consumer_gets_the_reserved_frames(self):
        # The mirror run proves the stub really drives both emission points —
        # a broken stub would make the isolation test above pass vacuously.
        names = self._run(tool_results=True)
        self.assertIn('thinking_done', names)
        self.assertIn('cap_notice', names)
        self.assertEqual(names.count('cap_notice'), 1)  # once per turn


if __name__ == '__main__':
    unittest.main()
