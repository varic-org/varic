"""What a warm client does when it breaks, and what it does under concurrency.

The poison-and-fall-back-cold path (receive error, stream desync, connect
failure) plus the one failure that must NOT fall back — a stall, where a second
full-price call would be spend, not recovery — and the single-flight invariant
that keeps two callers off one subprocess.

Run from the repo root:
    PYTHONPATH=services .venv/bin/python -m unittest llm_core.harnesses.claude.tests.test_agent_sdk_warm_failure -v
"""

import asyncio
import os
import threading
import time
import unittest
from concurrent.futures import CancelledError

from llm_core import agent_sdk
from llm_core.harnesses.claude.agent_sdk import warm_stats
from llm_core.harnesses.claude.tests.agent_sdk_warm_harness import _FakeWarmClient, _WarmBase


class WarmFailureTest(_WarmBase):
    def test_receive_error_evicts_and_falls_back_cold_exactly_once(self):
        self._install_factory(receive_error=RuntimeError('boom'))
        runner, cold_calls = self._runner()
        result = runner.run_completion(prompt='p', system='s', model='m')
        self.assertEqual(result.text, 'COLD')
        self.assertEqual(len(cold_calls), 1)
        self.assertTrue(self.created[0].disconnected)  # poisoned session torn down
        stats = warm_stats()
        self.assertEqual(stats['sessions'], 0)
        self.assertEqual(stats['evictions'], 1)
        self.assertEqual(stats['cold_fallbacks'], 1)

    def test_stream_desync_evicts_and_falls_back_cold(self):
        # Finding #6 (confirmed live on northwind): a disturbed session serving a
        # stale turn must never return it as the answer — a CHANGE in the CLI's own
        # conversation id is the tell. Desync = poison: evict + one cold fallback.
        # Turn 1 LEARNS the identity (nothing to compare against yet, so a first
        # turn can never be a desync); turn 2 returns a different id and trips.
        self._install_factory(reply='warm-reply')
        runner, cold_calls = self._runner()
        first = runner.run_completion(prompt='p', system='s', model='m')
        self.assertEqual(first.text, 'warm-reply')  # identity established
        self.assertEqual(len(cold_calls), 0)

        client = self.created[0]
        client.cli_session_id = 'a-different-conversation'  # the disturbance
        client.reply = 'stale-ghost'
        result = runner.run_completion(prompt='p', system='s', model='m')
        self.assertEqual(result.text, 'COLD')  # never the stale ghost text
        self.assertEqual(len(cold_calls), 1)
        self.assertTrue(client.disconnected)  # poisoned session torn down
        stats = warm_stats()
        self.assertEqual(stats['evictions'], 1)
        self.assertEqual(stats['cold_fallbacks'], 1)

    def test_first_turn_cannot_desync_and_learns_the_conversation_id(self):
        # The bug this whole contract change fixes: comparing against the per-query
        # uuid we SEND (which the CLI never echoes) mismatched on every call and
        # silently degraded 100% of warm calls to cold. A first turn must simply
        # learn whatever id the CLI reports.
        self._install_factory(reply='warm-reply', result_session_id='cli-picked-this')
        runner, cold_calls = self._runner()
        result = runner.run_completion(prompt='p', system='s', model='m')
        self.assertEqual(result.text, 'warm-reply')  # NOT a cold fallback
        self.assertEqual(len(cold_calls), 0)
        stats = warm_stats()
        self.assertEqual(stats['cold_fallbacks'], 0)
        self.assertEqual(stats['evictions'], 0)
        # A second turn on the same (consistent) id keeps reusing the session.
        self.assertEqual(
            runner.run_completion(prompt='p2', system='s', model='m').text, 'warm-reply'
        )
        self.assertEqual(warm_stats()['hits'], 1)

    def test_connect_failure_falls_back_cold(self):
        self._install_factory(connect_error=RuntimeError('spawn failed'))
        runner, cold_calls = self._runner()
        result = runner.run_completion(prompt='p', system='s', model='m')
        self.assertEqual(result.text, 'COLD')
        self.assertEqual(len(cold_calls), 1)
        stats = warm_stats()
        self.assertEqual(stats['sessions'], 0)
        self.assertEqual(stats['cold_fallbacks'], 1)

    def test_stall_timeout_reraises_without_cold_fallback(self):
        saved = agent_sdk.COMPLETION_STALL_S
        agent_sdk.COMPLETION_STALL_S = 1
        self.addCleanup(setattr, agent_sdk, 'COMPLETION_STALL_S', saved)
        self._install_factory(receive_delay=30)  # mute stream → stall trip at ~1s
        runner, cold_calls = self._runner()
        with self.assertRaises(TimeoutError) as ctx:
            runner.run_completion(prompt='p', system='s', model='m')
        self.assertIn('stalled', str(ctx.exception))
        self.assertEqual(cold_calls, [])  # NO double retry on a stall
        stats = warm_stats()
        self.assertEqual(stats['cold_fallbacks'], 0)
        self.assertEqual(stats['evictions'], 1)  # but the session IS poisoned
        self.assertEqual(stats['sessions'], 0)


