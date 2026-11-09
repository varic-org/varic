"""The runner's copy of the reply-body auth detector — a 401 that arrives AS the answer.

A COPY ON PURPOSE: these are separate services that never import each other. Tests may
cross-import to check the two copies agree; production code may not. So this re-implements
`llm/sdk_auth.detect_auth_failure` rather than reaching for it, and
`tests/test_auth_detect_parity.py` holds the two side by side over one corpus — every row
asserted twice, once for parity and once for the verdict it is SUPPOSED to produce, because
two identically-broken detectors agree perfectly.

WHY THE RUNNER NEEDS ONE. The bundled `claude` CLI does not raise on a dead credential: it
exits 0, the terminal `result` event says `is_error: false`, and the refusal comes back as
the assistant's answer. Two places in this runner then read that answer as work:

  • a REVIEW site parses it for issues, finds none, and the ticket sails through review
    having been reviewed by nothing (see review_gate.py, which owns the third guard);
  • the WORKER path reports the ticket BLOCKED with `agent: no changes produced` — the
    board says the agent looked and found nothing to do. It never ran.

THE TWO RULES, mirrored exactly, and each one paid for:

  ANCHORED — a refusal IS the whole reply, so a pattern counts only at its HEAD (behind
  `_AUTH_HEAD_RE`'s tiny program-printed wrapper). Free-floating patterns called a 66-char
  answer about a login screen a signed-out session. This product's users discuss 401s and
  auth code constantly.

  BOUNDED — a body over `_AUTH_REPLY_MAX_CHARS` is never a refusal. A cheap outer wall: the
  CLI's refusal is one line.

Neither is sufficient on its own for a REVIEW reply, whose author writes about auth code for
a living. That guard is protocol evidence and lives at the call site, in `review_gate` —
not here, where it would be the shared belt guessing at one caller's wire format.
"""

import re

# Mirrored from the other service's detector. `test_auth_detect_parity` asserts this is the
# same number, so a copy that happens to agree on the corpus but dropped the rule still goes
# red.
_AUTH_REPLY_MAX_CHARS = 600

# What may legitimately sit in FRONT of a refusal: whitespace, a blockquote marker, the CLI's
# tool-result gutter char, ONE error label (`Error: `, `API Error: `, `Auth error: `), ONE
# imperative lead-in the CLI itself prints. Deliberately non-prose — everything here is a
# wrapper a program emits, never a sentence a model writes. What is NOT allowed is a SUBJECT:
# "The login screen shows 401 Unauthorized" describes someone else's app, and a refusal
# describes nothing because it is not describing.
_AUTH_HEAD_RE = re.compile(
    r'\A[\s>⎿]*'
    r'(?:(?:(?:api|auth(?:entication)?)\s+)?error\s*:\s*)?'
    r'(?:please\s+)?',
    re.I,
)
_AUTH_FAILURE_PATTERNS = (
    re.compile(r'failed to authenticate', re.I),
    re.compile(r'authentication[_ ]error', re.I),
    re.compile(r're-?authenticate', re.I),
    re.compile(r'\boauth\b[^\n]{0,60}\bexpired\b', re.I),
    re.compile(r'\btoken\b[^\n]{0,24}\bexpired\b', re.I),
    re.compile(r'\b401\b[^\n]{0,60}(unauthorized|oauth|authenticat|token|api key)', re.I),
    re.compile(r'\binvalid (api key|bearer token|x-api-key)\b', re.I),
    re.compile(r'(?:run\s+)?claude\s+(setup-token|login)\b', re.I),
    # Observed live: a signed-out CLI answers `Not logged in · Please run /login`, which none
    # of the phrasings above match.
    re.compile(r'not logged in\b', re.I),
    re.compile(r'\brun\s+/login\b', re.I),
    # Google rejects a bad Gemini key with this exact sentence. An API KEY, not a sign-in.
    re.compile(r'api key not valid\b', re.I),
)


def detect_auth_failure(text) -> bool:
    """True when `text` is a model reporting an auth failure rather than answering.

    PURE — no subprocess, no network — so the corpus can be asserted directly. Fail-soft in
    the only direction that is safe here: an unreadable input is not a refusal, because a
    false True at a review site discards real findings and a false True on the worker path
    reports a finished ticket as infrastructure."""
    try:
        body = (text or '').strip()
    except Exception:  # noqa: BLE001 — a detector may never take the run down
        return False
    if not body or len(body) > _AUTH_REPLY_MAX_CHARS:
        return False
    # BOTH heads, always: the wrapper may only ever ADD a place to look, never take one away.
    # Stripping alone would break `Authentication_error: …`, whose match starts at char 0.
    heads = (body, body[_AUTH_HEAD_RE.match(body).end() :])
    return any(p.match(h) for h in heads for p in _AUTH_FAILURE_PATTERNS)
