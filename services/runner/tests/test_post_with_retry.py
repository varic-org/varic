"""Unit tests for runner._post_with_retry and the job heartbeat loop — the
verified-delivery POSTs the job-completion guarantee rests on.
Run: python runner/tests/test_post_with_retry.py  (or python -m unittest runner.tests.test_post_with_retry)

unittest.TestCase, not module functions: the runner gate collects TestCases only — the
function-style original ran under NOTHING (`-m unittest` collected 0 tests), so the
pins here never executed in CI.

These do NOT hit the network: requests.post and time.sleep are monkeypatched — on
`post_retry`, the seam module whose globals the bodies actually read (they moved out of
main.py 2026-08-29; patching main's copies would pin nothing, the exact trap the
rulebook's late-binding lesson documents).
"""

import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
try:
    import main as rm  # when run from runner/
except ImportError:
    from runner import main as rm

import requests

_mod = rm._post_retry_mod  # post_retry, via main's seam — one identity either way


class _Resp:
    def __init__(self, status_code, headers=None):
        self.status_code = status_code
        self.headers = headers or {}


class _Patch:
    """Swap post_retry's requests.post and time.sleep; record calls; restore on exit."""

    def __init__(self, side_effects):
        self._side_effects = list(side_effects)
        self.post_calls = 0
        self.sleeps = []
        self.sent = []  # (url, json) per POST

    def __enter__(self):
        self._orig_post = _mod.requests.post
        self._orig_sleep = _mod.time.sleep

        def fake_post(url, json=None, headers=None, timeout=None):
            i = self.post_calls
            self.post_calls += 1
            self.sent.append((url, json))
            eff = self._side_effects[i]
            if isinstance(eff, Exception):
                raise eff
            return eff if isinstance(eff, _Resp) else _Resp(eff)

        _mod.requests.post = fake_post
        _mod.time.sleep = lambda s: self.sleeps.append(s)
        return self

    def __exit__(self, *a):
        _mod.requests.post = self._orig_post
        _mod.time.sleep = self._orig_sleep
        return False


class PostWithRetryTests(unittest.TestCase):
    def test_first_try_2xx_no_sleep(self):
        with _Patch([200]) as p:
            self.assertIs(rm._post_with_retry('u', {}, {}), True)
            self.assertEqual(p.post_calls, 1)
            self.assertEqual(p.sleeps, [])  # success first try → never slept

    def test_500_then_200_retries_and_succeeds(self):
        with _Patch([500, 200]) as p:
            self.assertIs(rm._post_with_retry('u', {}, {}), True)
            self.assertEqual(p.post_calls, 2)
            self.assertEqual(len(p.sleeps), 1)  # slept once between the two attempts

    def test_exhausts_exactly_attempts_then_false(self):
        # All 5 attempts return 500 → False, exactly `attempts` posts, no sleep after last.
        with _Patch([500] * 5) as p:
            self.assertIs(rm._post_with_retry('u', {}, {}, attempts=5), False)
            self.assertEqual(p.post_calls, 5)
            self.assertEqual(len(p.sleeps), 4)  # sleep between attempts, NOT after the final one

    def test_connection_error_is_retried_not_raised(self):
        err = requests.exceptions.ConnectionError('boom')
        with _Patch([err, err, 200]) as p:
            self.assertIs(rm._post_with_retry('u', {}, {}), True)  # must not raise out
            self.assertEqual(p.post_calls, 3)

    def test_timeout_is_retried_not_raised(self):
        err = requests.exceptions.Timeout('slow')
        with _Patch([err] * 3) as p:
            self.assertIs(rm._post_with_retry('u', {}, {}, attempts=3), False)
            self.assertEqual(p.post_calls, 3)

    def test_2xx_any_body_counts_as_success(self):
        # 204 No Content (the real endpoint returns 200/None) must still be success.
        with _Patch([204]) as p:
            self.assertIs(rm._post_with_retry('u', {}, {}), True)
            self.assertEqual(p.post_calls, 1)

    def test_404_retries_full_budget(self):
        # Documented behavior: a permanent 404 is retried the full budget (acceptable,
        # but noted). Asserting current behavior so a future change is intentional.
        with _Patch([404] * 5) as p:
            self.assertIs(rm._post_with_retry('u', {}, {}, attempts=5), False)
            self.assertEqual(p.post_calls, 5)

    def test_non_connection_requests_error_is_caught_not_raised(self):
        # Regression: a ChunkedEncodingError (and other RequestException subtypes that
        # are NOT ConnectionError/Timeout) must be retried, never raised out — else it
        # escapes Phase 1 and wedges the job 'running'. This is the failure CLASS the
        # whole fix exists to kill.
        err = requests.exceptions.ChunkedEncodingError('truncated')
        with _Patch([err, err, 200]) as p:
            self.assertIs(rm._post_with_retry('u', {}, {}), True)  # must not raise
            self.assertEqual(p.post_calls, 3)
        # And on permanent failure it returns False loudly, never raises.
        with _Patch([requests.exceptions.RequestException('generic')] * 3) as p:
            self.assertIs(rm._post_with_retry('u', {}, {}, attempts=3), False)
            self.assertEqual(p.post_calls, 3)

    def test_409_is_terminal_no_retry(self):
        # 409 = the server says this job's lease was lost (the reaper requeued it while
        # this runner was dark). It is deterministic — retrying cannot succeed and only
        # delays the batch by the full backoff budget — so the runner abandons the
        # delivery immediately: one POST, False, no sleep, and the caller's existing
        # False-handling (log + continue) is the graceful abandon.
        with _Patch([409]) as p:
            self.assertIs(rm._post_with_retry('u', {}, {}), False)
            self.assertEqual(p.post_calls, 1)
            self.assertEqual(p.sleeps, [])

    def test_backoff_is_capped_at_30s(self):
        # With many attempts, the sleep value must never exceed 30s (cap), so the run
        # loop can't hang for minutes on a single wedged completion.
        with _Patch([500] * 12) as p:
            rm._post_with_retry('u', {}, {}, attempts=12)
            self.assertTrue(p.sleeps, 'expected sleeps')
            self.assertLessEqual(max(p.sleeps), 30.0, f'backoff exceeded cap: {max(p.sleeps)}')

    def test_a_503_that_names_retry_after_is_not_retried_sooner(self):
        # The desktop backend answers a request that lost the wait for SQLite's one writer
        # with 503 + Retry-After. The first backoff is 1-2s; the server asked for 7.
        with _Patch([_Resp(503, {'Retry-After': '7'}), 200]) as p:
            self.assertIs(rm._post_with_retry('u', {}, {}), True)
            self.assertEqual(p.sleeps, [7.0])
        # Never past the cap, and a value that is not seconds falls back to the backoff.
        with _Patch([_Resp(503, {'Retry-After': '900'}), 200]) as p:
            rm._post_with_retry('u', {}, {})
            self.assertEqual(p.sleeps, [30.0])
        with _Patch([_Resp(503, {'Retry-After': 'Wed, 21 Oct 2026 07:28:00 GMT'}), 200]) as p:
            rm._post_with_retry('u', {}, {})
            self.assertLess(p.sleeps[0], 2.01)


