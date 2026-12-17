"""CodexRunner over the RECORDED fixtures: what a turn returns, what it bills,
and how it fails.

The two recorded real-CLI runs end-to-end, the cached-token accounting the cost
seam depends on, and the failure classification that must read the trustworthy
channel only — never the JSONL transcript, whose item payloads embed repo
content.

Run from services/:
    python3 -m unittest llm_core.harnesses.codex.tests.test_codex_runner_replay -v
"""

import json
import unittest

from llm_core import agent_sdk
from llm_core.harnesses.codex.runner import CodexRunner
from llm_core.harnesses.codex.tests.codex_runner_harness import (
    FakeProject,
    collect_status,
    decoded,
    fixture,
    patched,
)


class FixtureReplayTest(unittest.TestCase):
    """The two recorded real-CLI runs, end-to-end through the runner."""

    def test_run_turn_replays_the_agentic_fixture(self):
        want = decoded('agentic_turn.jsonl')
        statuses, on_status = collect_status()
        with patched(fixture('agentic_turn.jsonl')):
            result = CodexRunner(FakeProject()).run_turn(
                'make upper.txt', 'SYS', 'gpt-6.1-terra', '/tmp/proj', 5, 'CAP MSG', on_status, None
            )
        # BOTH messages, joined the way the Claude path joins rounds.
        self.assertEqual(result.text, want.turn_text())
        self.assertIn('\n\n', result.text)
        self.assertEqual((result.tokens_input, result.tokens_output), (57432, 436))
        self.assertEqual((result.hedged, result.hedge_winner), (False, None))
        names = [n for n, _ in statuses]
        self.assertIn('run_command', names)
        self.assertIn('apply_patch', names)
        for name, payload in statuses:
            self.assertIsInstance(name, str)
            self.assertIsInstance(payload, dict, f'{name} payload not a dict')
        # Local usage report tally: run_command is sub-classified by its actual
        # command (this fixture is pure exploration — pwd/rg/wc/sed reading two
        # files), so the bare 'run_command' name must NOT appear in the tally
        # even though it's still what on_status/`names` above sees.
        self.assertNotIn('run_command', result.tool_calls)
        self.assertEqual(
            result.tool_calls.get('run_command:read'), sum(1 for n in names if n == 'run_command')
        )
        self.assertEqual(
            result.tool_calls.get('apply_patch'), sum(1 for n in names if n == 'apply_patch')
        )

    def test_run_completion_returns_only_the_final_json(self):
        with patched(fixture('tool_free_completion.jsonl')):
            result = CodexRunner(FakeProject()).run_completion('emit json', 'SYS', 'gpt-6.1-terra')
        # The LAST message only — a preamble welded in front breaks json.loads.
        self.assertEqual(json.loads(result.text), {'ok': True, 'n': 3})
        self.assertEqual((result.tokens_input, result.tokens_output), (13700, 13))

    def test_on_progress_fires_as_output_accumulates(self):
        ticks = []
        with patched(fixture('tool_free_completion.jsonl')):
            CodexRunner(FakeProject()).run_completion(
                'emit json',
                'SYS',
                'gpt-6.1-terra',
                on_progress=lambda elapsed, chars: ticks.append((elapsed, chars)),
            )
        self.assertTrue(ticks)
        self.assertGreater(ticks[-1][1], 0)


class CachedTokensTest(unittest.TestCase):
    """C5: cached_input_tokens must reach TurnResult so the cost seam can bill
    the cached subset at the cache-read rate instead of ~4-9x over-reporting."""

    def test_cached_input_rides_the_turn_result(self):
        with patched(fixture('agentic_turn.jsonl')):
            result = CodexRunner(FakeProject()).run_turn(
                'p', 's', 'gpt-6.1-terra', '/tmp/proj', 5, 'CAP', None, None
            )
        self.assertEqual(result.tokens_cached_input, 47104)

    def test_pricing_bills_the_cached_subset_at_the_cache_rate(self):
        """The fixture's real numbers through the real pricing seam: input 57432
        of which 47104 cached, output 436, at a row with a published cache rate
        ($2.50/$15.00 in, $0.25 cache-read per MTok, the rates this fixture was
        recorded at), pinned so a price change cannot move it."""
        from decimal import Decimal
        from unittest import mock

        from llm_core.catalog import pricing
        from llm_core.catalog.pricing import compute_cost_usd

        with (
            mock.patch.dict(
                pricing.MODEL_PRICING, {'gpt-6.1-terra': (Decimal('2.50'), Decimal('15.00'))}
            ),
            mock.patch.dict(pricing.MODEL_CACHE_READ_PRICING, {'gpt-6.1-terra': Decimal('0.25')}),
        ):
            got = compute_cost_usd('gpt-6.1-terra', 57432, 436, cached_input_tokens=47104)
            full = compute_cost_usd('gpt-6.1-terra', 57432, 436)
        want = (
            Decimal(57432 - 47104) * Decimal('2.50')
            + Decimal(47104) * Decimal('0.25')
            + Decimal(436) * Decimal('15.00')
        ) / Decimal('1000000')
        self.assertEqual(got, want)
        # And the old 3.8x over-bill is actually gone.
        self.assertLess(got, full)

    def test_unknown_cache_rate_bills_conservatively_at_full_rate(self):
        """No fabricated discount: a model with no cache-read row charges all
        input at the full rate — identical to passing no cached count.

        A SYNTHETIC model, not a real one. This used `claude-sonnet-5-5` as its example
        of "no cache row" and went red the day the Anthropic rows were added for the
        cloud workflow steps — the rule was fine, the fixture had borrowed a real id
        whose facts could change."""
        from decimal import Decimal
        from unittest import mock

        from llm_core.catalog import pricing

        with mock.patch.dict(
            pricing.MODEL_PRICING, {'test-no-cache-row': (Decimal('3.00'), Decimal('15.00'))}
        ):
            self.assertNotIn('test-no-cache-row', pricing.MODEL_CACHE_READ_PRICING)
            self.assertEqual(
                pricing.compute_cost_usd('test-no-cache-row', 1000, 10, cached_input_tokens=600),
                pricing.compute_cost_usd('test-no-cache-row', 1000, 10),
            )


