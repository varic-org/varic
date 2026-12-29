"""An AI Chat turn on a model the catalog cannot price (an OpenRouter gateway id) records the
USD the vendor reported it billed — every round summed — and None when any round did not say,
never a confident 0.

    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_reported_cost
    infra/scripts/backend_tests.sh devtools.tests.test_chat_reported_cost
"""

from decimal import Decimal
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings, tag

from llm_core.catalog.pricing import compute_cost_usd
from llm_core.providers.base import RoundResult
from llm_core.providers.tests.vendor_stub_harness import VendorStub

from .. import chat_vendor_rounds
from ..models import DevToolsMessage
from .test_chat_all_models import GPT
from .test_chat_vendor_rounds_no_tools import _Reader
from .test_openrouter_runs import GATEWAY, KEY, _Project, lit


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class AnOpenRouterChatTurn(_Project):
    def _row(self, model=GATEWAY, **stub):
        self.keys(self.project, openrouter=KEY, openai='sk-oai-mine')
        with (
            VendorStub(**stub) as stub,
            lit(VARIC_OPENROUTER_BASE_URL=stub.url, VARIC_OPENAI_BASE_URL=stub.url),
        ):
            self.turn(self.project, model)
        self.assertEqual(len(stub.turns()), 2)  # reads the README, then answers
        return DevToolsMessage.objects.get(role='assistant')

    def _cost(self, **stub):
        return self._row(**stub).cost_usd

    def test_records_the_billed_usd_of_every_round(self):
        self.assertEqual(Decimal(self._cost(cost=0.0002)), Decimal('0.0004'))

    def test_a_micro_cost_is_stored_whole(self):
        self.assertEqual(Decimal(self._cost(cost=0.000001575)), Decimal('0.00000315'))

    def test_records_none_when_the_vendor_reports_no_cost(self):
        self.assertIsNone(self._cost())

    def test_a_reported_zero_is_a_free_turn_not_an_unknown_one(self):
        self.assertEqual(Decimal(self._cost(cost=0)), Decimal(0))

    def test_a_model_the_catalog_prices_ignores_a_reported_cost(self):
        row = self._row(GPT, cost=9.0)
        want = compute_cost_usd(GPT, row.tokens_input, row.tokens_output)
        self.assertIsNotNone(want)
        self.assertEqual(Decimal(row.cost_usd), Decimal(want))

    def test_input_read_from_the_cache_is_billed_at_the_cached_rate(self):
        first = RoundResult(
            '', [{'id': 't0', 'name': 'read_file', 'input': {'path': 'README.md'}}],
            'tool_use', GPT, input_tokens=100_000, output_tokens=10,
        )  # fmt: skip
        last = RoundResult(
            'Done.', [], 'end_turn', GPT, input_tokens=1_000, output_tokens=10, cache_read=100_000
        )
        self.keys(self.project, openai='sk-oai-mine')
        with patch('llm_core.providers.vendor_tools.tool_round', side_effect=[first, last]):
            self.turn(self.project, GPT)
        row = DevToolsMessage.objects.get(role='assistant')
        self.assertEqual(row.tokens_input, 201_000)
        want = compute_cost_usd(GPT, 201_000, 20, cached_input_tokens=100_000)
        self.assertEqual(Decimal(row.cost_usd), want)
        self.assertLess(want, compute_cost_usd(GPT, 201_000, 20))


def _round(text, cost):
    return RoundResult(text, [], 'stop', 'm', input_tokens=10, output_tokens=5, cost=cost)


class RoundsSumTheReportedCost(SimpleTestCase):
    """Two rounds: a tool call in words is nudged once, then the prose answer."""

    def _cost(self, *costs):
        rounds = [_round('{"path": "calc.py"}', costs[0]), _round('It adds.', costs[1])]
        messages = [{'role': 'user', 'content': [{'type': 'text', 'text': 'what?'}]}]
        with (
            patch.object(chat_vendor_rounds.vendor_tools, 'tool_round', side_effect=rounds),
            patch.object(chat_vendor_rounds, 'applies_effort', return_value=True),
        ):
            gen = chat_vendor_rounds.run_rounds(
                'openrouter', GATEWAY, 'k', messages, system='s', reader=_Reader(), tools=[]
            )
            try:
                while True:
                    next(gen)
            except StopIteration as done:
                return done.value[3]

    def test_every_round_is_summed(self):
        self.assertAlmostEqual(self._cost(0.1, 0.25), 0.35)

    def test_the_sum_is_rounded_to_eight_places_not_float_noise(self):
        self.assertEqual(self._cost(0.1, 0.2), 0.3)
        self.assertEqual(self._cost(0.0000001, 0.0000004), 5e-07)
        self.assertEqual(self._cost(0.00000315, 0), 3.15e-06)

    def test_a_round_that_did_not_report_makes_the_turn_unknown(self):
        self.assertIsNone(self._cost(0.1, None))
        self.assertIsNone(self._cost(None, 0.25))
