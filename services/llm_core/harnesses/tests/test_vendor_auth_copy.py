"""D3: a 401 answered by codex must name THAT vendor's reconnect.

`sdk_result.turn_result` took the auth belt on 2026-09-02 and hard-coded
`AUTH_EXPIRED_MESSAGE` — the CLAUDE copy. Routing the other two drivers through it as-is
would tell a Codex user to "open this project's Claude access and hit Reconnect Claude
subscription", which is advice for a credential they do not have and cannot fix. Worse,
it is INVISIBLE to any type-level test: all three constants raise the same `AuthExpired`,
so `assertRaises(AuthExpired)` is green either way. The only thing that catches it is
asserting the STRING.

THE PLUMBING, one optional argument the whole way down:
    sdk_result.turn_result(..., auth_message=None)
      -> sdk_auth.raise_if_auth_failure(text, log_detail_fn=None, message=None)
        -> raise AuthExpired(message or AUTH_EXPIRED_MESSAGE)
Each driver hoists `auth_copy` ONCE before its failure gate and uses that one local in
both the gate's raise and the return — so the vendor's copy cannot be right in the
error-event branch (where it already is) and wrong in the answer-body branch.

THE GOOGLE PATTERN. `detect_auth_failure` missed Google's rejection entirely — measured,
with and without an `Error: ` label — so one anchored pattern joins
`_AUTH_FAILURE_PATTERNS`. It matches an assistant REPLY, anchored: an answer that mentions a
rejected key mid-sentence is a normal answer (`GoogleReplyPlaneTest`).

Run from services/:
    python3 -m unittest llm_core.harnesses.tests.test_vendor_auth_copy -v
"""

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
from llm_core import sdk_auth, sdk_result  # noqa: E402
from llm_core.harnesses.codex.runner import CodexRunner  # noqa: E402
from llm_core.harnesses.codex.tests import codex_runner_harness as cxh  # noqa: E402

REFUSAL = 'Failed to authenticate. API Error: 401 OAuth access token is invalid.'
GOOGLE_REJECTION = 'API key not valid. Please pass a valid API key.'
CODEX_MODEL = 'gpt-5.6-terra'

# A SHORT, REAL ANSWER THAT TALKS ABOUT SIGNING IN. The sniff on both drivers lives
# inside the shared `_call`, which also serves `run_completion` — where `tool_calls` is
# always empty, so the tool-call suppressor is ALWAYS disarmed and the text detector is
# the only thing standing between a user's answer and a false `AuthExpired`. The
# ordinary-answer rows below it ('The magic number is 8817.') cannot fail that way: they
# carry no auth vocabulary at all, so they would pass against a detector that had been
# replaced by `'auth' in text`. This one has the vocabulary and is under the 600-char
# bound; what saves it is anchoring — it leads with an answer, not with a refusal.
ANSWER_ABOUT_A_LOGIN_BUG = 'Yes. The bug is in session.py: the not-logged-in flag is never cleared.'


def _wire(evt):
    return json.dumps(evt, separators=(',', ':')) + '\n'


def codex_body(text, *, tool=False):
    """A codex turn whose whole answer is `text`. With `tool=True` an `item.started`
    command_execution lands first — that is the event the tally counts, so this is how a
    live turn populates `TurnResult.tool_calls`, not a hand-built dict."""
    lines = [_wire({'type': 'thread.started', 'thread_id': 't'}), _wire({'type': 'turn.started'})]
    if tool:
        cmd = '/bin/zsh -lc "sed -n 1,10p session.py"'
        for phase, status in (('item.started', 'in_progress'), ('item.completed', 'completed')):
            lines.append(
                _wire(
                    {
                        'type': phase,
                        'item': {
                            'id': 'i1',
                            'type': 'command_execution',
                            'command': cmd,
                            'aggregated_output': '',
                            'exit_code': None if status == 'in_progress' else 0,
                            'status': status,
                        },
                    }
                )
            )
    lines.append(
        _wire(
            {'type': 'item.completed', 'item': {'id': 'i0', 'type': 'agent_message', 'text': text}}
        )
    )
    lines.append(
        _wire(
            {
                'type': 'turn.completed',
                'usage': {
                    'input_tokens': 10,
                    'cached_input_tokens': 0,
                    'output_tokens': 2,
                    'reasoning_output_tokens': 0,
                },
            }
        )
    )
    return ''.join(lines)


def run_codex(body):
    with cxh.patched(body):
        return CodexRunner(cxh.FakeProject()).run_turn(
            'p', 'SYS', CODEX_MODEL, '/tmp/proj', 5, 'CAP', None, None
        )


