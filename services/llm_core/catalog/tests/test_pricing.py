"""The one price seam both planes bill through: a cache WRITE is 1.25x the input rate on
Anthropic (the 5-minute entry), a cache READ 0.1x, and a model with no such row bills at
the full input rate — conservative over-billing where the rate is unknown, never a
fabricated discount. Pinned on the caching PR's one live run so the panel's dollar figure
is the invoice's, not a rounding of it."""

import unittest
from datetime import date
from decimal import Decimal
from unittest import mock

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


class APriceChangesOnItsDay(unittest.TestCase):
    def cost(self, model, day):
        with mock.patch.object(pricing, '_today', return_value=day):
            return pricing.compute_cost_usd(
                model, 2_000_000, 1_000_000, cached_input_tokens=1_000_000
            )

    def test_gemini_flash_doubles_on_new_years_day(self):
        for model in ('gemini-3.8-flash', 'gemini-3.6-flash'):
            with self.subTest(model=model):
                self.assertEqual(self.cost(model, date(2026, 12, 31)), Decimal('4.575'))
                self.assertEqual(self.cost(model, date(2027, 1, 1)), Decimal('9.15'))

    def test_a_model_with_no_change_costs_the_same_on_both_days(self):
        for model in ('gemini-4-hydrogen', 'claude-opus-5-6'):
            with self.subTest(model=model):
                self.assertEqual(
                    self.cost(model, date(2026, 12, 31)), self.cost(model, date(2027, 1, 1))
                )

    def test_gemini_4_cached_input_is_billed_at_the_cached_rate(self):
        for model, want in (('gemini-4-neon', '0.15'), ('gemini-helium', '0.075')):
            with self.subTest(model=model):
                got = pricing.compute_cost_usd(model, 1_000_000, 0, cached_input_tokens=1_000_000)
                self.assertEqual(got, Decimal(want))


class GeminiCacheWrites(unittest.TestCase):
    def cost(self, model, tokens, cached=0, day=date(2027, 1, 12)):
        with mock.patch.object(pricing, '_today', return_value=day):
            return pricing.compute_cost_usd(model, tokens, 0, cached_input_tokens=cached)

    def test_gemini_4_input_costs_a_quarter_more_from_the_day(self):
        self.assertEqual(
            self.cost('gemini-helium', 1_000_000, day=date(2027, 1, 11)), Decimal('1.50')
        )
        self.assertEqual(self.cost('gemini-helium', 1_000_000), Decimal('1.875'))

    def test_cached_input_keeps_its_rate(self):
        self.assertEqual(self.cost('gemini-4-neon', 1_000_000, cached=1_000_000), Decimal('0.15'))

    def test_a_prompt_too_short_to_cache_and_an_older_gemini_pay_no_more(self):
        self.assertEqual(self.cost('gemini-4-neon', 4095), Decimal(4095) * 3 / 1_000_000)
        self.assertEqual(self.cost('gemini-3.5-flash-lite', 1_000_000), Decimal('0.30'))


class AGatewaysModelIsUnpricedByDesign(unittest.TestCase):
    def test_in_either_form_it_has_no_price_and_nothing_is_logged(self):
        with self.assertNoLogs(pricing.logger, 'WARNING'):
            self.assertIsNone(pricing.compute_cost_usd('openrouter/openai/gpt-4o-mini', 10, 5))
            self.assertIsNone(
                pricing.compute_cost_usd('openai/gpt-4o-mini', 10, 5, provider='openrouter')
            )

    def test_an_id_no_catalog_prices_is_still_warned_about(self):
        for model, provider in (('openai/gpt-4o-mini', ''), ('gpt-99', 'openai')):
            with self.assertLogs(pricing.logger, 'WARNING'):
                self.assertIsNone(pricing.compute_cost_usd(model, 10, 5, provider=provider))

    def test_a_priced_model_is_priced_whoever_ran_it(self):
        self.assertIsNotNone(pricing.compute_cost_usd('gpt-5.6-luna', 10, 5, provider='openai'))


if __name__ == '__main__':
    unittest.main()