class WarmConcurrencyTest(_WarmBase):
    def test_concurrent_calls_serialize_single_flight(self):
        self._install_factory(receive_delay=0.05)
        runner, _ = self._runner()
        results = []
        errors = []

        def worker():
            try:
                results.append(runner.run_completion(prompt='p', system='s', model='m').text)
            except Exception as exc:  # noqa: BLE001 — surfaced via the errors list
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertEqual(errors, [])
        self.assertEqual(results, ['warm-reply', 'warm-reply'])
        # No overlapping query→receive window on any client that served a call.
        self.assertEqual(max(c.max_in_flight for c in self.created), 1)
        self.assertEqual(sum(len(c.session_ids) for c in self.created), 2)

    def test_recycle_while_in_flight_defers_teardown_and_never_freezes(self):
        # Recycle/evict must NOT stop the session loop under another thread's
        # in-flight completion: that freezes the caller's future (it would block
        # the full COMPLETION_TOTAL_S+300 backstop, then surface a bogus
        # TimeoutError that skips cold fallback). retire() defers teardown to the
        # in-flight run's finish — the run completes warm, THEN the old session
        # disconnects and its loop fully closes (no fd leak).
        os.environ['VARIC_WARM_SDK_MAX_CALLS'] = '1'
        self._install_factory(receive_delay=0.5)
        runner, cold_calls = self._runner()
        box = {}

        def worker():
            try:
                box['text'] = runner.run_completion(prompt='p1', system='s', model='m').text
            except Exception as exc:  # noqa: BLE001 — surfaced via the box
                box['err'] = exc

        t = threading.Thread(target=worker)
        t.start()
        for _ in range(200):  # wait until call 1 is genuinely in flight
            if self.created and self.created[0].in_flight:
                break
            time.sleep(0.01)
        else:
            self.fail('first call never went in flight')
        with agent_sdk._WARM_LOCK:
            old_session = next(iter(agent_sdk._WARM_SESSIONS.values()))

        # call_count == 1 == max-calls → this acquire recycles the session the
        # worker is STILL running on.
        r2 = runner.run_completion(prompt='p2', system='s', model='m')
        self.assertEqual(r2.text, 'warm-reply')

        t.join(10)
        self.assertFalse(t.is_alive(), 'in-flight call froze after the recycle')
        self.assertNotIn('err', box)
        self.assertEqual(box.get('text'), 'warm-reply')  # finished WARM, no error
        self.assertEqual(cold_calls, [])
        self.assertEqual(len(self.created), 2)

        # Deferred teardown ran on the run's exit: disconnected + loop closed.
        self.assertTrue(self.created[0].disconnected)
        for _ in range(100):
            if old_session._loop.is_closed():
                break
            time.sleep(0.01)
        self.assertTrue(old_session._loop.is_closed(), 'retired session leaked its event loop')

    def test_cancel_that_lands_before_the_submit_publishes_still_interrupts(self):
        # The reaper's window: cancel_inflight() sets the sticky flag and finds
        # `_inflight` still None (run() has passed its entry check but _submit has
        # not published the future yet), so its fut.cancel() has nothing to cancel.
        # Unless _submit re-reads the flag AFTER publishing, that cancel is DROPPED:
        # the losing lane keeps streaming tokens (real subscription cost) for the
        # full ceiling, and its evicted session can never be torn down because
        # retire() defers teardown to an unwind that now never comes.
        session = agent_sdk._WarmSDKSession(('k',), 99, _FakeWarmClient())
        self.addCleanup(session.close)

        async def _never():
            await asyncio.sleep(30)
            return 'STREAMED-ON-ANYWAY'

        session._cancelled = True  # exactly the state cancel_inflight() leaves
        session._inflight = None  # ...when it lands before the publish
        t0 = time.monotonic()
        with self.assertRaises(CancelledError):
            session._submit(_never(), 10, track=True)
        self.assertLess(
            time.monotonic() - t0, 5, 'the dropped cancel let the losing generation run on'
        )


if __name__ == '__main__':
    unittest.main()
