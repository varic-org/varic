"""D1 LAYER 1: the review sites' auth belt, and the three guards that make it safe.

The bundled `claude` CLI does not raise on a dead credential: exit 0, `is_error: false`,
and the 401 comes back AS THE ASSISTANT'S ANSWER. At a review site that answer parses to
zero issues, so the ticket sails through review having been reviewed by nothing.

The new home is `runner/review_gate.review_issues(res, model=...)`: extract prose, sniff
for a refusal, RAISE if it is one, otherwise parse. `chainsteps.py` needs no change —
its existing handler already catches and prints
`Bughunter review: failed (…) — proceeding`.

THE GUARD SET, in order, and why each one is here:

  1. PROSE EXTRACTION (`review.assistant_text_for`) — a PRECONDITION, not a guard.
     Without it the detector is matching JSON scaffolding (`{"type":"system",…`), whose
     head is a brace, so no anchored pattern can ever fire and the belt is dead code
     that reads as shipped. It also fixes Finding A (test_review_transport.py).

  2. HEAD-ANCHORING + the 600-char bound, inherited from the orchestrator's detector.
     Necessary, and DEMONSTRABLY NOT SUFFICIENT — see the table below.

  3. `<<<ISSUES>>>…<<<END>>>` PRESENT ⇒ SUPPRESS THE RAISE, UNCONDITIONALLY. Load-bearing.
     This is the structural analogue of `tool_calls > 0` in `sdk_result.turn_result`:
     PROTOCOL evidence, not text evidence; suppress-only, so it can never CAUSE a raise;
     and unforgeable by a dead credential, whose refusal IS the entire reply and which
     therefore never emits the block.

WHY GUARD 3 IS NOT OPTIONAL. Measured against today's shipped `sdk_auth.detect_auth_failure`
— all three are REAL review prose a reviewer writes about auth code, and two of them are
called a signed-out session:

    reviewer output                                              detector says
    ---------------------------------------------------------   -------------
    'not logged in state is never cleared in session.py'  +block     True
    're-authenticate is called twice in auth.py'          +block     True
    block first, finding mentions 'Failed to authenticate'          False

A True there is destructive, not merely noisy: the review raises, the findings are
discarded, and a ticket with real correctness bugs is reported as an infra failure.

Run: python3 -m unittest runner.tests.test_review_gate
"""

import json
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
try:
    import runtime_claude as rc
except ImportError:  # pragma: no cover - flat/package dual import
    from runner.runtime import claude as rc


def rg():
    """`runner/review_gate.py`, imported LAZILY because it does not exist yet.

    At module scope its absence would collapse every behaviour pinned below into one
    collection error, and the implementer would learn only that a file is missing —
    not which twelve things it owes."""
    try:
        import review_gate
    except ImportError:  # pragma: no cover - flat/package dual import
        from runner import review_gate
    return review_gate


MODEL = 'claude-opus-4-8'
CODEX_MODEL = 'gpt-5.6-terra'

# ── what a DEAD credential actually answers with, verbatim ───────────────────
# Both observed live; both are the WHOLE reply, which is what makes them refusals.
REFUSAL_401 = 'Failed to authenticate. API Error: 401 OAuth access token is invalid.'
REFUSAL_SIGNED_OUT = 'Not logged in · Please run /login'
REFUSALS = (REFUSAL_401, REFUSAL_SIGNED_OUT)

# ── REAL review prose about auth code. None of these is a refusal. ───────────
# The first two are what anchoring alone gets wrong: the reviewer's finding leads with
# auth vocabulary, so the reply's HEAD matches, and only the protocol block saves them.
REVIEW_CLEAN_AUTH_HEAD = (
    'not logged in state is never cleared in session.py\n<<<ISSUES>>>\nNONE\n<<<END>>>'
)
REVIEW_FINDING_AUTH_HEAD = (
    're-authenticate is called twice in auth.py\n'
    '<<<ISSUES>>>\n'
    'auth.py:41 calls re-authenticate twice on a single expiry\n'
    '<<<END>>>'
)
REVIEW_BLOCK_FIRST = '<<<ISSUES>>>\nFailed to authenticate is not handled in login.py\n<<<END>>>'
_AUTH_WORDS = re.compile(r'sign[- ]?in|auth|credential|log ?in', re.I)


