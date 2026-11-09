"""Duplicate spend is never invisible — the operator-visible half of T-201.

Exactly one '· hedged' line per hedged call, naming the lane that won, still
emitted when the answer ultimately came from the cold fallback, absent when
nothing raced — and carrying neither the oauth token nor the prompt body.

Run from the repo root:
    PYTHONPATH=services .venv/bin/python -m unittest llm_core.harnesses.claude.tests.test_agent_sdk_warm_telemetry -v
"""

import contextlib
import io
import os
import unittest

from llm_core import agent_sdk
from llm_core.harnesses.claude.tests.agent_sdk_warm_harness import _WarmBase


class HedgeTelemetryTest(_WarmBase):
    def test_llm_log_records_the_hedge_and_leaks_nothing(self):
        os.environ['VARIC_HEDGE_TRIGGER_S'] = '0.1'
        self._install_factory_seq([{'receive_delay': 3.0}, {'reply': 'HEDGE'}])
        runner, _ = self._runner()
        agent_sdk.set_runner_factory(lambda: runner)
        self.addCleanup(agent_sdk.set_runner_factory, None)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            result = agent_sdk.get_runner().run_completion(
                prompt='SECRET-PROMPT-BODY',
                system='s',
                model='m',
                oauth_token='sk-ant-oat01-supersecrettokenvalue',
                purpose='twin-edit',
            )
        out = buf.getvalue()

        self.assertTrue(result.hedged)
        hedged_lines = [ln for ln in out.splitlines() if '· hedged' in ln]
        self.assertEqual(len(hedged_lines), 1, out)
        self.assertIn('winner=hedge', hedged_lines[0])
        self.assertTrue(hedged_lines[0].startswith('[llm] '))
        self.assertNotIn('supersecrettoken', out)
        self.assertNotIn('sk-ant-oat01', out)
        self.assertNotIn('SECRET-PROMPT-BODY', hedged_lines[0])

    def test_cold_fallback_after_a_hedge_still_emits_the_hedge_line(self):
        # The operator-visible half of the "duplicate spend is never invisible"
        # rule: the hedge won, desynced, and the answer came from cold — the '↯'
        # line must still be there, naming the lane that raced.
        os.environ['VARIC_HEDGE_TRIGGER_S'] = '0.1'
        self._install_factory_seq(
            [
                {'receive_delay': 3.0},
                {'reply': 'ghost', 'desync_after_turn': 1},
                {'receive_delay': 3.0},
            ]
        )
        runner, cold_calls = self._runner()
        agent_sdk.set_runner_factory(lambda: runner)
        self.addCleanup(agent_sdk.set_runner_factory, None)
        runner.run_completion(prompt='p0', system='s', model='m')  # hedge learns its id
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            result = agent_sdk.get_runner().run_completion(
                prompt='p', system='s', model='m', purpose='twin-edit'
            )
        self.assertEqual(result.text, 'COLD')
        self.assertEqual(len(cold_calls), 1)
        hedged_lines = [ln for ln in buf.getvalue().splitlines() if '· hedged' in ln]
        self.assertEqual(len(hedged_lines), 1, buf.getvalue())
        self.assertIn('winner=hedge', hedged_lines[0])

    def test_unhedged_call_emits_no_hedge_line(self):
        self._install_factory()
        runner, _ = self._runner()
        agent_sdk.set_runner_factory(lambda: runner)
        self.addCleanup(agent_sdk.set_runner_factory, None)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            result = agent_sdk.get_runner().run_completion(
                prompt='p', system='s', model='m', purpose='twin-edit'
            )
        self.assertFalse(result.hedged)
        self.assertNotIn('hedged', buf.getvalue())


if __name__ == '__main__':
    unittest.main()
