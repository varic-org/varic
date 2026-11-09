"""A service that is still starting is not a service that failed.

WHY THIS SUITE EXISTS — a real report, 2026-09-21. Setup ran, the dev server came up, the
user watched their app load in a browser — and varic said:

    http://localhost:5173/ did not answer (URLError)
    Nothing was saved — varic only records a setup it has seen work.

`evaluate_all` probed ONCE, about ten milliseconds after the last step returned, and a Vite
cold start takes seconds. `timeout_s` did not help: it is the per-REQUEST timeout, and a
connection refused fails instantly no matter how long you are willing to wait for a reply.

So the one promise the feature makes — "varic only records a setup it has seen work" — was
being broken in the direction nobody checks: it had seen it work, and threw the evidence away.
`Step.readiness` existed in the model for exactly this and was read by NOTHING; the only test
on it pinned that it round-TRIPS, never that it is awaited.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_predicates_wait -v
"""

from __future__ import annotations

import http.server
import threading
import time
import unittest

from setup_core.model import Predicate
from setup_core.predicates import evaluate_all
from setup_core.vocab import HTTP_OK, PORT_LISTENING


def _free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class _Slow(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.end_headers()
        self.wfile.write(b'<div id="root">the real app</div>')

    def log_message(self, *a):  # noqa: ARG002
        pass


class SlowBootTest(unittest.TestCase):
    """The app comes up AFTER the steps finish — the ordinary case for a dev server."""

    def setUp(self):
        self.port = _free_port()
        self.httpd = None
        self.started = threading.Event()

    def tearDown(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()

    def _boot_after(self, delay: float):
        def run():
            time.sleep(delay)
            self.httpd = http.server.HTTPServer(('127.0.0.1', self.port), _Slow)
            self.started.set()
            self.httpd.serve_forever()

        threading.Thread(target=run, daemon=True).start()

    def test_http_ok_waits_for_a_server_that_is_still_starting(self):
        """THE REPORTED BUG. A 1.5s boot must not be reported as a failure."""
        self._boot_after(1.5)
        pred = Predicate(
            kind=HTTP_OK,
            url=f'http://127.0.0.1:{self.port}/',
            contains='the real app',
            status=200,
        )
        passed, details = evaluate_all([pred], wait_s=8.0)
        self.assertTrue(passed, details)

    def test_port_listening_waits_too(self):
        """Same class: the port is not open YET."""
        self._boot_after(1.5)
        pred = Predicate(kind=PORT_LISTENING, port=self.port)
        passed, details = evaluate_all([pred], wait_s=8.0)
        self.assertTrue(passed, details)

    def test_a_server_that_never_comes_up_still_fails(self):
        """The fix must not turn every failure into a pass — it bounds the wait."""
        pred = Predicate(
            kind=HTTP_OK, url=f'http://127.0.0.1:{self.port}/', contains='x', status=200
        )
        t0 = time.time()
        passed, details = evaluate_all([pred], wait_s=1.0)
        self.assertFalse(passed)
        self.assertLess(time.time() - t0, 6.0, 'the wait must be bounded')

    def test_the_failure_says_it_waited(self):
        """'did not answer' reads like an instant verdict and sent the user hunting a
        network fault. It must say how long it actually waited."""
        pred = Predicate(
            kind=HTTP_OK, url=f'http://127.0.0.1:{self.port}/', contains='x', status=200
        )
        _, details = evaluate_all([pred], wait_s=1.0)
        detail = details[0]['detail']
        # Not a literal string match: what must survive is that the sentence reports the
        # WAIT, so a reader knows varic gave the app time rather than glancing once.
        self.assertRegex(detail, r'\d+s later', detail)

    def test_a_healthy_setup_pays_no_waiting_cost(self):
        """The common case must stay instant: everything already up returns at once."""
        self._boot_after(0.0)
        self.assertTrue(self.started.wait(5.0))
        time.sleep(0.2)
        pred = Predicate(
            kind=HTTP_OK,
            url=f'http://127.0.0.1:{self.port}/',
            contains='the real app',
            status=200,
        )
        t0 = time.time()
        passed, details = evaluate_all([pred], wait_s=30.0)
        self.assertTrue(passed, details)
        self.assertLess(time.time() - t0, 2.0, 'a passing check must not sit out the wait')

    def test_one_shared_deadline_across_many_predicates(self):
        """`evaluate_all` checks EVERY predicate even after a failure, on purpose. With a
        per-predicate wait, three dead checks would cost three full waits. The budget is
        shared, so the set is bounded by one deadline."""
        preds = [
            Predicate(kind=HTTP_OK, url=f'http://127.0.0.1:{self.port}/', contains='x'),
            Predicate(kind=PORT_LISTENING, port=self.port),
            Predicate(kind=HTTP_OK, url=f'http://127.0.0.1:{self.port}/other', contains='y'),
        ]
        t0 = time.time()
        passed, details = evaluate_all(preds, wait_s=1.0)
        elapsed = time.time() - t0
        self.assertFalse(passed)
        self.assertEqual(len(details), 3, 'every predicate still reports')
        self.assertLess(elapsed, 6.0, f'shared deadline, not 3x: took {elapsed:.1f}s')


class TerminalFailureTest(unittest.TestCase):
    """Waiting is for things that can change. These cannot, and must not cost the budget.

    This is not hypothetical: adding the wait made `MalformedUrlTest` take 60 SECONDS,
    because a url with an unresolved `${port}` was retried for the whole budget to keep
    learning it was still malformed. The existing suite caught it by getting slow — a
    failure mode no assertion was looking for.
    """

    def test_an_unresolved_placeholder_does_not_wait(self):
        pred = Predicate(kind=HTTP_OK, url='http://localhost:${port}/', contains='x', status=200)
        t0 = time.time()
        passed, details = evaluate_all([pred], wait_s=30.0)
        elapsed = time.time() - t0
        self.assertFalse(passed)
        self.assertLess(elapsed, 3.0, f'a placeholder is terminal, waited {elapsed:.1f}s')
        self.assertIn('placeholder', details[0]['detail'])

    def test_a_malformed_url_does_not_wait(self):
        pred = Predicate(kind=HTTP_OK, url='http://localhost:notaport/', contains='x')
        t0 = time.time()
        passed, _ = evaluate_all([pred], wait_s=30.0)
        elapsed = time.time() - t0
        self.assertFalse(passed)
        self.assertLess(elapsed, 3.0, f'a malformed url is terminal, waited {elapsed:.1f}s')

    def test_a_terminal_failure_is_not_described_as_having_waited(self):
        """Saying "still not up 30s later" about a url that was never askable would be a
        lie about what varic did."""
        pred = Predicate(kind=HTTP_OK, url='http://localhost:${port}/', contains='x')
        _, details = evaluate_all([pred], wait_s=30.0)
        self.assertNotIn('later', details[0]['detail'], details[0]['detail'])


if __name__ == '__main__':
    unittest.main()
