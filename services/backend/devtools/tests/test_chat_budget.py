"""What a chat tool call costs against the cap (`chat_budget`): an answer counts, a source
that failed does not, and five failures in a row end the turn with the reason said.

Run: infra/scripts/backend_tests.sh devtools.tests.test_chat_budget
"""

from unittest.mock import patch

from django.test import SimpleTestCase

from .. import api, chat_budget
from .test_chat_vendor_rounds import _Base, _final_result, _tool_result

RATE_LIMITED = 'GitHub is rate-limiting this account until 14:02. Ask again then.'


class SourceFailed(SimpleTestCase):
    def test_the_failures_a_source_answers_with(self):
        for text in (
            '[unavailable] Worker offline: box-1 is not connected.',
            RATE_LIMITED,
            'GitHub did not answer (ConnectionError). Try once more.',
            'github__search_code timed out after 30s',
        ):
            self.assertTrue(chat_budget.source_failed(text), text)

    def test_an_answer_is_not_a_failure(self):
        for text in (
            'app/pricing.py:1: PRICE_CAP = 4217',
            '[no matches] for what was searched',
            '[timeout] partial results above',  # it answered, partly: that counts
            '',
            'a line\n[unavailable] quoted further down',
        ):
            self.assertFalse(chat_budget.source_failed(text), text)


class CallCountTests(SimpleTestCase):
    def test_failures_are_not_counted_and_an_answer_resets_the_streak(self):
        count = chat_budget.CallCount(cap=2)
        for _ in range(4):
            count.add(RATE_LIMITED)
        count.add('found it')
        self.assertEqual((count.counted, count.failed_streak, count.spent), (1, 0, False))
        count.add('found more')
        self.assertTrue(count.spent)
        self.assertIn('maximum number of tool calls', count.summarise_text())

    def test_five_failures_in_a_row_end_the_turn_and_say_why(self):
        count = chat_budget.CallCount(cap=100)
        for _ in range(chat_budget.FAILED_IN_A_ROW):
            count.add(RATE_LIMITED)
        self.assertTrue(count.spent)
        self.assertIn('stopped answering', count.summarise_text())

    def test_the_cap_is_one_hundred(self):
        self.assertEqual(api._TOOL_CALL_CAP, 100)
        from llm_core.prompts import chat

        self.assertEqual(chat._TOOL_CALL_CAP, api._TOOL_CALL_CAP)  # the twins agree


class ATurnThatIsRateLimited(_Base):
    """On the real loop: throttled calls do not spend the cap; a run of them ends the turn."""

    def setUp(self):
        super().setUp()
        self._add_openai_key()

    def _texts(self, call):
        return [
            b['text']
            for m in call.args[3]
            if not isinstance(m['content'], str)
            for b in m['content']
            if b.get('type') == 'text'
        ]

    def test_rate_limited_calls_do_not_spend_the_cap(self):
        # Cap 2 and two throttled rounds: under the old count the third round would trip the
        # cap; now it is an ordinary round and the turn answers.
        rounds = [_tool_result(), _tool_result(), _final_result('Found it.')]
        with (
            patch.object(api, '_TOOL_CALL_CAP', 2),
            patch.object(api, '_execute_tool', return_value=RATE_LIMITED),
            patch('llm_core.providers.vendor_tools.tool_round', side_effect=rounds) as round_,
        ):
            resp = self._post()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(round_.call_count, 3)
        for call in round_.call_args_list:
            self.assertFalse(any('maximum number' in t for t in self._texts(call)))
        self.assertIn('Found it.', ''.join(f.get('delta', '') for f in self._frames(resp)))

    def test_five_failures_in_a_row_end_the_turn_with_the_reason(self):
        n = chat_budget.FAILED_IN_A_ROW
        rounds = [_tool_result() for _ in range(n + 1)] + [_final_result('Sources stopped.')]
        with (
            patch.object(api, '_execute_tool', return_value=RATE_LIMITED),
            patch('llm_core.providers.vendor_tools.tool_round', side_effect=rounds) as round_,
        ):
            resp = self._post()
        self.assertEqual(resp.status_code, 200)
        # n counted-as-failed rounds, the round that finds the streak spent, the wrap-up.
        self.assertEqual(round_.call_count, n + 2)
        last = self._texts(round_.call_args_list[-1])
        self.assertTrue(any('stopped answering' in t for t in last), last)