def claude_stream(assistant_text):
    """The lines a real `claude --output-format stream-json --verbose` run emits."""
    events = [
        {'type': 'system', 'subtype': 'init', 'session_id': 's1', 'tools': []},
        {
            'type': 'assistant',
            'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': assistant_text}]},
        },
        {'type': 'result', 'subtype': 'success', 'is_error': False, 'result': assistant_text},
    ]
    return [json.dumps(e, separators=(',', ':')) + '\n' for e in events]


def codex_stream(assistant_text):
    """The codex-dialect equivalent — a different event vocabulary entirely, which is
    why guard 1 has to be `assistant_text_for` and not a claude-only extractor."""
    events = [
        {'type': 'thread.started', 'thread_id': 't'},
        {'type': 'turn.started'},
        {
            'type': 'item.completed',
            'item': {'id': 'item_0', 'type': 'agent_message', 'text': assistant_text},
        },
        {'type': 'turn.completed', 'usage': {'input_tokens': 10, 'output_tokens': 2}},
    ]
    return [json.dumps(e, separators=(',', ':')) + '\n' for e in events]


def runtime_result(lines):
    """The RuntimeResult the ADAPTER builds — `.text` is `''.join(lines)`
    (runtime.py:60-62). Never hand-assembled: the shape under test IS the transport.

    The claude adapter is used as the CARRIER even for the codex lines below. That is
    not sloppiness: `RuntimeResult` is one shared dataclass, `assistant_text_for`
    branches on the MODEL rather than on which adapter filled it, and building the
    result here through a real adapter is what keeps `.text` honest."""
    completed = subprocess.CompletedProcess(['claude'], 0, stdout=''.join(lines), stderr='')
    with mock.patch.object(rc.subprocess, 'run', return_value=completed):
        return rc.RUNTIME.run(prompt='P', model=MODEL, stream=False)


class DeadCredentialRaisesTest(unittest.TestCase):
    """A refusal must stop the review, loudly. Silence here is a ticket reviewed by
    nobody and reported as reviewed."""

    def test_each_verbatim_refusal_raises(self):
        for refusal in REFUSALS:
            with self.subTest(refusal=refusal[:40]):
                res = runtime_result(claude_stream(refusal))
                with self.assertRaises(RuntimeError) as caught:
                    rg().review_issues(res, model=MODEL)
                # A RuntimeError on purpose (same doctrine as the orchestrator's
                # AuthExpired): chainsteps' handler prints str(exc), so the message has
                # to say what went wrong rather than name a type.
                self.assertRegex(str(caught.exception), _AUTH_WORDS)

    def test_a_refusal_on_the_codex_dialect_raises_too(self):
        """Guard 1 is `assistant_text_for`, which is vendor-aware. A claude-only
        extractor would return '' here and the belt would never fire for a codex
        reviewer — the exact cross-vendor hole `assistant_text_for` was written for."""
        res = runtime_result(codex_stream(REFUSAL_401))
        with self.assertRaises(RuntimeError):
            rg().review_issues(res, model=CODEX_MODEL)


class FailedRunIsNotCleanTest(unittest.TestCase):
    """A codex reviewer on a dead key says nothing: its stream is a failed turn, no prose."""

    def test_a_failed_codex_turn_raises_instead_of_reading_clean(self):
        lines = [
            json.dumps({'type': 'turn.started'}) + '\n',
            json.dumps(
                {
                    'type': 'turn.failed',
                    'error': {'message': '401 Unauthorized: Incorrect API key provided'},
                }
            )
            + '\n',
        ]
        res = runtime_result(lines)
        res.lines = lines
        with self.assertRaises(RuntimeError) as caught:
            rg().review_issues(res, model=CODEX_MODEL)
        self.assertIn('could not run', str(caught.exception))


