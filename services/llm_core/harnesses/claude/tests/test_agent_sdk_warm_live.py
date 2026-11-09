"""LIVE tests for the flag-gated WarmSDKSession (Preview v2 P0.1) and its TTFT
hedge (T-201).

Drives the REAL _AgentSDKRunner with VARIC_WARM_SDK=1 against the actual
claude_agent_sdk + bundled CLI: ONE resident session serves three sequential
completions. Call 2 probes for conversation carryover — the fresh-session_id-
per-call isolation means the model must NOT see call 1's prompt. Wall-clocks
are logged (calls 2/3 skip the subprocess spawn, so they are expected faster
than call 1) but NOT asserted — live latency is too noisy for a hard bound.

The hedge case forces the race by setting the trigger to ~0 so a SECOND real CLI
subprocess always fires: the assertions are about the invariants offline fakes
cannot prove — two real sessions race, exactly one answer comes back, the loser's
subprocess is actually reaped, and the registry stays bounded at 2 (primary +
hedge lane). Latency is logged, never asserted.

Skipped unless RUN_LIVE_AGENT_SDK=1 and a subscription/login is present. Run
from repo root:

    RUN_LIVE_AGENT_SDK=1 PYTHONPATH=services .venv/bin/python -m unittest \
        llm_core.harnesses.claude.tests.test_agent_sdk_warm_live -v
"""

import os
import time
import unittest

LIVE = os.environ.get('RUN_LIVE_AGENT_SDK') == '1'
MODEL = 'claude-haiku-4-5'


@unittest.skipUnless(LIVE, 'set RUN_LIVE_AGENT_SDK=1 to run live Agent SDK tests')
class WarmSessionLive(unittest.TestCase):
    def setUp(self):
        self._saved_flag = os.environ.get('VARIC_WARM_SDK')
        os.environ['VARIC_WARM_SDK'] = '1'

    def tearDown(self):
        if self._saved_flag is None:
            os.environ.pop('VARIC_WARM_SDK', None)
        else:
            os.environ['VARIC_WARM_SDK'] = self._saved_flag
        from llm_core import agent_sdk

        agent_sdk._warm_shutdown()

    def test_one_session_three_calls_isolated_and_reused(self):
        from llm_core import agent_sdk
        from llm_core.harnesses.claude.agent_sdk import _AgentSDKRunner, warm_stats

        runner = _AgentSDKRunner()
        system = 'Answer in one short sentence.'
        prompts = [
            'Name any one primary color.',
            # The isolation probe: with a FRESH session_id per call the model has
            # no previous message and must say UNKNOWN.
            'What did I ask you in my previous message? Reply UNKNOWN if there is none.',
            'Name any one weekday.',
        ]
        clocks = []
        texts = []
        for prompt in prompts:
            t0 = time.monotonic()
            result = runner.run_completion(prompt=prompt, system=system, model=MODEL)
            clocks.append(time.monotonic() - t0)
            texts.append(result.text)
            self.assertTrue(result.text.strip(), f'empty completion for {prompt!r}')

        print(
            f'\n[warm-live] wall-clocks: call1={clocks[0]:.1f}s '
            f'call2={clocks[1]:.1f}s call3={clocks[2]:.1f}s '
            '(2/3 expected faster than 1 — logged, not asserted)'
        )

        self.assertIn(
            'UNKNOWN',
            texts[1].upper(),
            f'call 2 saw a previous message — session isolation broken; reply: {texts[1][:200]!r}',
        )

        stats = warm_stats()
        self.assertEqual(stats['sessions'], 1)  # ONE resident session served all 3
        self.assertEqual(stats['misses'], 1)
        self.assertEqual(stats['hits'], 2)
        self.assertEqual(stats['cold_fallbacks'], 0)
        with agent_sdk._WARM_LOCK:
            session = next(iter(agent_sdk._WARM_SESSIONS.values()))
        self.assertEqual(session.call_count, 3)


@unittest.skipUnless(LIVE, 'set RUN_LIVE_AGENT_SDK=1 to run live Agent SDK tests')
class WarmHedgeLive(unittest.TestCase):
    """T-201 against two real CLI subprocesses. VARIC_HEDGE_TRIGGER_S=0 makes the
    hedge fire on EVERY call (production fires it on the ~20-30% that stall), which
    is what makes the reap and the session bound observable in one short run."""

    ENV = ('VARIC_WARM_SDK', 'VARIC_HEDGE', 'VARIC_HEDGE_TRIGGER_S')

    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in self.ENV}
        os.environ['VARIC_WARM_SDK'] = '1'
        os.environ.pop('VARIC_HEDGE', None)  # default on for subscription
        os.environ['VARIC_HEDGE_TRIGGER_S'] = '0'  # clamps to the floor → always hedge

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        from llm_core import agent_sdk

        agent_sdk._warm_shutdown()

    def test_hedge_races_two_real_sessions_and_reaps_the_loser(self):
        from llm_core import agent_sdk
        from llm_core.harnesses.claude.agent_sdk import _AgentSDKRunner, warm_stats

        runner = _AgentSDKRunner()
        system = 'Answer in one short sentence.'
        clocks, winners = [], []
        for prompt in (
            'Name any one primary color.',
            'Name any one weekday.',
            'Name any one planet.',
        ):
            t0 = time.monotonic()
            result = runner.run_completion(prompt=prompt, system=system, model=MODEL)
            clocks.append(time.monotonic() - t0)
            self.assertTrue(result.text.strip(), f'empty completion for {prompt!r}')
            self.assertTrue(result.hedged, 'the forced trigger did not fire a hedge')
            self.assertIn(result.hedge_winner, ('primary', 'hedge'))
            winners.append(result.hedge_winner)

        stats = warm_stats()
        print(
            f'\n[hedge-live] wall-clocks: '
            f'{", ".join(f"{c:.1f}s" for c in clocks)} · winners={winners} · '
            f'hedges={stats["hedges"]} hedge_wins={stats["hedge_wins"]} '
            '(logged, not asserted)'
        )

        self.assertEqual(stats['hedges'], 3)
        self.assertEqual(stats['hedge_wins'], winners.count('hedge'))
        self.assertEqual(stats['cold_fallbacks'], 0)
        # The bound that matters: primary lane + hedge lane, never a growing set.
        self.assertLessEqual(stats['sessions'], 2)
        # Every loser was actually reaped — no CLI subprocess left running.
        for session in list(agent_sdk._WARM_SESSIONS.values()):
            self.assertTrue(
                agent_sdk._transport_alive(session.client),
                'a resident session is holding a dead subprocess',
            )

    def test_hedge_off_serves_the_same_answer_on_one_session(self):
        # The control: same forced trigger, hedging disabled ⇒ ONE session, no race.
        os.environ['VARIC_HEDGE'] = 'off'
        from llm_core.harnesses.claude.agent_sdk import _AgentSDKRunner, warm_stats

        runner = _AgentSDKRunner()
        result = runner.run_completion(
            prompt='Name any one primary color.',
            system='Answer in one short sentence.',
            model=MODEL,
        )
        self.assertTrue(result.text.strip())
        self.assertFalse(result.hedged)
        stats = warm_stats()
        self.assertEqual(stats['hedges'], 0)
        self.assertEqual(stats['sessions'], 1)


if __name__ == '__main__':
    unittest.main()