class ResultsThatCannotBeRecomputedTests(unittest.TestCase):
    """A scan result is a paid model run and a merge-op outcome is git work already done.
    Both were sent once with the status ignored: one busy moment on the backend lost the
    result and the 15-minute lease bought the whole thing again."""

    def test_a_scan_result_posted_into_a_busy_backend_is_delivered(self):
        busy = _Resp(503, {'Retry-After': '2'})
        with _Patch([requests.exceptions.ReadTimeout('held'), busy, 200]) as p:
            rm._post_scan_result('http://b', {}, 's1', ok=True, head_commit='abc', system_md='# r')
            self.assertEqual(p.post_calls, 3)
            urls = {url for url, _ in p.sent}
            self.assertEqual(urls, {'http://b/api/devtools/runner/scan-result/'})
            bodies = [body for _, body in p.sent]
            self.assertEqual(bodies[0], bodies[2])
            self.assertEqual(
                (bodies[2]['scan_id'], bodies[2]['ok'], bodies[2]['system_md']), ('s1', True, '# r')
            )

    def test_a_scan_result_the_backend_already_took_ends_the_retry(self):
        # The first POST landed but its answer was lost; the repeat is answered 409.
        with _Patch([requests.exceptions.ReadTimeout('held'), 409]) as p:
            rm._post_scan_result('http://b', {}, 's1', ok=True, system_md='# r')
            self.assertEqual(p.post_calls, 2)

    def test_a_scan_result_that_never_lands_does_not_raise(self):
        with _Patch([500] * 5) as p:
            rm._post_scan_result('http://b', {}, 's1', ok=False, error='boom')
            self.assertEqual(p.post_calls, 5)

    def test_a_merge_op_outcome_posted_into_a_busy_backend_is_delivered(self):
        with _Patch([_Resp(503, {'Retry-After': '2'}), 200]) as p:
            rm._post_merge_op_result(
                'http://b', {}, 4, 'ship', {'outcome': 'shipped', 'last_main_sha': 'abc'}
            )
            self.assertEqual(p.post_calls, 2)
            url, body = p.sent[-1]
            self.assertEqual(url, 'http://b/api/devtools/runner/merge-op-result/')
            self.assertEqual((body['stream_id'], body['outcome']), (4, 'shipped'))


class _NoWaitStop:
    """A stop 'event' whose wait() returns immediately: False for `rounds` calls
    (keep looping, no real sleep), then True (stop)."""

    def __init__(self, rounds):
        self.rounds = rounds
        self.calls = 0

    def wait(self, timeout=None):
        self.calls += 1
        return self.calls > self.rounds


class HeartbeatLoopTests(unittest.TestCase):
    """The heartbeat loop's lease-lost handling: a 409 means the server reaper
    requeued this batch's jobs — nothing this runner produces will be recorded, so
    the loop must say so loudly, flag the batch (the between-cells check in
    run_chain stops starting new cells), and stop heartbeating a dead lease."""

    def test_409_sets_lease_lost_and_stops_the_loop(self):
        lease_lost = threading.Event()
        with _Patch([409]) as p:
            _mod._heartbeat_loop('u', {}, _NoWaitStop(rounds=5), lease_lost, job_id=7)
            self.assertEqual(p.post_calls, 1, 'kept heartbeating a dead lease')
        self.assertTrue(lease_lost.is_set(), 'lease loss never flagged to the batch')

    def test_2xx_keeps_looping_and_never_flags(self):
        lease_lost = threading.Event()
        with _Patch([200, 200, 200]) as p:
            _mod._heartbeat_loop('u', {}, _NoWaitStop(rounds=3), lease_lost, job_id=7)
            self.assertEqual(p.post_calls, 3)
        self.assertFalse(lease_lost.is_set())

    def test_network_errors_stay_silent_and_harmless(self):
        # Wifi drops must neither crash the thread nor flag lease loss.
        lease_lost = threading.Event()
        err = requests.exceptions.ConnectionError('offline')
        with _Patch([err, err]) as p:
            _mod._heartbeat_loop('u', {}, _NoWaitStop(rounds=2), lease_lost, job_id=7)
            self.assertEqual(p.post_calls, 2)
        self.assertFalse(lease_lost.is_set())


if __name__ == '__main__':
    unittest.main()