class ProtocolBlockSuppressesTest(unittest.TestCase):
    """GUARD 3. Every row here is real review prose that today's anchored detector
    calls a signed-out session. The block is the proof the model was alive."""

    def _issues(self, text):
        return rg().review_issues(runtime_result(claude_stream(text)), model=MODEL)

    def test_a_clean_review_whose_head_is_auth_prose_does_not_raise(self):
        self.assertEqual(self._issues(REVIEW_CLEAN_AUTH_HEAD), [])

    def test_a_finding_whose_head_is_auth_prose_survives_intact(self):
        # The destructive case: raising here discards a real correctness finding and
        # reports the ticket as an infra failure.
        self.assertEqual(
            self._issues(REVIEW_FINDING_AUTH_HEAD),
            ['auth.py:41 calls re-authenticate twice on a single expiry'],
        )

    def test_a_finding_that_quotes_the_refusal_verbatim_survives(self):
        self.assertEqual(
            self._issues(REVIEW_BLOCK_FIRST),
            ['Failed to authenticate is not handled in login.py'],
        )

    def test_the_block_suppresses_even_when_the_reply_leads_with_the_refusal(self):
        """UNCONDITIONALLY. Guard 3 is protocol evidence, so it does not get to be
        overruled by how auth-shaped the prose in front of it looks — that judgement is
        exactly what guards 1 and 2 have already been shown to get wrong."""
        self.assertEqual(self._issues(f'{REFUSAL_401}\n\n<<<ISSUES>>>\nNONE\n<<<END>>>'), [])


class OrdinaryReviewsAreUnaffectedTest(unittest.TestCase):
    """The gate replaces `_parse_review_issues(res.text)` at both sites, so it owes
    every behaviour that function had — including Finding A's fix."""

    def _issues(self, text):
        return rg().review_issues(runtime_result(claude_stream(text)), model=MODEL)

    def test_a_clean_review_yields_no_issues(self):
        self.assertEqual(self._issues('Looks fine.\n\n<<<ISSUES>>>\nNONE\n<<<END>>>'), [])

    def test_issue_lines_are_returned_with_their_case_preserved(self):
        self.assertEqual(
            self._issues('<<<ISSUES>>>\nNull deref in Foo.Bar\nOff-by-one in x\n<<<END>>>'),
            ['Null deref in Foo.Bar', 'Off-by-one in x'],
        )

    def test_no_block_and_no_refusal_is_simply_empty(self):
        # A reviewer that ignored the protocol is not a credential failure. Advisory
        # stages fail soft; this one must not become a new way to block a ticket.
        self.assertEqual(self._issues('I could not find anything worth reporting.'), [])


class SiteWiringTest(unittest.TestCase):
    """Both review sites must go through the gate — a belt on one of two doors is a
    belt on neither, and this is the pair that already drifted once (Finding A)."""

    def _run_site(self, fn, module, text):
        res = runtime_result(claude_stream(text))
        diff = subprocess.CompletedProcess(['git'], 0, stdout='diff --git a/a b/a\n+x\n', stderr='')
        with (
            mock.patch.object(module, 'run_model', return_value=res),
            mock.patch.object(module.subprocess, 'run', return_value=diff),
            mock.patch.object(module, '_BUGHUNTER_PERSONA', 'BUGHUNTER', create=True),
            mock.patch.object(module, '_ARCHITECT_PERSONA', 'ARCHITECT', create=True),
        ):
            return fn(
                {'id': 'T-1', 'raw_markdown': 'do the thing'},
                '/tmp/x',
                'HEAD~1',
                MODEL,
                'http://x',
                'tok',
            )

    def test_bughunter_review_raises_on_a_dead_credential(self):
        try:
            import main as rm
        except ImportError:  # pragma: no cover - flat/package dual import
            from runner import main as rm
        with self.assertRaises(RuntimeError):
            self._run_site(rm._bughunter_review, rm, REFUSAL_401)

    def test_architect_review_raises_on_a_dead_credential(self):
        try:
            import main as rm
            import review as rv
        except ImportError:  # pragma: no cover - flat/package dual import
            from runner import main as rm
            from runner import review as rv
        with self.assertRaises(RuntimeError):
            self._run_site(rv._architect_review, rm, REFUSAL_401)


if __name__ == '__main__':
    unittest.main()
