"""`login_ok` waits for an app that is still starting, and never for a verdict.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_login_waits -v
"""

from __future__ import annotations

import unittest
from unittest import mock

from setup_core import predicates
from setup_core.model import Predicate

URL = 'http://localhost:5175/api/devtools/login/'


def _check():
    return [Predicate.from_dict({'kind': 'login_ok', 'login_url': URL})]


class LoginWaitsTest(unittest.TestCase):
    def _run(self, answers):
        seq = iter(answers)
        calls = []

        def fake(pred, env, **kw):
            calls.append(1)
            return next(seq)

        with mock.patch.object(predicates, 'login_ok', side_effect=fake):
            ok, details = predicates.evaluate_all(_check(), wait_s=10)
        return ok, details, len(calls)

    def test_a_proxy_502_while_the_app_boots_is_waited_out(self):
        ok, details, n = self._run([
            (False, f'{URL} refused the test login (502)', ''),
            (False, f'{URL} did not answer (URLError: [Errno 111] Connection refused)', ''),
            (True, 'signed in as the test login', ''),
        ])  # fmt: skip
        self.assertTrue(ok, details)
        self.assertEqual(n, 3)

    def test_a_wrong_password_is_a_verdict_not_retried(self):
        ok, details, n = self._run([
            (False, f'{URL} refused the test login: it showed the sign-in form again', ''),
        ])  # fmt: skip
        self.assertFalse(ok)
        self.assertEqual(n, 1)

    def test_a_401_is_a_verdict_not_retried(self):
        ok, _, n = self._run([(False, f'{URL} refused the test login (401)', '')])
        self.assertFalse(ok)
        self.assertEqual(n, 1)


if __name__ == '__main__':
    unittest.main()
