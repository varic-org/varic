"""A unit's runner whose project token was rotated while it ran starts again on the new token.

Run: PYTHONPATH=services python -m unittest host_agent.tests.test_runner_child_2 -v"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from host_agent import runner_child
from host_agent.tests.test_runner_child import RUNNER_TOKEN, TICKET, ChildCase, FakeClient

NEW_TOKEN = 'rt_rotated_runner_token'

# Refused (exit 3, as `runner/session_mode.py` exits on a 401) while it holds the old token.
ROTATED = f"""
import os, sys, time
out = sys.argv[2]
with open(os.path.join(out, 'tokens'), 'a') as fh:
    fh.write(os.environ['VARIC_RUNNER_TOKEN'] + '\\n')
sys.exit(3 if os.environ['VARIC_RUNNER_TOKEN'] == {RUNNER_TOKEN!r} else 0)
"""


class RotatingClient(FakeClient):
    def __init__(self, tokens):
        super().__init__()
        self.tokens = list(tokens)

    def runner_token(self, work_id):
        grant = super().runner_token(work_id)
        grant['runner_token'] = self.tokens.pop(0) if len(self.tokens) > 1 else self.tokens[0]
        return grant


class TokenRotatedTest(ChildCase):
    def setUp(self):
        super().setUp()
        with open(self.stub, 'w') as fh:
            fh.write(ROTATED)

    def run_unit(self, client):
        sup = runner_child.Supervisor(self.cfg(), client, self.launcher('x'))
        sup.spawn(dict(TICKET))
        self.until(lambda: client.results, sup)
        with open(os.path.join(self.out, 'tokens')) as fh:
            return sup, fh.read().split()

    def test_a_rotated_token_restarts_the_runner_on_the_new_one(self):
        sup, seen = self.run_unit(RotatingClient([RUNNER_TOKEN, NEW_TOKEN]))
        self.assertEqual(seen, [RUNNER_TOKEN, NEW_TOKEN])
        _wid, payload = sup.client.results[0]
        self.assertTrue(payload['ok'], payload)
        self.assertEqual(len(sup.client.results), 1, 'the refused first run was reported')
        self.assertFalse(sup.children)

    def test_an_unchanged_token_is_reported_not_retried(self):
        sup, seen = self.run_unit(RotatingClient([RUNNER_TOKEN]))
        self.assertEqual(seen, [RUNNER_TOKEN])
        _wid, payload = sup.client.results[0]
        self.assertFalse(payload['ok'])
        self.assertEqual(payload['exit_code'], runner_child.TOKEN_REFUSED)


if __name__ == '__main__':
    unittest.main()
