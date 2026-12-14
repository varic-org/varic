"""A BYOK OpenRouter call through the relay is priced whole: OpenRouter's fee (`usage.cost`)
plus what the upstream vendor billed (`usage.cost_details.upstream_inference_cost`). Either
one that is not a price leaves the call unpriced, never priced at OpenRouter's fee alone.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_llm_usage_byok
"""

import json

from django.test import SimpleTestCase

from boxlink.llm_usage import Tap


def tapped(usage):
    tap = Tap('application/json')
    tap.feed(json.dumps({'model': 'qwen/qwen3.7-flash', 'usage': usage}).encode())
    tap.usage()
    return tap.cost


class AByokCallIsPricedWhole(SimpleTestCase):
    def test_openrouters_fee_plus_what_the_upstream_vendor_billed(self):
        usage = {'prompt_tokens': 10, 'cost': 0.0001, 'is_byok': True,
                 'cost_details': {'upstream_inference_cost': 0.002}}  # fmt: skip
        self.assertAlmostEqual(tapped(usage), 0.0021)
        self.assertEqual(tapped({'prompt_tokens': 10, 'cost': 0.0001}), 0.0001)

    def test_a_byok_call_with_no_upstream_price_is_unknown(self):
        for details in ({}, {'upstream_inference_cost': None}, {'upstream_inference_cost': -1},
                        {'upstream_inference_cost': float('nan')}):  # fmt: skip
            with self.subTest(details=details):
                usage = {'prompt_tokens': 10, 'cost': 0.0001, 'is_byok': True,
                         'cost_details': details}  # fmt: skip
                self.assertIsNone(tapped(usage))

    def test_a_cost_that_is_not_a_price_is_unknown(self):
        for cost in (True, float('inf'), -0.5, '0.1'):
            with self.subTest(cost=cost):
                self.assertIsNone(tapped({'prompt_tokens': 10, 'cost': cost}))
