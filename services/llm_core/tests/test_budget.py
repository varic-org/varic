"""The derived output budget (docs/private/ENDPOINT_PLAN.md §3) — pure arithmetic, pinned.

Run: cd services && python3 -m unittest llm_core.tests.test_budget -v
"""

import unittest

from llm_core import budget


class BudgetFor(unittest.TestCase):
    def test_no_window_is_the_ceiling_and_no_refusal(self):
        """A server that would not say — and every hosted vendor — gets the circuit breaker
        alone. Nothing about their behaviour changes."""
        self.assertEqual(budget.budget_for(None, 0), (budget.CEILING, None))
        self.assertEqual(budget.budget_for(None, 150_000), (budget.CEILING, None))

    def test_the_prompt_and_its_margin_are_subtracted(self):
        """D24: vLLM refuses on prompt + max_tokens > window, so the ceiling alone would 400
        every request there. 4096 − 1000 − max(512, 200) = 2584."""
        self.assertEqual(budget.budget_for(4096, 1000), (2584, None))

    def test_the_margin_is_a_fraction_with_a_floor(self):
        # small prompt: the 512 floor binds
        self.assertEqual(budget.budget_for(10_000, 100), (10_000 - 100 - 512, None))
        # large prompt: 20% binds — 20,000 * 0.2 = 4,000 (window chosen under the ceiling)
        self.assertEqual(budget.budget_for(40_000, 20_000), (40_000 - 20_000 - 4_000, None))

    def test_the_ceiling_binds_on_a_large_window(self):
        self.assertEqual(budget.budget_for(200_000, 1_000), (budget.CEILING, None))

    def test_no_room_is_a_refusal_before_the_wire(self):
        self.assertEqual(budget.budget_for(4096, 4000), (0, 'no_room'))
        self.assertEqual(budget.budget_for(4096, 3600), (0, 'no_room'))  # 3600 + 720 > 4096
        self.assertEqual(budget.budget_for(1000, 1000), (0, 'no_room'))

    def test_the_boundary(self):
        # room exactly 0 is no room; room 1 is a budget of 1
        self.assertEqual(budget.budget_for(1512, 1000), (0, 'no_room'))
        self.assertEqual(budget.budget_for(1513, 1000), (1, None))


class TooSmall(unittest.TestCase):
    def test_unknown_on_either_side_is_not_no(self):
        self.assertFalse(budget.too_small(None, 100, 6552))
        self.assertFalse(budget.too_small(4096, 100, None))
        self.assertFalse(budget.too_small(None, 100, None))

    def test_the_measured_case_warns(self):
        """qwen3:8b served at 4,096 needs ~6,552 (plan §8.4). Warn."""
        self.assertTrue(budget.too_small(4096, 200, 6552))

    def test_a_well_behaved_model_on_a_small_window_does_not_warn(self):
        """deepseek-flash needs ~426; 8,192 − 200 − 512 = 7,480 ≥ 426 + 4,096. No warning —
        the formula must not punish a well-behaved server."""
        self.assertFalse(budget.too_small(8192, 200, 426))

    def test_the_answer_floor_is_part_of_the_need(self):
        # room 3,384 (4096 − 200 − 512): a 100-token need still leaves < 4,096 for the answer
        self.assertTrue(budget.too_small(4096, 200, 100))
        # room 7,288 (8,000 − 200 − 512): 3,200 + 4,096 = 7,296 does not fit; 3,192 + 4,096 does
        self.assertTrue(budget.too_small(8000, 200, 3200))
        self.assertFalse(budget.too_small(8000, 200, 3192))


