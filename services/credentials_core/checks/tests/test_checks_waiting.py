"""Waiting on a server that says "wait" (E2), and Stop against a REAL silent socket (G2).

Run from services/:
    python -m unittest credentials_core.checks.tests.test_checks_waiting -v
"""

import threading
import time
import unittest

import httpx

from credentials_core import bounded, checks
from credentials_core.checks.context import LOADING, Stopped
from credentials_core.checks.fake_servers_harness import FakeServer, OverHttp, serving


def _rows(report):
    return {r['id']: r for r in report['rows']}


class AServerStillLoadingTheModel(unittest.TestCase):
    def test_503_with_retry_after_is_waited_out_and_the_check_passes(self):
        fake, refused, notes = FakeServer(), [], []

        def handler(request):
            if request.method == 'POST' and b'ready' in request.content and len(refused) < 2:
                refused.append(1)
                return httpx.Response(503, headers={'retry-after': '0'}, json={'error': 'loading'})
            return fake(request)

        ctx = checks.Ctx('http://localhost:11434', '', private_ok=True, kit=checks.plain(),
                         on_wait=notes.append)  # fmt: skip
        with serving(handler):
            report = checks.run(ctx)
        self.assertEqual(_rows(report)['plain_reply']['status'], 'passed')
        self.assertEqual(len(refused), 2)
        self.assertIn(LOADING, notes)
        self.assertEqual(notes[-1], '')

    def test_a_5xx_that_says_loading_is_waited_on_too(self):
        fake, seen = FakeServer(), []

        def handler(request):
            if request.method == 'POST' and b'ready' in request.content and not seen:
                seen.append(1)
                return httpx.Response(500, json={'error': 'model is loading'})
            return fake(request)

        with serving(handler):
            report = checks.run(
                checks.Ctx('http://localhost:11434', '', private_ok=True, kit=checks.plain())
            )
        self.assertEqual(_rows(report)['plain_reply']['status'], 'passed')

    def test_a_server_that_never_stops_saying_wait_fails_inside_the_clock(self):
        fake = FakeServer()

        def handler(request):
            if request.method == 'POST' and b'ready' in request.content:
                return httpx.Response(429, headers={'retry-after': '1'}, json={})
            return fake(request)

        ctx = checks.Ctx('http://localhost:11434', '', private_ok=True, kit=checks.plain(),
                         until=time.monotonic() + 3)  # fmt: skip
        start = time.monotonic()
        with serving(handler):
            report = checks.run(ctx)
        self.assertLess(time.monotonic() - start, 6)
        r = _rows(report)['plain_reply']
        self.assertEqual(r['status'], 'failed')
        self.assertIn('never answered', r['reason'])


class StopAgainstARealSilentSocket(unittest.TestCase):
    """Not a mock: a real loopback server that answers the listing and then never answers a
    POST. Stop must end the run within seconds, and the request thread must end with it."""

    def test_stop_during_the_connect_stage_ends_in_under_five_seconds(self):
        release = threading.Event()
        self.addCleanup(release.set)
        fake, posted = FakeServer(), []

        def handler(request):
            if request.method == 'POST':
                posted.append(time.monotonic())
                release.wait(60)
            return fake(request)

        with OverHttp(handler) as server:
            ctx = checks.Ctx(server.url, '', private_ok=True, kit=checks.plain(),
                             cancelled=lambda: bool(posted) and time.monotonic() - posted[0] > 0.5)  # fmt: skip
            before = threading.active_count()
            start = time.monotonic()
            report = checks.run(ctx)
            took = time.monotonic() - start
            # The request's own thread ends too: closing its client ended the read.
            for _ in range(40):
                if threading.active_count() <= before + 1:
                    break
                time.sleep(0.1)
        self.assertLess(took, 5)
        self.assertEqual(report['verdict'], checks.STOPPED_VERDICT)
        r = _rows(report)
        self.assertEqual(r['wire']['reason'], 'Stopped')
        self.assertLessEqual(threading.active_count(), before + 1)

    def test_after_stop_the_abandoned_worker_opens_no_new_client(self):
        # Review #942 (4): Stop closed the open clients and left the daemon worker free to
        # open new ones on a server a new run may already be testing.
        go, finished, outcome = threading.Event(), threading.Event(), []

        def fn():
            go.wait(5)
            try:
                outcome.append(bounded.client(1))
            except Stopped:
                outcome.append('refused')
            finally:
                finished.set()

        ctx = checks.Ctx('http://127.0.0.1:9', '', private_ok=True, kit=checks.plain(),
                         cancelled=lambda: True)  # fmt: skip
        with self.assertRaises(Stopped):
            ctx.watched(fn)
        go.set()
        self.assertTrue(finished.wait(5))
        self.assertEqual(outcome, ['refused'])


if __name__ == '__main__':
    unittest.main()
