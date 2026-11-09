"""A dead credential must not reach the user as raw CLI prose — on EITHER driver.
And a LIVE credential must never be told it is dead.

The bundled CLI does not raise on an expired or invalid token: it completes the turn
and hands the 401 back AS the assistant text.

CORRECTING THIS FILE'S OWN CLAIM. Until 2026-09-02 the paragraph here read "`run_turn`
has sniffed for that since 2026-07-28", and commit 8703510b says the same. Both were
FALSE: the belt only ever existed on the tool-free completion path
(`run_completion` / `_drive_completion`), and the local rulebook scan moved onto
`run_turn` — the AGENTIC tool loop — a day later in c1c44690, with no sniff anywhere
in it. A stale claim of coverage is worse than none, because it is quoted as evidence.

What each half cost, live:
  • 2026-08-21, `run_completion`: a freshly re-connected project ran the codebase scan
    and was shown "Failed to authenticate. API Error: 401 OAuth access token is
    invalid." Accurate, and unactionable — it names no product surface and no fix.
  • 2026-09-02, `run_turn`: worse than unactionable. The scan reported SUCCESS and
    stored that one sentence AS THE PROJECT'S RULEBOOK (nothing between the reply and
    `_finish_ok` objects to a non-empty string). Pinned end to end in
    `test_rulebook_auth.py`; this file pins the driver.
  • 2026-09-02, THE SAME DAY, the other way round: the belt itself fired on ordinary
    short answers, because it `search()`ed for auth words anywhere in any reply under
    600 chars. A signed-in user who asked why their route 401s was told their sign-in
    had expired — advice that cannot help, so their next turn failed identically. That
    is this belt's own failure mode, and the false-positive half of this suite exists
    because nothing here pinned it: every "real answer" fixture was either over the
    length gate or contained no auth vocabulary at all, so removing the gate entirely
    (`_AUTH_REPLY_MAX_CHARS = 10**9`) left the whole suite green.

Both classes are pinned here so the two paths cannot drift again: the 401 shape raises
authored copy, and a REAL answer that legitimately quotes a customer's own 401 page
never does — at any length.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from llm_core import agent_sdk, sdk_auth  # noqa: E402

# ── the phrasings a DEAD credential has actually produced, all three verbatim ──
LIVE_INVALID = 'Failed to authenticate. API Error: 401 OAuth access token is invalid.'
LIVE_EXPIRED = (
    'Failed to authenticate. API Error: 401 OAuth access token has expired. '
    'Re-authenticate to continue.'
)
# 2026-08-01, found only by running the e2e against the real model: the shape no
# pattern matched the first time it was seen.
LIVE_SIGNED_OUT = 'Not logged in · Please run /login'
LIVE_REFUSALS = (LIVE_INVALID, LIVE_EXPIRED, LIVE_SIGNED_OUT)

# ── real answers, on a VALID credential, that the belt used to call a 401 ─────
# Both measured against the shipped detector on 2026-09-02: it returned True for each.
# SHORT ON PURPOSE, and asserted below to stay under the length gate — a fixture that
# drifts over 600 chars stops pinning the thing it was written for and nobody notices.
ANSWER_ABOUT_A_ROUTE = (
    'Your `/api/users` route is mounted on a plain `Router()` with no `auth=`, so every '
    "request without a session cookie gets a **401 Unauthorized** from ninja's "
    'default handler. Add `SessionAuth(csrf=False)` to the router to fix it.'
)
ANSWER_ABOUT_A_LOGIN_SCREEN = 'The login screen shows 401 Unauthorized when the token is missing.'
HONEST_ANSWERS = (ANSWER_ABOUT_A_ROUTE, ANSWER_ABOUT_A_LOGIN_SCREEN)

# THE FIXTURE THAT KEEPS THE LENGTH BOUND HONEST — a real answer whose HEAD is the
# refusal, word for word, because the user pasted the error and the model echoed it
# before explaining it. Anchoring cannot save this one: only _AUTH_REPLY_MAX_CHARS can.
# It is why the 600-char bound stays rather than being replaced by the head rule.
ANSWER_QUOTING_THE_ERROR_FIRST = (
    LIVE_INVALID + '\n\n'
    'That sentence is coming from your own proxy, not from the upstream API. '
    '`session_view` catches every `HTTPError` from the auth service and re-renders the '
    "upstream body verbatim, so the browser shows the provider's words as if they were "
    'yours. Two consequences worth naming. First, the status is rewritten to 200 on the '
    'way out, so the front-end never sees the 401 and the retry loop in `useSession` '
    'keeps polling a dead session. Second, the body can carry provider detail you did '
    'not mean to publish. Return your own 401 with a short body and log the upstream '
    'text on the server side instead.'
)


class RaiseIfAuthFailureTest(unittest.TestCase):
    LIVE = LIVE_INVALID

    def test_the_live_message_raises_authored_copy(self):
        with self.assertRaises(sdk_auth.AuthExpired) as caught:
            sdk_auth.raise_if_auth_failure(self.LIVE)
        msg = str(caught.exception)
        self.assertEqual(msg, sdk_auth.AUTH_EXPIRED_MESSAGE)
        self.assertNotIn('401', msg, 'raw CLI status leaked into user-facing copy')
        self.assertNotIn('OAuth access token', msg, 'raw CLI prose leaked into copy')

    def test_the_expired_phrasing_raises_too(self):
        with self.assertRaises(sdk_auth.AuthExpired):
            sdk_auth.raise_if_auth_failure(LIVE_EXPIRED)

    def test_a_real_answer_passes_through(self):
        sdk_auth.raise_if_auth_failure('# RULEBOOK\n\n## Tests\nUse pytest.')

    def test_an_answer_ABOUT_a_login_screen_is_not_an_auth_failure(self):
        """The customer's own sign-in page is a thing this product's users discuss.
        Telling them their session expired because they asked about their login
        screen is the same lie pointed the other way.

        THESE FIXTURES USED TO BE ONE SENTENCE REPEATED `* 12` — padding whose only
        purpose was to clear 600 chars, so the length gate was the only thing under
        test and the short case (the one that actually shipped broken) was never
        exercised. They are now the two answers measured firing live, at their real
        length."""
        for answer in HONEST_ANSWERS:
            self.assertLess(
                len(answer),
                sdk_auth._AUTH_REPLY_MAX_CHARS,
                'fixture drifted over the length gate — it no longer pins anchoring',
            )
            sdk_auth.raise_if_auth_failure(answer)

    def test_the_raw_reply_reaches_the_local_log_only(self):
        seen = []
        with self.assertRaises(sdk_auth.AuthExpired):
            sdk_auth.raise_if_auth_failure(self.LIVE, log_detail_fn=lambda t: seen.append(t) or t)
        self.assertEqual(seen, [self.LIVE], 'the raw reply never reached the log')

    def test_the_default_log_line_names_the_reply_not_the_type_str(self):
        # `log_detail` takes an EXCEPTION and prefixes type(exc).__name__, so passing it
        # a str logged 'an auth failure: str: Failed to authenticate…'. 'str' is noise
        # in the one line an incident is read from.
        with self.assertLogs('orchestrator.agent_sdk', level='WARNING') as logged:
            with self.assertRaises(sdk_auth.AuthExpired):
                sdk_auth.raise_if_auth_failure(self.LIVE)
        line = '\n'.join(logged.output)
        self.assertIn('401 OAuth access token is invalid', line)
        self.assertNotIn('str:', line)

    def test_a_token_shape_in_the_reply_is_still_redacted_from_the_log(self):
        leaked = f'Failed to authenticate with sk-ant-oat01-{"d" * 40} — re-authenticate.'
        with self.assertLogs('orchestrator.agent_sdk', level='WARNING') as logged:
            with self.assertRaises(sdk_auth.AuthExpired):
                sdk_auth.raise_if_auth_failure(leaked)
        line = '\n'.join(logged.output)
        self.assertNotIn('sk-ant-oat01-dddd', line)
        self.assertIn('[redacted]', line)


class _StubStream:
    def __init__(self, messages):
        self._left = list(messages)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._left:
            raise StopAsyncIteration
        return self._left.pop(0)


class RunTurnAuthTest(unittest.TestCase):
    """THE AGENTIC DRIVER — `_run_async`, which is what the local rulebook scan runs on.

    A fake runner injected through `set_runner_factory` proves nothing here: the belt
    lives INSIDE this method, so a fake that mirrored it would keep passing while
    pinning nothing (the trap the rulebook's split doctrine names). So these drive the
    REAL `_run_async` against a stub SDK client — no subprocess, no live subscription,
    no re-implementation of the thing under test. Same shape as
    `test_chat_ceiling.RunAsyncCeilingTest`.
    """

    MODEL = 'claude-haiku-4-5-20251001'
    LIVE = LIVE_INVALID

    # A REAL rulebook answer that legitimately quotes the live 401 sentence, because it
    # is DOCUMENTING THE CUSTOMER'S OWN LOGIN SCREEN — the inverse case. Long, and
    # deliberately kept alongside the short fixtures above: the length bound is still a
    # guard, it is just no longer the ONLY one.
    REAL_RULEBOOK = (
        '# RULEBOOK\n\n## Auth\n\n'
        'The sign-in page POSTs to /api/session/ and renders the upstream body verbatim, '
        'so a signed-out visitor sees "Failed to authenticate. API Error: 401 OAuth '
        'access token is invalid." in the banner. Do NOT re-authenticate on a 401 from '
        'that endpoint — 401 Unauthorized there means the FORM was wrong.\n\n'
        '## Tests\n\n'
    ) + '- Keep every component under 300 lines; the sign-in page is the exception.\n' * 60

    def _drive(self, reply, tool_call=None):
        """Run one real turn whose entire assistant answer is `reply`.

        `tool_call` (bare tool name) fires the turn's OWN PreToolUse hook once before
        the answer arrives — the real gate, the real tally — so `TurnResult.tool_calls`
        is populated the way a live turn populates it, not by hand."""
        import asyncio
        from unittest import mock

        from claude_agent_sdk import AssistantMessage, TextBlock

        model = self.MODEL

        class StubClient:
            def __init__(self, options=None):
                self.options = options

            async def connect(self):
                pass

            async def query(self, *_a, **_k):
                if tool_call is None:
                    return
                hook = self.options.hooks['PreToolUse'][0].hooks[0]
                await hook(
                    {'tool_name': f'mcp__orch_chat_tools__{tool_call}', 'tool_input': {}},
                    'tool-use-1',
                    None,
                )

            def receive_response(self):
                return _StubStream([AssistantMessage(content=[TextBlock(text=reply)], model=model)])

            async def disconnect(self):
                pass

        runner = agent_sdk._AgentSDKRunner()
        # Ambient opt-in: _sdk_env refuses a credential-less call otherwise (that
        # refusal is pinned elsewhere; these tests are about the answer, not the env).
        with (
            mock.patch.dict(os.environ, {'VARIC_ALLOW_AMBIENT_AUTH': '1'}),
            mock.patch('claude_agent_sdk.ClaudeSDKClient', StubClient),
        ):
            return asyncio.run(runner._run_async('p', 's', model, None, 5, 'cap', None, None))

    def test_a_401_as_the_turns_answer_raises_authored_copy(self):
        with self.assertRaises(sdk_auth.AuthExpired) as caught:
            self._drive(self.LIVE)
        msg = str(caught.exception)
        self.assertEqual(msg, sdk_auth.AUTH_EXPIRED_MESSAGE)
        self.assertNotIn('401', msg, 'raw CLI status leaked into user-facing copy')
        self.assertNotIn('OAuth access token', msg, 'raw CLI prose leaked into copy')

    def test_every_live_refusal_phrasing_raises(self):
        for reply in LIVE_REFUSALS:
            with self.subTest(reply=reply):
                with self.assertRaises(sdk_auth.AuthExpired) as caught:
                    self._drive(reply)
                self.assertEqual(str(caught.exception), sdk_auth.AUTH_EXPIRED_MESSAGE)

    def test_the_raw_reply_reaches_the_local_log_only(self):
        # log_detail, never the raised message — the precedent set at the
        # run_completion call site. Token SHAPES are scrubbed on the way in.
        with self.assertLogs('orchestrator.agent_sdk', level='WARNING') as logged:
            with self.assertRaises(sdk_auth.AuthExpired):
                self._drive(self.LIVE)
        self.assertTrue(
            any('401 OAuth access token is invalid' in line for line in logged.output),
            f'the raw reply never reached the local log: {logged.output}',
        )

    def test_a_real_rulebook_quoting_a_401_page_passes_through_untouched(self):
        self.assertGreater(len(self.REAL_RULEBOOK), sdk_auth._AUTH_REPLY_MAX_CHARS)
        self.assertIn('401 OAuth access token is invalid', self.REAL_RULEBOOK)
        result = self._drive(self.REAL_RULEBOOK)
        self.assertEqual(result.text, self.REAL_RULEBOOK)

    def test_a_SHORT_answer_that_mentions_a_401_passes_through_untouched(self):
        """THE FALSE POSITIVE THAT SHIPPED. Both of these were measured returning True
        from the detector on a valid credential, and both are far under the length
        gate — which is why the gate was never what protected an honest answer.

        Streaming chat made it worse than the banner suggests: chat_run.py has already
        streamed and persisted this exact text before the belt fires, so the user was
        shown the right answer and then told their sign-in was dead."""
        for answer in HONEST_ANSWERS:
            with self.subTest(answer=answer[:40]):
                self.assertLess(len(answer), sdk_auth._AUTH_REPLY_MAX_CHARS)
                self.assertEqual(self._drive(answer).text, answer)

    def test_a_LONG_answer_that_OPENS_with_the_401_still_passes_through(self):
        """Guard 3, and the reason it is not deleted. Here the refusal IS the head of
        the reply — the model echoed the error the user pasted before explaining it —
        so anchoring is no help and the 600-char bound is the only thing standing
        between an honest answer and a false "you are signed out"."""
        self.assertGreater(len(ANSWER_QUOTING_THE_ERROR_FIRST), sdk_auth._AUTH_REPLY_MAX_CHARS)
        self.assertTrue(ANSWER_QUOTING_THE_ERROR_FIRST.startswith(LIVE_INVALID))
        self.assertEqual(
            self._drive(ANSWER_QUOTING_THE_ERROR_FIRST).text, ANSWER_QUOTING_THE_ERROR_FIRST
        )

    def test_a_turn_that_MADE_TOOL_CALLS_is_never_read_as_signed_out(self):
        """Guard 2, and it is free: a dead credential makes ZERO tool calls — every 401
        in the e2e logs reads `0 tool call(s) {}`. So a turn that actually grepped the
        repo ran on a live credential, whatever its prose looks like.

        The asymmetry matters and is pinned by the sibling test above: >0 calls proves
        LIVE, 0 proves nothing, so this may only ever SUPPRESS a raise."""
        result = self._drive(self.LIVE, tool_call='grep_code')
        self.assertEqual(result.tool_calls, {'grep_code': 1}, 'the real hook did not tally')
        self.assertEqual(result.text, self.LIVE)

    def test_the_tool_call_suppression_does_not_leak_to_a_toolless_turn(self):
        # The same reply, same driver, no tool call — must still raise. Without this,
        # a bug that populated tool_calls unconditionally would silently disable the
        # whole belt and every other test here would stay green.
        with self.assertRaises(sdk_auth.AuthExpired):
            self._drive(self.LIVE)


class RunCompletionAuthTest(unittest.TestCase):
    """THE TOOL-FREE DRIVER — the real `run_completion` (cold path) over a stub client,
    so the same three refusals and the same honest answers are pinned on BOTH drivers.
    A belt on only one of the two is the defect R233 exists for."""

    MODEL = 'claude-haiku-4-5-20251001'

    def _drive(self, reply):
        from unittest import mock

        from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

        class StubClient:
            def __init__(self, options=None):
                pass

            async def connect(self):
                pass

            async def query(self, *_a, **_k):
                pass

            async def receive_response(self):
                yield AssistantMessage(content=[TextBlock(text=reply)], model='m')
                yield ResultMessage(
                    subtype='success',
                    duration_ms=1,
                    duration_api_ms=1,
                    is_error=False,
                    num_turns=1,
                    session_id='cli-conv-1',
                    usage={'input_tokens': 1, 'output_tokens': 1},
                )

            async def disconnect(self):
                pass

        runner = agent_sdk._AgentSDKRunner()
        with (
            mock.patch.dict(os.environ, {'VARIC_ALLOW_AMBIENT_AUTH': '1', 'VARIC_WARM_SDK': '0'}),
            mock.patch('claude_agent_sdk.ClaudeSDKClient', StubClient),
        ):
            return runner.run_completion('p', 's', self.MODEL)

    def test_every_live_refusal_phrasing_raises(self):
        for reply in LIVE_REFUSALS:
            with self.subTest(reply=reply):
                with self.assertRaises(sdk_auth.AuthExpired) as caught:
                    self._drive(reply)
                self.assertEqual(str(caught.exception), sdk_auth.AUTH_EXPIRED_MESSAGE)

    def test_a_SHORT_answer_that_mentions_a_401_passes_through_untouched(self):
        # The tool-free path is EQUALLY capable of returning a short answer about a
        # login screen — which is why anchoring went into the shared detector rather
        # than into an agentic-only variant.
        for answer in HONEST_ANSWERS:
            with self.subTest(answer=answer[:40]):
                self.assertEqual(self._drive(answer).text, answer)


if __name__ == '__main__':
    unittest.main()
