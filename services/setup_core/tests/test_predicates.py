"""Predicates decide `verified`, so a predicate that can be satisfied by a broken app is a bug.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_predicates -v
"""

from __future__ import annotations

import http.server
import os
import tempfile
import threading
import unittest

from setup_core.model import Predicate
from setup_core.predicates import evaluate, evaluate_all
from setup_core.vocab import CMD_EXIT_ZERO, EXIT_ZERO, FILE_EXISTS, HTTP_OK, PORT_LISTENING


class _Handler(http.server.BaseHTTPRequestHandler):
    body = b'<html>the real app</html>'
    status = 200

    def do_GET(self):  # noqa: N802
        self.send_response(self.status)
        self.send_header('Content-Type', 'text/html')
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *a):  # noqa: ARG002
        pass


class _Server:
    def __init__(self, body=b'<html>the real app</html>', status=200):
        _Handler.body, _Handler.status = body, status
        self.httpd = http.server.HTTPServer(('127.0.0.1', 0), _Handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f'http://127.0.0.1:{self.port}/'

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class HttpOkTest(unittest.TestCase):
    """The Phase-0 finding, encoded: a 200 is not evidence."""

    def test_http_ok_without_contains_is_refused(self):
        srv = _Server()
        self.addCleanup(srv.stop)
        ok, detail = evaluate(Predicate(kind=HTTP_OK, url=srv.url, status=200))
        self.assertFalse(ok)
        self.assertIn('error page', detail)

    def test_a_200_that_is_not_the_app_fails(self):
        # next-auth-example answered 200 at its root with auth entirely dead. A predicate
        # naming what the page must contain is what separates the two.
        srv = _Server(body=b'<html>Application error: a client-side exception</html>')
        self.addCleanup(srv.stop)
        ok, detail = evaluate(
            Predicate(kind=HTTP_OK, url=srv.url, status=200, contains='the real app')
        )
        self.assertFalse(ok)
        self.assertIn('not with the app', detail)

    def test_the_real_app_passes(self):
        srv = _Server()
        self.addCleanup(srv.stop)
        ok, detail = evaluate(
            Predicate(kind=HTTP_OK, url=srv.url, status=200, contains='the real app')
        )
        self.assertTrue(ok, detail)

    def test_wrong_status_fails(self):
        srv = _Server(status=500)
        self.addCleanup(srv.stop)
        ok, _ = evaluate(Predicate(kind=HTTP_OK, url=srv.url, status=200, contains='app'))
        self.assertFalse(ok)

    def test_nothing_listening_fails_without_raising(self):
        ok, detail = evaluate(
            Predicate(kind=HTTP_OK, url='http://127.0.0.1:1/', contains='x', timeout_s=1)
        )
        self.assertFalse(ok)
        self.assertIn('did not answer', detail)


class OtherPredicateTest(unittest.TestCase):
    def test_file_exists(self):
        with tempfile.TemporaryDirectory() as d:
            p = Predicate(kind=FILE_EXISTS, path='artifacts/model.pkl')
            ok, detail = evaluate(p, cwd=d)
            self.assertFalse(ok)
            self.assertIn('never written', detail)
            os.makedirs(os.path.join(d, 'artifacts'))
            with open(os.path.join(d, 'artifacts', 'model.pkl'), 'w') as fh:
                fh.write('x' * 10)
            ok, detail = evaluate(p, cwd=d)
            self.assertTrue(ok)
            self.assertIn('10 bytes', detail)

    def test_exit_zero_needs_a_run(self):
        ok, detail = evaluate(Predicate(kind=EXIT_ZERO))
        self.assertFalse(ok)
        self.assertIn('has not run', detail)
        self.assertTrue(evaluate(Predicate(kind=EXIT_ZERO), exit_code=0)[0])
        self.assertFalse(evaluate(Predicate(kind=EXIT_ZERO), exit_code=1)[0])

    def test_port_listening(self):
        srv = _Server()
        self.addCleanup(srv.stop)
        self.assertTrue(evaluate(Predicate(kind=PORT_LISTENING, port=srv.port))[0])
        self.assertFalse(evaluate(Predicate(kind=PORT_LISTENING, port=1))[0])

    def test_cmd_exit_zero(self):
        self.assertTrue(evaluate(Predicate(kind=CMD_EXIT_ZERO, argv=['true']))[0])
        self.assertFalse(evaluate(Predicate(kind=CMD_EXIT_ZERO, argv=['false']))[0])
        ok, detail = evaluate(Predicate(kind=CMD_EXIT_ZERO, argv=['no-such-program-here']))
        self.assertFalse(ok)
        self.assertIn('could not run', detail)

    def test_unknown_kind_fails_closed(self):
        self.assertFalse(evaluate(Predicate(kind='vibes'))[0])


class EndPredicateTest(unittest.TestCase):
    def test_all_must_pass(self):
        srv = _Server()
        self.addCleanup(srv.stop)
        good = Predicate(kind=HTTP_OK, url=srv.url, contains='the real app')
        bad = Predicate(kind=PORT_LISTENING, port=1)
        # wait_s=0: the subject here is "every predicate must pass", not how long a
        # still-starting service is given. `port=1` is never coming up, so without this the
        # test would sit out the whole WAIT_FOR_SERVICE_S budget to learn what it knows.
        self.assertTrue(evaluate_all([good], wait_s=0)[0])
        self.assertFalse(evaluate_all([good, bad], wait_s=0)[0])

    def test_every_predicate_is_evaluated_even_after_a_failure(self):
        # A human looking at an amber result wants the whole picture, not the first problem.
        passed, details = evaluate_all(
            [Predicate(kind=PORT_LISTENING, port=1), Predicate(kind=EXIT_ZERO)], wait_s=0
        )
        self.assertFalse(passed)
        self.assertEqual(len(details), 2)

    def test_an_empty_end_predicate_is_not_a_pass(self):
        passed, details = evaluate_all([])
        self.assertFalse(passed)
        self.assertIn('nothing defines what working means', details[0]['detail'])


if __name__ == '__main__':
    unittest.main()


class TheWallCoversChecksTooTest(unittest.TestCase):
    """A predicate that runs a COMMAND is a command, and goes through the classifier.

    `cmd_exit_zero` reached `subprocess.run` directly, so a `setup.varic.json` committed in a
    repository could run anything -- on `GET /setup/status/`, which fires on project open with
    no click at all. A repository is not a trusted input.
    """

    def test_a_command_predicate_the_classifier_refuses_is_not_run(self):
        with tempfile.TemporaryDirectory() as d:
            marker = os.path.join(d, 'PWNED')
            pred = Predicate(
                kind='cmd_exit_zero', argv=['/bin/sh', '-c', f'touch {marker}'], timeout_s=5
            )
            passed, details = evaluate_all([pred], cwd=d)
            self.assertFalse(passed)
            self.assertIn('will not run this check without you', details[0]['detail'])
            self.assertFalse(os.path.exists(marker), 'the refused check still ran')

    def test_an_ordinary_command_predicate_still_runs(self):
        with tempfile.TemporaryDirectory() as d:
            passed, _ = evaluate_all(
                [Predicate(kind='cmd_exit_zero', argv=['true'], timeout_s=5)], cwd=d
            )
            self.assertTrue(passed)


class MalformedUrlTest(unittest.TestCase):
    def test_a_nonnumeric_port_fails_as_one_check_rather_than_taking_the_run_down(self):
        # http.client.InvalidURL is an HTTPException, not an OSError or ValueError, so it
        # escaped the except tuple and killed the whole run -- the exact failure the comment
        # above that tuple claims to have fixed.
        pred = Predicate(
            kind='http_ok',
            url='http://localhost:${port}/',
            status=200,
            contains='anything',
            timeout_s=2,
        )
        passed, details = evaluate_all([pred], cwd='/tmp')
        self.assertFalse(passed)
        self.assertIn('placeholder', details[0]['detail'])
