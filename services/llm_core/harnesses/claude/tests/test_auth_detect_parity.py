"""The runner's copy of the auth detector, checked against the original.

Runner PRODUCTION code may not import the orchestrator — the doctrine is
("separate services that never import each other… tests may cross-import;
production code may not"), which is why `services/runner/auth_detect.py` re-implements
`sdk_auth.detect_auth_failure` instead of reaching for it. A mirror whose promise is only
a comment is a promise nobody re-reads, so this file is the executable version.

TWO ASSERTIONS PER ROW, not one. Equality alone is satisfied by two identically-broken
detectors, and the failure mode this belt has actually shipped — twice, in both
directions on the same day — is a detector that is wrong rather than one that disagrees.
So every row below also carries the verdict it is SUPPOSED to produce.

THE CORPUS is the accumulated evidence, not invented inputs:
  • four refusals a dead credential has really produced (three observed live; the
    `Authentication_error:` shape is the one `_AUTH_HEAD_RE`'s wrapper was written around)
  • the answers a LIVE credential produced that the belt called a refusal — the two
    verbatim ones measured firing on 2026-09-02, the terse-rulebook shape described
    beside them, and the reply whose HEAD is the pasted error (the 600-char bound's row)
  • the Google rejection, which today's detector misses entirely (D3)
  • two REVIEW-shaped replies, which the shared detector calls refusals AND WHICH ARE
    NOT. That verdict is pinned here deliberately: it is the measured evidence that
    anchoring plus the length bound is NOT SUFFICIENT, and therefore the reason
    `review_gate`'s third guard (a `<<<ISSUES>>>` block suppresses the raise) exists.
    The fix belongs there, not here — a detector taught to special-case a review
    protocol would be the shared belt guessing at one caller's wire format. If a later
    change makes these two False in the detector itself, this file goes red and the
    author has to say which guard they moved and why.

Run from services/:
    python3 -m unittest llm_core.harnesses.claude.tests.test_auth_detect_parity -v
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(HERE)))))
from llm_core import sdk_auth  # noqa: E402
from llm_core.harnesses.claude.tests.test_completion_auth import (  # noqa: E402
    ANSWER_ABOUT_A_LOGIN_SCREEN,
    ANSWER_ABOUT_A_ROUTE,
    ANSWER_QUOTING_THE_ERROR_FIRST,
    LIVE_EXPIRED,
    LIVE_INVALID,
    LIVE_SIGNED_OUT,
)

# The fourth refusal shape. Not from the live log like its three siblings — it is the
# one `sdk_auth._AUTH_HEAD_RE`'s comment names by hand ("Stripping alone would have
# broken `Authentication_error: …`, whose match starts at char 0"), i.e. a shape the
# wrapper rule was specifically built to keep. Measured True today.
LIVE_AUTH_ERROR_LABEL = 'Authentication_error: invalid bearer token'

# RECONSTRUCTED, and labelled as such: sdk_auth.py:104-116 describes this third false
# positive ("a terse rulebook for a small JWT library, which legitimately says both
# `re-authenticate` and `401`") without quoting it. What matters is reproduced exactly —
# under the 600-char bound, auth vocabulary in the body and not at the head. Measured
# False today, so it pins anchoring rather than length.
TERSE_JWT_RULEBOOK = (
    '# tinyjwt — rulebook\n\n'
    '## Tests\npytest, one file per module.\n\n'
    '## Errors\nEvery verify() failure raises TokenError; the caller decides whether to '
    're-authenticate or return 401. Never log the raw token.\n\n'
    '## Style\nsingle quotes, 100 cols.'
)

# Google rejects a bad Gemini key with this exact sentence, and it is an API KEY, not a
# sign-in — the reason it gets its own copy. Today `detect_auth_failure` returns False
# for it (measured, with and without the `Error: ` label); D3 closes that gap.
GOOGLE_REJECTION = 'API key not valid. Please pass a valid API key.'

# What a REVIEWER writes about auth code. Real review prose, and today's detector says
# True for both — the finding leads with auth vocabulary, so the reply's HEAD matches.
# NOT A DEFECT IN THE DETECTOR, and not something to fix by widening it: the discriminator
# a text sniff cannot see is the protocol block, which is `review_gate`'s guard 3.
REVIEW_CLEAN_AUTH_HEAD = (
    'not logged in state is never cleared in session.py\n<<<ISSUES>>>\nNONE\n<<<END>>>'
)
REVIEW_FINDING_AUTH_HEAD = (
    're-authenticate is called twice in auth.py\n'
    '<<<ISSUES>>>\n'
    'auth.py:41 calls re-authenticate twice on a single expiry\n'
    '<<<END>>>'
)

# (label, text, is_a_refusal)
CORPUS = (
    ('refusal: 401 invalid', LIVE_INVALID, True),
    ('refusal: 401 expired', LIVE_EXPIRED, True),
    ('refusal: signed out', LIVE_SIGNED_OUT, True),
    ('refusal: auth_error label', LIVE_AUTH_ERROR_LABEL, True),
    ('answer: about a route', ANSWER_ABOUT_A_ROUTE, False),
    ('answer: about a login screen', ANSWER_ABOUT_A_LOGIN_SCREEN, False),
    ('answer: terse jwt rulebook', TERSE_JWT_RULEBOOK, False),
    ('answer: quotes the error first', ANSWER_QUOTING_THE_ERROR_FIRST, False),
    ('refusal: google rejected the key', GOOGLE_REJECTION, True),
    ('review: clean, auth prose at the head', REVIEW_CLEAN_AUTH_HEAD, True),
    ('review: finding, auth prose at the head', REVIEW_FINDING_AUTH_HEAD, True),
    ('empty', '', False),
    ('none', None, False),
)


def runner_detect():
    """`runner/auth_detect.py`, resolved LAZILY — it does not exist yet, and importing
    it at module scope would turn thirteen pinned rows into one collection error."""
    from runner import auth_detect

    return auth_detect


class MirrorParityTest(unittest.TestCase):
    def test_every_row_gets_the_same_verdict_from_both_copies(self):
        detect = runner_detect().detect_auth_failure
        for label, text, _ in CORPUS:
            with self.subTest(row=label):
                self.assertEqual(
                    detect(text),
                    sdk_auth.detect_auth_failure(text),
                    f'the runner and the orchestrator disagree about {label!r}',
                )


class CorrectnessTest(unittest.TestCase):
    """Parity is worthless if both copies are wrong together. These are the verdicts.

    Two of them (the review rows) are deliberately the verdict the product does NOT
    want. See the corpus note: that is where guard 3 comes from, and pinning it here is
    what stops someone "fixing" the shared detector into a review-protocol parser."""

    def test_the_orchestrator_copy_is_right(self):
        for label, text, want in CORPUS:
            with self.subTest(row=label):
                self.assertEqual(sdk_auth.detect_auth_failure(text), want)

    def test_the_runner_copy_is_right(self):
        detect = runner_detect().detect_auth_failure
        for label, text, want in CORPUS:
            with self.subTest(row=label):
                self.assertEqual(detect(text), want)


class BoundsAreMirroredTooTest(unittest.TestCase):
    """The rules the verdicts above depend on, asserted directly so a copy that
    happens to agree on this corpus but dropped a rule still fails.

    THE CORPUS ALONE PINS A CORPUS, NOT THE MIRROR — demonstrated: append one pattern to
    `sdk_auth._AUTH_FAILURE_PATTERNS` and not to the runner's copy and every row above
    stays green, because thirteen fixed inputs cannot notice a fourteenth shape. That is
    the exact drift the copy's existence is justified by catching, so the pattern list
    and the head wrapper are compared as LISTS below. This branch added a pattern to both
    files by hand; that was the author being careful, which is not a guard."""

    def test_the_pattern_list_is_the_same_list(self):
        self.assertEqual(
            [p.pattern for p in runner_detect()._AUTH_FAILURE_PATTERNS],
            [p.pattern for p in sdk_auth._AUTH_FAILURE_PATTERNS],
            'a pattern was added to one copy and not the other',
        )

    def test_the_head_wrapper_is_the_same_expression(self):
        self.assertEqual(
            runner_detect()._AUTH_HEAD_RE.pattern,
            sdk_auth._AUTH_HEAD_RE.pattern,
            'the two copies disagree about what may sit in front of a refusal',
        )

    def test_the_length_bound_is_the_same_number(self):
        self.assertEqual(runner_detect()._AUTH_REPLY_MAX_CHARS, sdk_auth._AUTH_REPLY_MAX_CHARS)

    def test_a_refusal_padded_past_the_bound_is_not_a_refusal_on_either_copy(self):
        padded = LIVE_INVALID + ' ' + ('x' * sdk_auth._AUTH_REPLY_MAX_CHARS)
        self.assertFalse(sdk_auth.detect_auth_failure(padded))
        self.assertFalse(runner_detect().detect_auth_failure(padded))

    def test_a_refusal_moved_off_the_head_is_not_a_refusal_on_either_copy(self):
        buried = 'Here is what I found. ' + LIVE_INVALID
        self.assertFalse(sdk_auth.detect_auth_failure(buried))
        self.assertFalse(runner_detect().detect_auth_failure(buried))


class ServiceBoundaryTest(unittest.TestCase):
    """The reason a copy exists at all. If the runner could just import the original,
    the mirror would be dead weight — so the thing that forces it is worth pinning."""

    def test_the_runner_copy_does_not_import_the_orchestrator(self):
        path = runner_detect().__file__
        with open(path, encoding='utf-8') as f:
            source = f.read()
        self.assertNotIn(
            'orchestrator',
            source,
            f'{path} reaches into the other service — production code may not '
            f'(separate services never import each other)',
        )


if __name__ == '__main__':
    unittest.main()
