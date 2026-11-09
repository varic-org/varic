"""The one price seam both planes bill through: a cache WRITE is 1.25x the input rate on
Anthropic (the 5-minute entry), a cache READ 0.1x, and a model with no such row bills at
the full input rate — conservative over-billing where the rate is unknown, never a
fabricated discount. Pinned on the caching PR's one live run so the panel's dollar figure
is the invoice's, not a rounding of it."""

import unittest
from decimal import Decimal

from llm_core.catalog import pricing


class CacheWriteRateTests(unittest.TestCase):
    def test_run_44_on_sonnet(self):
        got = pricing.compute_cost_usd(
            'claude-sonnet-4-6',
            6 + 8787 + 3090,
            226,
            cached_input_tokens=8787,
            cache_write_tokens=3090,
        )
        self.assertEqual(got, Decimal('0.0176316'))

    def test_a_write_is_one_and_a_quarter_input_tokens(self):
        plain = pricing.compute_cost_usd('claude-haiku-4-5', 1000, 0)
        written = pricing.compute_cost_usd('claude-haiku-4-5', 1000, 0, cache_write_tokens=1000)
        self.assertEqual(written, plain * Decimal('1.25'))

    def test_the_default_keeps_every_existing_call_byte_identical(self):
        self.assertEqual(
            pricing.compute_cost_usd('claude-sonnet-4-6', 1_000_000, 1_000_000), Decimal('18.00')
        )

    def test_a_model_without_a_write_row_bills_the_write_as_input(self):
        plain = pricing.compute_cost_usd('gpt-5.6-luna', 1000, 0)
        written = pricing.compute_cost_usd('gpt-5.6-luna', 1000, 0, cache_write_tokens=1000)
        self.assertEqual(written, plain)

    def test_every_anthropic_read_row_has_a_write_row(self):
        for model in pricing.MODEL_CACHE_READ_PRICING:
            if model.startswith('claude-'):
                self.assertEqual(
                    pricing.MODEL_CACHE_WRITE_PRICING[model],
                    pricing.MODEL_PRICING[model][0] * Decimal('1.25'),
                )


if __name__ == '__main__':
    unittest.main()