class PlumbingTest(unittest.TestCase):
    """The two seams the drivers ride. Unit-level, because a driver test alone cannot
    say WHERE the copy was lost."""

    def test_raise_if_auth_failure_honours_a_caller_supplied_message(self):
        with self.assertRaises(sdk_auth.AuthExpired) as caught:
            sdk_auth.raise_if_auth_failure(REFUSAL, message=sdk_auth.AUTH_EXPIRED_MESSAGE_CODEX)
        self.assertEqual(str(caught.exception), sdk_auth.AUTH_EXPIRED_MESSAGE_CODEX)

    def test_the_default_stays_the_claude_copy(self):
        # Every existing caller passes nothing. The new argument may not move them.
        with self.assertRaises(sdk_auth.AuthExpired) as caught:
            sdk_auth.raise_if_auth_failure(REFUSAL)
        self.assertEqual(str(caught.exception), sdk_auth.AUTH_EXPIRED_MESSAGE)

    def test_turn_result_carries_the_message_through(self):
        with self.assertRaises(sdk_auth.AuthExpired) as caught:
            sdk_result.turn_result(
                [REFUSAL], 1, 1, None, {}, auth_message=sdk_auth.AUTH_EXPIRED_MESSAGE_CODEX
            )
        self.assertEqual(str(caught.exception), sdk_auth.AUTH_EXPIRED_MESSAGE_CODEX)

    def test_turn_result_without_the_argument_is_unchanged(self):
        with self.assertRaises(sdk_auth.AuthExpired) as caught:
            sdk_result.turn_result([REFUSAL], 1, 1, None, {})
        self.assertEqual(str(caught.exception), sdk_auth.AUTH_EXPIRED_MESSAGE)

    def test_tool_calls_still_suppress_whatever_copy_was_supplied(self):
        res = sdk_result.turn_result(
            [REFUSAL],
            1,
            1,
            None,
            {'read_file': 1},
            auth_message=sdk_auth.AUTH_EXPIRED_MESSAGE_CODEX,
        )
        self.assertEqual(res.text, REFUSAL)


class CodexDriverTest(unittest.TestCase):
    def test_a_401_answered_as_the_reply_raises_the_codex_copy(self):
        with self.assertRaises(sdk_auth.AuthExpired) as caught:
            run_codex(codex_body(REFUSAL))
        msg = str(caught.exception)
        self.assertEqual(msg, sdk_auth.AUTH_EXPIRED_MESSAGE_CODEX)
        # The bug this file exists for: same type, wrong vendor, invisible to
        # assertRaises. Named explicitly so a regression reads as one line, not a diff.
        self.assertNotEqual(msg, sdk_auth.AUTH_EXPIRED_MESSAGE)
        self.assertNotIn('401', msg, 'raw CLI status leaked into user-facing copy')

    def test_a_tool_call_suppresses_the_raise(self):
        # A dead credential makes zero tool calls. One is near-proof it is live, so the
        # sniff must not fire however the closing sentence reads.
        res = run_codex(codex_body(REFUSAL, tool=True))
        self.assertEqual(res.text, REFUSAL)
        self.assertTrue(sum(res.tool_calls.values()), 'fixture tallied no tool call')

    def test_an_ordinary_answer_is_untouched(self):
        self.assertEqual(
            run_codex(codex_body('The magic number is 8817.')).text, 'The magic number is 8817.'
        )

    def test_a_short_answer_ABOUT_signing_in_is_returned_not_raised(self):
        """The row the magic-number one cannot cover: auth vocabulary, no tool calls,
        under the length bound — everything a false positive needs except a refusal at
        the head. Raising here would hand a `run_completion` caller an AuthExpired for
        the answer they asked for."""
        self.assertLess(len(ANSWER_ABOUT_A_LOGIN_BUG), sdk_auth._AUTH_REPLY_MAX_CHARS)
        self.assertFalse(sdk_auth.detect_auth_failure(ANSWER_ABOUT_A_LOGIN_BUG))
        res = run_codex(codex_body(ANSWER_ABOUT_A_LOGIN_BUG))
        self.assertEqual(res.text, ANSWER_ABOUT_A_LOGIN_BUG)
        self.assertFalse(sum((res.tool_calls or {}).values()), 'the tool suppressor covered it')


class GoogleReplyPlaneTest(unittest.TestCase):
    """Google's rejection, answered as the reply, is a credential failure; an answer that
    merely quotes it is not."""

    def test_the_reply_plane_classifies_it(self):
        self.assertTrue(sdk_auth.detect_auth_failure(GOOGLE_REJECTION))

    def test_the_reply_plane_classifies_it_behind_an_error_label(self):
        self.assertTrue(sdk_auth.detect_auth_failure(f'Error: {GOOGLE_REJECTION}'))

    def test_an_answer_about_someone_elses_rejected_key_is_not_a_refusal(self):
        answer = (
            'Your deploy is failing because Google returns "API key not valid. Please '
            'pass a valid API key." for the build key — rotate it in the project settings.'
        )
        self.assertLess(len(answer), sdk_auth._AUTH_REPLY_MAX_CHARS)
        self.assertFalse(sdk_auth.detect_auth_failure(answer))


if __name__ == '__main__':
    unittest.main()
