"""Every Claude SDK turn hands the CLI the vendor's own id: a typed `anthropic/<id>` (R602)
says whose model it is, and the prefix is never sent.

Run: cd services && python3 -m pytest llm_core/harnesses/claude/tests/test_typed_model_id.py -q
"""

import asyncio
import os
import unittest
from unittest import mock

from .. import agent_sdk, warm

TYPED = 'anthropic/claude-opus-9'


class _Seen(Exception):
    pass


def _capture(**kw):
    raise _Seen(kw['model'])


class TypedIdReachesTheSdkBare(unittest.TestCase):
    def _model(self, call):
        with (
            mock.patch.dict(os.environ, {'VARIC_ALLOW_AMBIENT_AUTH': '1'}),
            mock.patch('claude_agent_sdk.ClaudeAgentOptions', _capture),
            self.assertRaises(_Seen) as seen,
        ):
            call()
        return seen.exception.args[0]

    def test_a_tool_turn(self):
        runner = agent_sdk._AgentSDKRunner()
        run = lambda: asyncio.run(runner._run_async('p', 's', TYPED, None, 5, 'cap', None, None))  # noqa: E731
        self.assertEqual(self._model(run), 'claude-opus-9')

    def test_a_cold_completion(self):
        runner = agent_sdk._AgentSDKRunner()
        self.assertEqual(
            self._model(lambda: asyncio.run(runner._run_completion_async('p', 's', TYPED))),
            'claude-opus-9',
        )

    def test_a_warm_session(self):
        self.assertEqual(
            self._model(lambda: warm._build_warm_client('s', TYPED, None)), 'claude-opus-9'
        )


if __name__ == '__main__':
    unittest.main()