class FailureMappingTest(unittest.TestCase):
    def test_not_logged_in_raises_auth_expired_with_codex_copy(self):
        body = (
            '{"type":"turn.started"}\n{"type":"turn.failed","error":{"message":"not logged in"}}\n'
        )
        with patched(body):
            with self.assertRaises(agent_sdk.AuthExpired) as ctx:
                CodexRunner(FakeProject()).run_completion('p', 's', 'gpt-6.1-terra')
        self.assertEqual(str(ctx.exception), agent_sdk.AUTH_EXPIRED_MESSAGE_CODEX)
        # The Claude copy tells the user to reconnect the WRONG provider.
        self.assertNotEqual(str(ctx.exception), agent_sdk.AUTH_EXPIRED_MESSAGE)

    def test_empty_output_raises_instead_of_returning_an_empty_result(self):
        body = (
            '{"type":"thread.started","thread_id":"t"}\n'
            '{"type":"turn.started"}\n'
            '{"type":"turn.completed","usage":{"input_tokens":1,'
            '"cached_input_tokens":0,"output_tokens":0,'
            '"reasoning_output_tokens":0}}\n'
        )
        with patched(body):
            with self.assertRaises(RuntimeError) as ctx:
                CodexRunner(FakeProject()).run_completion('p', 's', 'gpt-6.1-terra')
        self.assertIn('no output', str(ctx.exception))

    def test_nonzero_exit_with_junk_is_a_runtime_error(self):
        with patched('some non-json crash spew\n', exit_code=1):
            with self.assertRaises(RuntimeError):
                CodexRunner(FakeProject()).run_completion('p', 's', 'gpt-6.1-terra')

    # C4: failure classification must read TRUSTWORTHY text only (turn.failed /
    # CLI notices), never the JSONL transcript — item payloads embed repo content.
    _BILLING_REPO_LINES = (
        '{"type":"thread.started","thread_id":"t"}\n'
        '{"type":"turn.started"}\n'
        '{"type":"item.completed","item":{"id":"i1","type":"command_execution",'
        '"command":"grep -r billing src/","aggregated_output":'
        '"src/pay.ts: return 403 unauthorized billing error page",'
        '"exit_code":0,"status":"completed"}}\n'
    )

    def test_repo_content_never_classifies_a_crash_as_auth_expired(self):
        """A codex death WITHOUT turn.failed used to regex-scan the whole stdout:
        a SaaS repo mentioning '403'/'billing' turned an infra crash into 'your
        sign-in expired' — a no-retry, reconnect-panel lie."""
        with patched(self._BILLING_REPO_LINES, exit_code=1):
            with self.assertRaises(RuntimeError) as ctx:
                CodexRunner(FakeProject()).run_turn(
                    'p', 's', 'gpt-6.1-terra', '/tmp/proj', 5, 'CAP', None, None
                )
        self.assertNotIsInstance(ctx.exception, agent_sdk.AuthExpired)

    def test_successful_run_over_a_billing_repo_does_not_raise(self):
        """The reviewer's control: repo content carrying '403 unauthorized
        billing' on a run that SUCCEEDS must return normally."""
        body = (
            self._BILLING_REPO_LINES + '{"type":"item.completed","item":{"type":"agent_message",'
            '"text":"the billing page returns 403 for guests"}}\n'
            + '{"type":"turn.completed","usage":{"input_tokens":10,'
            '"cached_input_tokens":0,"output_tokens":5,'
            '"reasoning_output_tokens":0}}\n'
        )
        with patched(body, exit_code=0):
            result = CodexRunner(FakeProject()).run_turn(
                'p', 's', 'gpt-6.1-terra', '/tmp/proj', 5, 'CAP', None, None
            )
        self.assertIn('billing page', result.text)

    def test_cli_notice_lines_still_classify_auth(self):
        """The trustworthy channel keeps working: a non-JSONL CLI notice (stderr
        is merged into stdout) naming the auth failure maps to AuthExpired."""
        body = 'ERROR: 401 unauthorized — run codex login\n'
        with patched(body, exit_code=1):
            with self.assertRaises(agent_sdk.AuthExpired):
                CodexRunner(FakeProject()).run_completion('p', 's', 'gpt-6.1-terra')


if __name__ == '__main__':
    unittest.main()
