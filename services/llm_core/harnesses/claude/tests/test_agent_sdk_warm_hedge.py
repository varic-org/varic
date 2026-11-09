"""The hedge RACE, end to end (T-201): two real lanes, one answer.

A stalled subscription call fires exactly ONE duplicate request on a second
session; the first answer wins, the loser is cancelled and reaped, and the
user's stream never interleaves the two. Everything that can go wrong with a
duplicate request is here too — a winning hedge that desyncs, a hedge that
cannot be built, a hedge thread that cannot start — and none of them may fail
the call.

Run from the repo root:
    PYTHONPATH=services .venv/bin/python -m unittest llm_core.harnesses.claude.tests.test_agent_sdk_warm_hedge -v
"""

import os
import time
import unittest

from llm_core import agent_sdk
from llm_core.harnesses.claude.agent_sdk import warm_stats
from llm_core.harnesses.claude.tests.agent_sdk_warm_harness import _WarmBase


class HedgeRaceTest(_WarmBase):
    """The race itself, offline: both orders, loser cleanup, and the cases where no
    hedge may fire at all."""

    def _registered_keys(self):
        with agent_sdk._WARM_LOCK:
            return list(agent_sdk._WARM_SESSIONS)

    def _assert_reaped(self, client, label):
        """A loser is interrupted AND left clean: disconnected, deregistered, and
        its event loop released (no fd leak) — the whole point of T-201."""
        self._await(lambda: client.disconnected, message=f'{label} loser was never disconnected')

    def test_hedge_wins_primary_is_cancelled_and_reaped(self):
        os.environ['VARIC_HEDGE_TRIGGER_S'] = '0.2'
        self._install_factory_seq(
            [{'receive_delay': 3.0, 'reply': 'SLOW-PRIMARY'}, {'reply': 'FAST-HEDGE'}]
        )
        runner, cold_calls = self._runner()
        t0 = time.monotonic()
        result = runner.run_completion(prompt='p', system='s', model='m')
        elapsed = time.monotonic() - t0

        self.assertEqual(result.text, 'FAST-HEDGE')  # the hedge's answer wins
        self.assertTrue(result.hedged)
        self.assertEqual(result.hedge_winner, 'hedge')
        self.assertLess(elapsed, 2.0, 'the stalled primary was waited out')
        self.assertEqual(cold_calls, [])  # a hedge is not a failure
        self.assertEqual(len(self.created), 2)
        self._assert_reaped(self.created[0], 'primary')
        stats = warm_stats()
        self.assertEqual(stats['hedges'], 1)
        self.assertEqual(stats['hedge_wins'], 1)
        self.assertEqual(stats['cold_fallbacks'], 0)
        # Winner stays resident in its own lane; the poisoned primary is gone.
        self.assertEqual(stats['sessions'], 1)
        self.assertEqual(stats['evictions'], 1)
        self.assertEqual(self._registered_keys()[0][-1], 'hedge')

    def test_primary_wins_hedge_is_cancelled_and_reaped(self):
        os.environ['VARIC_HEDGE_TRIGGER_S'] = '0.1'
        self._install_factory_seq(
            [
                {'receive_delay': 0.4, 'reply': 'PRIMARY'},
                {'receive_delay': 5.0, 'reply': 'LATE-HEDGE'},
            ]
        )
        runner, cold_calls = self._runner()
        t0 = time.monotonic()
        result = runner.run_completion(prompt='p', system='s', model='m')
        elapsed = time.monotonic() - t0

        self.assertEqual(result.text, 'PRIMARY')
        self.assertTrue(result.hedged)
        self.assertEqual(result.hedge_winner, 'primary')
        self.assertLess(elapsed, 3.0, 'the losing hedge was waited out')
        self.assertEqual(cold_calls, [])
        self.assertEqual(len(self.created), 2)
        self._assert_reaped(self.created[1], 'hedge')
        stats = warm_stats()
        self.assertEqual(stats['hedges'], 1)
        self.assertEqual(stats['hedge_wins'], 0)
        self.assertEqual(stats['sessions'], 1)  # only the primary survives
        self.assertEqual(self._registered_keys()[0][-1], '')  # (model, hash, token)

    def test_loser_session_is_marked_cancelled_and_releases_its_loop(self):
        os.environ['VARIC_HEDGE_TRIGGER_S'] = '0.1'
        self._install_factory_seq([{'receive_delay': 3.0}, {'reply': 'HEDGE'}])
        runner, _ = self._runner()
        with agent_sdk._WARM_LOCK:
            self.assertEqual(agent_sdk._WARM_SESSIONS, {})
        runner.run_completion(prompt='p', system='s', model='m')
        # The primary session object is no longer reachable through the registry —
        # grab it from the fake client it owns.
        self._assert_reaped(self.created[0], 'primary')
        self.assertTrue(self.created[0].disconnected)
        # A cancelled session refuses further work rather than serving a poisoned
        # stream, and it is never handed back out by the registry.
        for key in self._registered_keys():
            self.assertEqual(key[-1], 'hedge')

    def test_no_hedge_when_first_token_is_fast(self):
        # Default 15s trigger + an instant fake = the common case: exactly ONE
        # session, no second subprocess, stats prove no hedge fired.
        self._install_factory()
        runner, cold_calls = self._runner()
        r1 = runner.run_completion(prompt='p1', system='s', model='m')
        r2 = runner.run_completion(prompt='p2', system='s', model='m')
        self.assertEqual([r1.text, r2.text], ['warm-reply', 'warm-reply'])
        self.assertFalse(r1.hedged)
        self.assertIsNone(r1.hedge_winner)
        self.assertEqual(len(self.created), 1)
        stats = warm_stats()
        self.assertEqual(stats['hedges'], 0)
        self.assertEqual(stats['hedge_wins'], 0)
        self.assertEqual(stats['hits'], 1)
        self.assertEqual(stats['sessions'], 1)

    def test_api_key_mode_never_hedges_even_when_stalled(self):
        # The cloud/metered guard: same stall that hedges on subscription must NOT
        # spawn a second session here — a duplicate request is real money.
        os.environ['VARIC_HEDGE_TRIGGER_S'] = '0.05'
        self._install_factory_seq(
            [{'receive_delay': 0.4, 'reply': 'PRIMARY'}, {'reply': 'MUST-NEVER-RUN'}]
        )
        runner, cold_calls = self._runner()
        result = runner.run_completion(prompt='p', system='s', model='m', auth_mode='api_key')
        self.assertEqual(result.text, 'PRIMARY')
        self.assertFalse(result.hedged)
        self.assertEqual(len(self.created), 1, 'api-key mode built a hedge session')
        stats = warm_stats()
        self.assertEqual(stats['hedges'], 0)
        self.assertEqual(stats['sessions'], 1)
        self.assertEqual(cold_calls, [])

    def test_flag_off_never_hedges(self):
        os.environ['VARIC_HEDGE'] = 'off'
        os.environ['VARIC_HEDGE_TRIGGER_S'] = '0.05'
        self._install_factory_seq(
            [{'receive_delay': 0.4, 'reply': 'PRIMARY'}, {'reply': 'MUST-NEVER-RUN'}]
        )
        runner, _ = self._runner()
        result = runner.run_completion(prompt='p', system='s', model='m')
        self.assertEqual(result.text, 'PRIMARY')
        self.assertFalse(result.hedged)
        self.assertEqual(len(self.created), 1)
        self.assertEqual(warm_stats()['hedges'], 0)

    def test_winning_hedge_that_desyncs_is_poison_evicted_and_falls_back_cold(self):
        # Hedge + poison-evict interaction (finding #6): the hedge wins the race on
        # first token, then its ResultMessage carries a stale session_id. That is a
        # poisoned stream — never returned as the answer. BOTH sessions end up
        # evicted (loser cancelled, winner poisoned) and one cold retry serves it.
        # A desync is only detectable once a lane has ESTABLISHED its conversation
        # id, so the hedge lane must win once (learning it) before it can desync.
        # Round 1: primary slow, hedge wins clean and keeps its registry slot.
        # Round 2: hedge is REUSED and its second turn reports a different id.
        os.environ['VARIC_HEDGE_TRIGGER_S'] = '0.1'
        self._install_factory_seq(
            [
                {'receive_delay': 3.0, 'reply': 'SLOW-PRIMARY'},
                {'reply': 'ghost', 'desync_after_turn': 1},
                {'receive_delay': 3.0, 'reply': 'SLOW-PRIMARY-2'},
            ]
        )
        runner, cold_calls = self._runner()
        first = runner.run_completion(prompt='p', system='s', model='m')
        self.assertEqual(first.text, 'ghost')  # hedge won, identity learned
        self.assertEqual(len(cold_calls), 0)

        result = runner.run_completion(prompt='p2', system='s', model='m')
        self.assertEqual(result.text, 'COLD')  # never the stale ghost turn
        self.assertEqual(len(cold_calls), 1)
        hedge_client = self.created[1]
        self._await(
            lambda: hedge_client.disconnected,
            message='the poisoned hedge session was never torn down',
        )
        stats = warm_stats()
        self.assertEqual(stats['hedges'], 2)
        self.assertEqual(stats['hedge_wins'], 2)
        self.assertEqual(stats['cold_fallbacks'], 1)
        self.assertEqual(stats['sessions'], 0)

    def test_hedge_that_cannot_be_built_never_fails_the_call(self):
        # A hedge is an optimization, never a new failure mode: if the second
        # session can't spawn, the primary answers exactly as it would have.
        os.environ['VARIC_HEDGE_TRIGGER_S'] = '0.1'
        self._install_factory_seq(
            [
                {'receive_delay': 0.4, 'reply': 'PRIMARY'},
                {'connect_error': RuntimeError('spawn failed')},
            ]
        )
        runner, cold_calls = self._runner()
        result = runner.run_completion(prompt='p', system='s', model='m')
        self.assertEqual(result.text, 'PRIMARY')
        self.assertFalse(result.hedged, 'no duplicate request went out')
        self.assertEqual(cold_calls, [])
        stats = warm_stats()
        self.assertEqual(stats['hedges'], 1)  # the trigger DID fire — recorded
        self.assertEqual(stats['hedge_wins'], 0)
        self.assertEqual(stats['cold_fallbacks'], 0)
        self.assertEqual(stats['sessions'], 1)  # only the primary is resident

    def test_hedged_call_that_ends_cold_still_records_the_duplicate_request(self):
        # The winning hedge desyncs, so the ANSWER comes from the cold path — but a
        # duplicate request already went out and cost real subscription tokens. If
        # the cold TurnResult is returned unstamped the call reports itself as
        # un-hedged, and the spend vanishes from the per-call [llm] record (the only
        # place an operator can see it) even though warm_stats counted it.
        os.environ['VARIC_HEDGE_TRIGGER_S'] = '0.1'
        self._install_factory_seq(
            [
                {'receive_delay': 3.0, 'reply': 'SLOW-PRIMARY'},
                {'reply': 'ghost', 'desync_after_turn': 1},
                {'receive_delay': 3.0, 'reply': 'SLOW-PRIMARY-2'},
            ]
        )
        runner, cold_calls = self._runner()
        runner.run_completion(prompt='p', system='s', model='m')  # hedge learns its id
        result = runner.run_completion(prompt='p2', system='s', model='m')
        self.assertEqual(result.text, 'COLD')
        self.assertEqual(len(cold_calls), 1)
        self.assertTrue(result.hedged, 'the duplicate request was not recorded')
        self.assertEqual(result.hedge_winner, 'hedge')
        self.assertEqual(warm_stats()['hedges'], 2)

    def test_hedge_thread_that_cannot_start_never_fails_the_call(self):
        # Thread exhaustion at the moment the trigger fires. A hedge is an
        # optimization: raising here would abandon an in-flight primary whose
        # session stays REGISTERED, so the next caller blocks on its lock for the
        # whole generation — a stall cured by turning it into a hard error.
        os.environ['VARIC_HEDGE_TRIGGER_S'] = '0.1'
        self._install_factory_seq(
            [{'receive_delay': 0.4, 'reply': 'PRIMARY'}, {'reply': 'MUST-NEVER-RUN'}]
        )
        runner, cold_calls = self._runner()
        real_start = agent_sdk._start_race_side

        def _boom(side, target, args):
            if side.name == 'hedge':
                raise RuntimeError("can't start new thread")
            return real_start(side, target, args)

        agent_sdk._start_race_side = _boom
        self.addCleanup(setattr, agent_sdk, '_start_race_side', real_start)

        result = runner.run_completion(prompt='p', system='s', model='m')
        self.assertEqual(result.text, 'PRIMARY')  # the primary's answer survives
        self.assertFalse(result.hedged)
        self.assertEqual(cold_calls, [])
        self.assertEqual(len(self.created), 1, 'a second subprocess was built')
        stats = warm_stats()
        self.assertEqual(stats['hedges'], 0)  # no lane started ⇒ none counted
        self.assertEqual(stats['sessions'], 1)

    def test_progress_reports_the_calls_age_not_the_winning_lanes_age(self):
        # on_progress is the honest-liveness feed the scan heartbeat stamps
        # ('still generating — 2m 10s'). A hedge's own _drive_completion clock
        # starts at the trigger, so forwarding its raw elapsed_s rewinds the drawer
        # to "0s" on a call that is already past the trigger — the liveness surface
        # would under-report every hedged call by the whole trigger.
        os.environ['VARIC_HEDGE_TRIGGER_S'] = '0.3'
        self._install_factory_seq([{'receive_delay': 5.0, 'reply': 'SLOW'}, {'reply': 'HEDGE'}])
        runner, _ = self._runner()
        seen = []
        t0 = time.monotonic()
        result = runner.run_completion(
            prompt='p', system='s', model='m', on_progress=lambda e, c: seen.append(e)
        )
        self.assertEqual(result.text, 'HEDGE')
        self.assertTrue(seen, 'the winner never fed the heartbeat')
        self.assertGreaterEqual(seen[0], 0.3, 'the heartbeat rewound past the trigger')
        self.assertLessEqual(seen[0], time.monotonic() - t0 + 0.2)

    def test_fifty_hedged_calls_leak_no_sessions(self):
        # The acceptance bar: hedging churns sessions, so prove the registry stays
        # bounded (primary + hedge lane) and that every session that left the
        # registry was actually disconnected — a hedge that leaks sessions is worse
        # than the tail it fixes.
        os.environ['VARIC_HEDGE_TRIGGER_S'] = '0.01'
        self._install_factory_seq([{}], receive_delay=0.04)
        runner, cold_calls = self._runner()
        for i in range(50):
            result = runner.run_completion(prompt=f'p{i}', system='s', model='m')
            self.assertEqual(result.text, 'warm-reply')
            self.assertTrue(result.hedged, f'call {i} did not hedge')
            self.assertLessEqual(
                warm_stats()['sessions'], 2, f'session registry grew past 2 at call {i}'
            )
        self.assertEqual(cold_calls, [])
        stats = warm_stats()
        self.assertEqual(stats['hedges'], 50)
        self.assertLessEqual(stats['sessions'], 2)
        live = stats['sessions']
        self._await(
            lambda: sum(1 for c in self.created if c.disconnected) == len(self.created) - live,
            message='some evicted hedge/primary session was never disconnected',
        )


if __name__ == '__main__':
    unittest.main()