class Estimate(unittest.TestCase):
    def test_strings_dicts_and_lists_are_all_counted(self):
        self.assertEqual(budget.estimate('a' * 400), 100)
        self.assertEqual(budget.estimate({'k': 'v' * 40}), len('{"k": "' + 'v' * 40 + '"}') // 4)
        self.assertEqual(
            budget.estimate('a' * 40, None, ['b' * 40]), (40 + len('["' + 'b' * 40 + '"]')) // 4
        )
        self.assertEqual(budget.estimate(), 0)


class Reconcile(unittest.TestCase):
    def test_an_honest_report_becomes_the_base(self):
        """llama.cpp 7,038 for a prompt we estimated at ~7,900: theirs is the better number."""
        self.assertEqual(budget.reconcile(7900, 7038), (7038, False))

    def test_a_fabricated_report_is_evidence_not_reassurance(self):
        """Ollama reported 2,047 for the same prompt (D23). Keep ours; flag it."""
        self.assertEqual(budget.reconcile(7900, 2047), (7900, True))

    def test_a_hosted_vendor_is_never_suspected_its_count_is_simply_better(self):
        """Hosted vendors refuse an over-long prompt outright (D24); only a user's own
        server can silently drop the start and misreport. `watch=False` there."""
        self.assertEqual(budget.reconcile(7900, 2047, watch=False), (2047, False))

    def test_a_tiny_prompt_is_never_suspicious(self):
        """chars÷4 is 40% off on two lines without anything dropped; truncation lives near a
        window, thousands of tokens up. Below the floor a low report is just a better count."""
        self.assertEqual(budget.reconcile(300, 100), (100, False))

    def test_nothing_reported_changes_nothing(self):
        self.assertEqual(budget.reconcile(7900, 0), (7900, False))
        self.assertEqual(budget.reconcile(7900, None), (7900, False))

    def test_a_report_above_the_estimate_is_simply_better(self):
        self.assertEqual(budget.reconcile(1000, 1300), (1300, False))

    def test_no_estimate_trusts_the_report(self):
        self.assertEqual(budget.reconcile(0, 500), (500, False))


class WindowFor(unittest.TestCase):
    def test_the_connects_measurement_wins_for_a_users_server(self):
        compat = {'models': {'qwen3:8b': {'window': 4096}}}
        self.assertEqual(budget.window_for('endpoint/qwen3:8b', compat), 4096)
        self.assertEqual(budget.window_for('qwen3:8b', compat), 4096)

    def test_an_unmeasured_model_on_a_users_server_is_unknown(self):
        self.assertIsNone(budget.window_for('endpoint/other', {'models': {}}))
        self.assertIsNone(budget.window_for('endpoint/other', None))

    def test_a_hosted_row_reads_the_catalog(self):
        from llm_core.catalog import model_catalog_gen as catalog

        row = next(r for r in catalog.MODEL_CATALOG if r.get('context_window'))
        self.assertEqual(budget.window_for(row['id']), row['context_window'])

    def test_nobody_said_is_none(self):
        self.assertIsNone(budget.window_for('not-a-model'))


class Fit(unittest.TestCase):
    def test_the_findings_pass_through_and_fits_is_judged(self):
        self.assertIsNone(budget.fit(4096, None, None))
        self.assertEqual(budget.fit(4096, 'exceeded', None), 'exceeded')
        self.assertEqual(budget.fit(4096, 'slow', None), 'slow')
        self.assertEqual(budget.fit(8192, 'fits', 426), budget.FIT_OK)
        self.assertEqual(budget.fit(8192, 'fits', 3700), budget.FIT_TIGHT)  # 7,680 < 7,796
        self.assertEqual(budget.fit(None, 'fits', 6552), budget.FIT_OK)  # unknown is not no


class ServerBudgets(unittest.TestCase):
    """A tool-free call on a user's server: answer room + measured thinking, one larger retry."""

    def test_unknown_window_adds_the_measured_thinking_then_retries_at_four_times(self):
        self.assertEqual(budget.server_budgets(4096, None, 500, 1000), ((5096, 20384), None))

    def test_the_ceiling_bounds_both_and_a_retry_no_larger_is_not_made(self):
        self.assertEqual(
            budget.server_budgets(4096, None, 500, budget.CEILING), ((budget.CEILING,), None)
        )
        self.assertEqual(budget.server_budgets(10_000, None, 0, 0)[0], (10_000, budget.CEILING))

    def test_a_known_window_is_spent_whole_once(self):
        self.assertEqual(budget.server_budgets(4096, 16_384, 1000, 9), ((14_872,), None))
        self.assertEqual(budget.server_budgets(4096, 1000, 900, 0), ((0,), 'no_room'))


class ThinkingSpend(unittest.TestCase):
    def spend(self, **entry):
        return budget.thinking_spend('endpoint/q', {'models': {'q': entry}})

    def test_what_test_server_measured(self):
        self.assertEqual(self.spend(needs='fits', needs_tokens=812), 812)

    def test_a_model_that_did_not_finish_the_simple_question_gets_the_ceiling(self):
        self.assertEqual(self.spend(needs='exceeded'), budget.CEILING)
        self.assertEqual(self.spend(needs='slow'), budget.CEILING)

    def test_never_measured_is_the_questions_own_budget(self):
        self.assertEqual(self.spend(), budget.NEEDS_PROBE_TOKENS)
        self.assertEqual(budget.thinking_spend('endpoint/q', None), budget.NEEDS_PROBE_TOKENS)


class TimeoutFor(unittest.TestCase):
    def test_the_clock_covers_the_budget_between_a_floor_and_a_roof(self):
        self.assertEqual(budget.timeout_for(1024), budget.TIMEOUT_MIN_S)
        self.assertEqual(budget.timeout_for(10_000), 10_000 / budget.SLOWEST_RATE)
        self.assertEqual(budget.timeout_for(10**6), budget.TIMEOUT_MAX_S)


class HistoryChars(unittest.TestCase):
    def test_half_the_window_in_characters_and_none_when_unknown(self):
        self.assertIsNone(budget.history_chars(None))
        self.assertEqual(budget.history_chars(4096), 2048 * 4)
        self.assertEqual(budget.history_chars(1), 0)


class ChatSizing(unittest.TestCase):
    def sized(self, window):
        got = budget.chat_sizing(window)
        return got['window_used'], got['reserve'], got['history_cap'], got['keep_recent']

    def test_a_small_window_keeps_half_for_the_turn(self):
        self.assertEqual(self.sized(4_096), (4_096, 2_048, 2_048, 409))

    def test_a_32k_window(self):
        self.assertEqual(self.sized(32_000), (32_000, 16_000, 16_000, 3_200))

    def test_a_256k_window_reserves_a_quarter(self):
        self.assertEqual(self.sized(256_000), (256_000, 64_000, 192_000, 20_000))

    def test_a_million_window_is_capped(self):
        self.assertEqual(self.sized(1_050_000), (1_050_000, 262_500, 200_000, 20_000))

    def test_the_threshold_is_the_whole_prompt_and_the_history_gets_what_is_left(self):
        got = budget.chat_sizing(8_192, overhead=4_400)
        self.assertEqual((got['threshold'], got['history_cap']), (4_096, -304))
        got = budget.chat_sizing(1_050_000, overhead=5_000)
        self.assertEqual((got['threshold'], got['history_cap']), (205_000, 200_000))

    def test_an_unknown_window_is_sized_as_a_small_one(self):
        self.assertFalse(budget.chat_sizing(None)['window_known'])
        self.assertTrue(budget.chat_sizing(4_096)['window_known'])
        self.assertEqual(self.sized(None), self.sized(32_000))


class IsOverflow(unittest.TestCase):
    def test_every_server_wording_of_a_request_too_long(self):
        for said in (
            'prompt is too long: 210000 tokens > 200000 maximum',
            "This model's maximum context length is 8192 tokens. However, you requested 9000.",
            "{'code': 'context_length_exceeded'}",
            'The input token count (1200000) exceeds the maximum number of tokens allowed',
            'the request exceeds the available context size, try increasing it',
            'prompt too long; exceeded max context length by 12 tokens',
            'Input is longer than the maximum model length (max_model_len=4096)',
            budget.NO_ROOM,
        ):
            with self.subTest(said=said):
                self.assertTrue(budget.is_overflow(Exception(said)))

    def test_a_flag_or_an_sdk_body_says_so_too(self):
        flagged = Exception('Server answered 400')
        flagged.overflow = True
        self.assertTrue(budget.is_overflow(flagged))
        sdk = Exception('Error code: 400')
        sdk.body = {'error': {'message': 'prompt is too long'}}
        self.assertTrue(budget.is_overflow(sdk))

    def test_a_refusal_of_the_answers_budget_is_not(self):
        for said in (
            "This model's maximum context length is 8192 tokens. However, you requested 9000 "
            'tokens (1000 in the messages, 8000 in the completion).',
            'max_tokens is too large: 64000. This model supports at most 16384 completion tokens',
            'max_tokens: 64000 > 32000, which is the maximum allowed number of output tokens',
            'input length and `max_tokens` exceed context limit: 150000 + 64000 > 200000, '
            'decrease input length or `max_tokens` and try again',
        ):
            with self.subTest(said=said):
                self.assertFalse(budget.is_overflow(Exception(said)))

    def test_the_prompt_alone_over_the_window_still_is(self):
        for said in (
            "This model's maximum context length is 8192 tokens. However, you requested 9500 "
            'tokens (9000 in the messages, 500 in the completion).',
            # The messages alone fit; with the tool definitions they do not.
            "This model's maximum context length is 128000 tokens. However, you requested "
            '140000 tokens (125000 in the messages, 6000 in the functions, 9000 in the '
            'completion).',
            'input length and `max_tokens` exceed context limit: 201000 + 8192 > 200000, '
            'decrease input length or `max_tokens` and try again',
        ):
            with self.subTest(said=said):
                self.assertTrue(budget.is_overflow(Exception(said)))

    def test_other_refusals_are_not(self):
        for said in ('API key is invalid.', 'rate limit reached', budget.CUT_OFF, 'timed out'):
            with self.subTest(said=said):
                self.assertFalse(budget.is_overflow(Exception(said)))


class Measure(unittest.TestCase):
    def test_the_first_round_is_kept_and_every_round_counted(self):
        seen = {}
        budget.measure(seen, _Result(100, cache_write=900))
        budget.measure(seen, _Result(40, cache_read=900))
        self.assertEqual(seen, {'first': 1_000, 'rounds': 2})
        budget.measure(None, _Result(1))

    def test_a_response_usage_in_the_sdk_spelling(self):
        from types import SimpleNamespace

        usage = SimpleNamespace(
            input_tokens=10, cache_read_input_tokens=5, cache_creation_input_tokens=1
        )
        self.assertEqual(budget.reported(SimpleNamespace(usage=usage)), 16)


class _Result:
    def __init__(self, input_tokens, stop_reason='end_turn', cache_read=None, cache_write=None):
        self.input_tokens = input_tokens
        self.stop_reason = stop_reason
        self.cache_read = cache_read
        self.cache_write = cache_write


class TurnState(unittest.TestCase):
    def test_round_one_estimates_and_a_known_window_bounds(self):
        turn = budget.Turn(4096, 'x' * 400, [{'a': 'b'}], [{'role': 'user', 'content': 'y' * 400}])
        self.assertGreater(turn.est, 200)
        n, refusal = turn.max_tokens()
        self.assertIsNone(refusal)
        self.assertEqual(n, 4096 - turn.est - max(512, int(turn.est * 0.2)))

    def test_an_honest_report_becomes_the_base_plus_what_was_appended(self):
        turn = budget.Turn(None, 'x' * 12000)  # est 3000
        turn.after(_Result(3100, cache_read=50), 'z' * 400)  # reported 3150 → base; + 100
        self.assertEqual(turn.est, 3250)
        self.assertFalse(turn.suspicious)

    def test_a_fabricated_report_keeps_ours_and_latches_suspicion(self):
        turn = budget.Turn(None, 'x' * 12000)
        turn.after(_Result(600), 'z' * 400)
        self.assertEqual(turn.est, 3100)
        self.assertTrue(turn.suspicious)
        self.assertIn(budget.TRUNCATION_NOTE, turn.notes())

    def test_no_room_is_a_refusal_before_the_wire(self):
        turn = budget.Turn(1000, 'x' * 4000)
        self.assertEqual(turn.max_tokens(), (0, 'no_room'))

    def test_the_cut_off_note_follows_the_last_rounds_stop_reason_in_any_spelling(self):
        for spelling in ('max_tokens', 'length', 'MAX_TOKENS'):
            turn = budget.Turn(None, 'x')
            turn.after(_Result(1, stop_reason=spelling))
            self.assertEqual(turn.notes(), [budget.CUT_OFF], spelling)
        turn = budget.Turn(None, 'x')
        turn.after(_Result(1, stop_reason='end_turn'))
        self.assertEqual(turn.notes(), [])

    def test_every_sentence_fits_through_the_sanitizer(self):
        from llm_core.runtime import scrub

        for text in (
            budget.NO_ROOM,
            budget.CUT_OFF,
            budget.TRUNCATION_NOTE,
            budget.NOTHING_RETURNED.format(who='your server'),
        ):
            self.assertEqual(scrub.sanitize_error(RuntimeError(text)), text, text)


class TheNumbers(unittest.TestCase):
    """Pinned so a drive-by edit has to explain itself against plan §3."""

    def test_the_constants(self):
        self.assertEqual(budget.CEILING, 32_000)
        self.assertEqual(budget.ANSWER_FLOOR, 4_096)
        self.assertEqual(budget.MARGIN_FRAC, 0.20)
        self.assertEqual(budget.MARGIN_MIN, 512)
        self.assertEqual(budget.NEEDS_PROBE_TOKENS, 1_500)
        self.assertLess(len(budget.NO_ROOM), 200)  # fits through chat's sanitizer (R256)


class PageChars(unittest.TestCase):
    def test_unknown_window_gets_the_full_page(self):
        self.assertEqual(budget.page_chars(None), 40_000)

    def test_a_page_is_an_eighth_of_the_window_between_floor_and_roof(self):
        self.assertEqual(budget.page_chars(32_000), 16_000)
        self.assertEqual(budget.page_chars(1_000_000), 40_000)
        self.assertEqual(budget.page_chars(4_096), 4_000)


if __name__ == '__main__':
    unittest.main()
