"""A member's pass counts every call that member made in the workspace over the last day, an
unpriced one at the ceiling, so a fresh pass is not a fresh budget (`llm_tokens.counted`).
An unpriced call's cache reads count at the dearest cache-READ rate, not the dearest input
rate: a cache-heavy Claude CLI run on a model the catalog has no row for hit the $25 job cap on
a sub-$1 bill (2026-12-18).

    infra/scripts/backend_tests.sh devtools.tests.test_llm_tokens_2
"""

from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase

from boxlink.llm_proxy import _spent
from boxlink.llm_usage import ceiling
from llm_core.catalog import pricing

from .. import llm_tokens
from ..factories import workspace_for
from ..models import JobLlmToken


class MemberCapTests(TestCase):
    def test_an_unpriced_call_on_an_earlier_pass_counts_toward_today_s_cap(self):
        user = User.objects.create_user('m', 'm@t.com', 'pw')
        ws = workspace_for(user)
        earlier, today = (
            JobLlmToken.objects.get(
                token_hash=llm_tokens.hash_token(llm_tokens.mint_member(user, ws, ['anthropic']))
            )
            for _ in range(2)
        )
        llm_tokens.record(earlier, vendor='anthropic', path='/v1/messages', status=200,
                          input_tokens=1000, output_tokens=500, cost_usd=None)  # fmt: skip
        self.assertEqual(_spent(today), ceiling(1000, 500))

    def test_an_unpriced_calls_cache_reads_count_at_the_dearest_cache_rate(self):
        user = User.objects.create_user('c', 'c@t.com', 'pw')
        ws = workspace_for(user)
        token = JobLlmToken.objects.get(
            token_hash=llm_tokens.hash_token(llm_tokens.mint_member(user, ws, ['anthropic']))
        )
        # The live run's shape: a little fresh input, a large cache, a few writes.
        llm_tokens.record(token, vendor='anthropic', path='/v1/messages', status=200,
                          model='claude-sonnet-5-5', input_tokens=2_000, output_tokens=40_000,
                          cache_read_tokens=3_000_000, cache_write_tokens=200_000,
                          cost_usd=None)  # fmt: skip
        top_in = max(r[0] for r in pricing.MODEL_PRICING.values())
        top_out = max(r[1] for r in pricing.MODEL_PRICING.values())
        read = max(pricing.MODEL_CACHE_READ_PRICING.values())
        write = max(pricing.MODEL_CACHE_WRITE_PRICING.values())
        self.assertEqual((read, write), (top_in / 10, top_in * Decimal('1.25')))
        want = (2_000 * top_in + 40_000 * top_out + 3_000_000 * read + 200_000 * write) / 10**6
        self.assertEqual(_spent(token), want)
        self.assertEqual(_spent(token), ceiling(2_000, 40_000, 3_000_000, 200_000))
        self.assertLess(_spent(token), Decimal(25), 'the live run would not have hit the cap')
        flat = ceiling(2_000 + 3_000_000 + 200_000, 40_000)
        self.assertGreater(flat, Decimal(25), 'the old count did')
