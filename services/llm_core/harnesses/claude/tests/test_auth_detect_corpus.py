"""`sdk_auth.detect_auth_failure` against the replies it has really been shown.

Each row carries the verdict it is SUPPOSED to produce:
  • four refusals a dead credential produces (`Authentication_error:` is the shape
    `_AUTH_HEAD_RE`'s wrapper keeps)
  • answers a LIVE credential produced that only talk about auth: two verbatim ones, a terse
    rulebook, and a reply whose HEAD is the pasted error (the 600-char bound's row)
  • the Google rejection of a bad API key
  • two REVIEW-shaped replies whose head is auth vocabulary. The detector calls them refusals:
    a text sniff cannot see a protocol block, so a caller that parses one guards for itself.

Run from services/:
    python3 -m unittest llm_core.harnesses.claude.tests.test_auth_detect_corpus -v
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

# The shape `sdk_auth._AUTH_HEAD_RE`'s wrapper keeps: its match starts at char 0.
LIVE_AUTH_ERROR_LABEL = 'Authentication_error: invalid bearer token'

# Under the 600-char bound, auth vocabulary in the body and not at the head: pins anchoring.
TERSE_JWT_RULEBOOK = (
    '# tinyjwt — rulebook\n\n'
    '## Tests\npytest, one file per module.\n\n'
    '## Errors\nEvery verify() failure raises TokenError; the caller decides whether to '
    're-authenticate or return 401. Never log the raw token.\n\n'
    '## Style\nsingle quotes, 100 cols.'
)

# Google's rejection of a bad Gemini key: an API key, not a sign-in.
GOOGLE_REJECTION = 'API key not valid. Please pass a valid API key.'

# What a reviewer writes about auth code: the finding leads with auth vocabulary.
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


class CorrectnessTest(unittest.TestCase):
    def test_every_row_gets_its_verdict(self):
        for label, text, want in CORPUS:
            with self.subTest(row=label):
                self.assertEqual(sdk_auth.detect_auth_failure(text), want)

    def test_a_refusal_padded_past_the_bound_is_not_a_refusal(self):
        padded = LIVE_INVALID + ' ' + ('x' * sdk_auth._AUTH_REPLY_MAX_CHARS)
        self.assertFalse(sdk_auth.detect_auth_failure(padded))

    def test_a_refusal_moved_off_the_head_is_not_a_refusal(self):
        buried = 'Here is what I found. ' + LIVE_INVALID
        self.assertFalse(sdk_auth.detect_auth_failure(buried))


if __name__ == '__main__':
    unittest.main()
