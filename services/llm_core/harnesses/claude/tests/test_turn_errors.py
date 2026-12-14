"""A turn the CLI reports as an ERROR is that failure, never the model's answer.

The CLI does not raise when the API refuses: it hands the refusal back as an ordinary
TextBlock ("Credit balance is too low") and flags only its closing ResultMessage. Read as
an answer, an out-of-credit key became "Not finished — reply below to carry on" (self-host
e2e, 2026-10-03).

Run: PYTHONPATH=services python3 -m unittest llm_core.harnesses.claude.tests.test_turn_errors -v
"""

import asyncio
import unittest

from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from ....runtime.scrub import AuthoredRefusal
from ...claude.auth import AUTH_EXPIRED_MESSAGE, AuthExpired
from ...claude.result import ModelRefused
from ...claude.stream import _drive_completion
from ...claude.turnkit import Turn


def _result(is_error, result, subtype='success', status=None):
    return ResultMessage(
        subtype=subtype,
        duration_ms=1,
        duration_api_ms=1,
        is_error=is_error,
        num_turns=1,
        session_id='s',
        result=result,
        usage={'input_tokens': 3, 'output_tokens': 2},
        api_error_status=status,
    )


def _said(text, error=None):
    return AssistantMessage(content=[TextBlock(text=text)], model='m', error=error)


class TurnErrorTest(unittest.TestCase):
    def setUp(self):
        self.deltas, self.rounds = [], []
        self.turn = Turn(
            5,
            'cap',
            None,
            self.deltas.append,
            on_round=lambda text, ids: self.rounds.append(text),
        )

    def _run(self, *messages):
        for m in messages:
            self.turn.take(m)
        return self.turn.result()

    def test_out_of_credit_is_the_named_credit_refusal(self):
        with self.assertRaises(ModelRefused) as got:
            self._run(
                _said('Credit balance is too low', error='billing_error'),
                _result(True, 'Credit balance is too low'),
            )
        self.assertIn('out of API credit', str(got.exception))
        self.assertIsInstance(got.exception, AuthoredRefusal)
        self.assertEqual(self.deltas, [], 'the refusal streamed as if the model said it')
        self.assertEqual(self.rounds, [], 'the refusal reached the conversation as a round')

    def test_a_prompt_too_long_for_the_window_says_it_did_not_fit(self):
        with self.assertRaises(ModelRefused) as got:
            self._run(
                _said('Prompt is too long', error='invalid_request'),
                _result(True, 'Prompt is too long'),
            )
        self.assertTrue(got.exception.overflow)
        with self.assertRaises(ModelRefused) as other:
            self._run(_result(True, 'Credit balance is too low'))
        self.assertFalse(other.exception.overflow)

    def test_credit_balance_in_the_result_alone_is_named(self):
        with self.assertRaises(ModelRefused) as got:
            self._run(
                _said('Credit balance is too low'), _result(True, 'Credit balance is too low')
            )
        self.assertIn('out of API credit', str(got.exception))
        self.assertEqual(got.exception.provider, 'anthropic')

    def test_a_rejected_key_is_an_auth_failure_naming_the_key(self):
        self.turn.api_key = True
        with self.assertRaises(AuthExpired) as got:
            self._run(
                _said('Invalid API key', error='authentication_failed'),
                _result(True, 'Invalid API key', status=401),
            )
        self.assertIn('rejected this credential', str(got.exception))

    def test_any_other_error_is_a_model_error_not_an_answer(self):
        with self.assertRaises(ModelRefused) as got:
            self._run(
                _said('API Error: 500 overloaded'), _result(True, 'API Error: 500 overloaded')
            )
        self.assertNotIn('500', str(got.exception), 'vendor text leaked into authored copy')
        self.assertIn('error instead of an answer', str(got.exception))

    def test_a_normal_turn_is_unchanged(self):
        out = self._run(_said('all good'), _result(False, 'all good'))
        self.assertEqual(out.text, 'all good')
        self.assertEqual((out.tokens_input, out.tokens_output), (3, 2))
        self.assertEqual(self.deltas, ['all good'])
        self.assertEqual(self.rounds, ['all good'])

    def test_running_out_of_turns_is_not_a_refusal(self):
        out = self._run(_said('partial'), _result(True, None, subtype='error_max_turns'))
        self.assertEqual(out.text, 'partial')

    def test_a_rejected_subscription_gets_the_sign_in_copy(self):
        with self.assertRaises(AuthExpired) as got:
            self._run(_said('x', error='authentication_failed'), _result(True, 'x'))
        self.assertEqual(str(got.exception), AUTH_EXPIRED_MESSAGE)


class _Client:
    def __init__(self, *messages):
        self.messages = messages

    def receive_response(self):
        async def gen():
            for m in self.messages:
                yield m

        return gen()


async def _sent():
    return None


class CompletionErrorTest(unittest.TestCase):
    """The one-shot completion loop reads the same flag."""

    def _drive(self, *messages):
        return asyncio.run(_drive_completion(_Client(*messages), _sent, 'm', None))

    def test_out_of_credit_is_the_named_credit_refusal(self):
        with self.assertRaises(ModelRefused) as got:
            self._drive(
                _said('Credit balance is too low', error='billing_error'),
                _result(True, 'Credit balance is too low'),
            )
        self.assertIn('out of API credit', str(got.exception))

    def test_a_normal_completion_is_unchanged(self):
        self.assertEqual(self._drive(_said('ok'), _result(False, 'ok'))[0], 'ok')


if __name__ == '__main__':
    unittest.main()
