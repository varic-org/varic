"""The owned read-only loop on a model the catalog cannot price (an OpenRouter gateway id) is
costed at the USD the vendor reported it billed, every round summed; None when any round did
not say. A catalog-priced model keeps the catalog's number.

Split from test_review_vendor.py (the 500-line ceiling).

Run: cd services/runner && python3 -m pytest tests/test_review_vendor_cost.py -q
"""

import os
import subprocess
import tempfile
import unittest
from unittest import mock

from llm_core import vendor_tools as vt
from runner.tests.test_review_vendor import FINAL_MAP, OPENAI_MODEL, rvv

GATEWAY = 'openrouter/anthropic/x'
_READ = [{'id': 'c1', 'name': 'read_file', 'input': {'path': 'x.py'}}]


def _round(text, calls, cost, model=GATEWAY):
    return vt.RoundResult(
        text, calls, 'tool_use' if calls else 'end_turn', model,
        input_tokens=100, output_tokens=50, cost=cost,
    )  # fmt: skip


class ReportedCostTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='rvv-cost-')
        self.addCleanup(lambda: subprocess.run(['rm', '-rf', self.root], check=False))
        with open(os.path.join(self.root, 'x.py'), 'w') as f:
            f.write('the real content\n')

    def _cost(self, model, provider, *costs, creds=None):
        rounds = [
            _round('exploring', _READ, costs[0], model),
            _round(FINAL_MAP, [], costs[1], model),
        ]
        with mock.patch.object(vt, 'tool_round', side_effect=rounds):
            _, cost = rvv.run_readonly_stage(
                'map it',
                model,
                provider,
                self.root,
                creds or {'provider_keys': {provider: 'k'}},
                60,
            )
        return cost

    def test_an_unpriced_model_is_costed_at_the_billed_usd_of_every_round(self):
        self.assertAlmostEqual(self._cost(GATEWAY, 'openrouter', 0.001, 0.0025), 0.0035)

    def test_a_micro_cost_keeps_its_digits(self):
        self.assertEqual(self._cost(GATEWAY, 'openrouter', 0.00000315, 0), 3.15e-06)

    def test_a_round_that_did_not_report_makes_it_unknown(self):
        self.assertIsNone(self._cost(GATEWAY, 'openrouter', 0.001, None))

    def test_a_priced_model_keeps_the_catalogs_number(self):
        self.assertEqual(
            self._cost(OPENAI_MODEL, 'openai', 9.0, 9.0),
            self._cost(OPENAI_MODEL, 'openai', None, None),
        )

    def test_a_model_on_the_users_own_server_never_takes_a_reported_cost(self):
        server = {'base_url': 'https://varic.test/llm/endpoint', 'token': 'vjt_job',
                  'wire': 'chat-completions', 'execution_mode': 'cloud'}  # fmt: skip
        public = [(2, 1, 6, '', ('93.184.216.34', 443))]
        with mock.patch('socket.getaddrinfo', return_value=public):
            cost = self._cost(
                'endpoint/qwen3:8b', 'endpoint', 0.001, 0.002, creds={'endpoint': server}
            )
        self.assertIsNone(cost)


if __name__ == '__main__':
    unittest.main()
