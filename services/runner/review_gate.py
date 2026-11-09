"""The review sites' credential belt: read the reviewer's ANSWER, refuse a refusal, then parse.

`review_issues(res, model=...)` replaces `_parse_review_issues(res.text)` at both review
sites, so it owes every behaviour that call had — plus the two it was missing.

WHAT WAS BROKEN. `res.text` is `''.join(lines)` (runtime.py:60-62) and the sites run with
the default `output='stream-json'`, so both were parsing the WIRE, not the answer. The
reviewer's block arrives JSON-escaped — `<<<ISSUES>>>\\nNONE\\n<<<END>>>` — and
`<<<ISSUES>>>(.*?)<<<END>>>` matches straight across it: `group(1)` is the four characters
`\\nNONE\\n`, `.splitlines()` sees ONE line, and `line.upper() == 'NONE'` is False because
the line is `\\nNONE\\n`. The NONE filter is correct; it never saw NONE. So every CLEAN
review reported one issue whose text was `\\nNONE\\n`, and `_fix_attempt` was driven with
that string as the bug to fix.

AND: the bundled `claude` CLI does not raise on a dead credential. Exit 0, `is_error: false`,
and the 401 comes back AS the assistant's answer. At a review site that answer parses to zero
issues, so the ticket sails through review having been reviewed by nothing.

THE GUARDS, in order, and why each one is here:

  1. PROSE EXTRACTION (`review.assistant_text_for`) — a PRECONDITION, not a guard. Without
     it the detector is matching JSON scaffolding (`{"type":"system",…`), whose head is a
     brace, so no anchored pattern could ever fire and the belt would read as shipped while
     being dead code. It is also the fix for the paragraph above. Vendor-aware, because a
     codex reviewer's stream has an entirely different event vocabulary.

  2. HEAD-ANCHORING + the 600-char bound (`auth_detect`, mirrored from the other service).
     Necessary, and demonstrably NOT SUFFICIENT here — measured against that detector, all
     three of these are real review prose and two are called a signed-out session:

         reviewer output                                            detector says
         --------------------------------------------------------  -------------
         'not logged in state is never cleared in session.py' +block     True
         're-authenticate is called twice in auth.py'         +block     True
         block first, finding mentions 'Failed to authenticate'          False

     A True there is destructive, not noisy: the review raises, the findings are discarded,
     and a ticket with real correctness bugs is reported as an infra failure. Fixing it in
     the shared detector is not available — that would be the belt guessing at one caller's
     wire format, and `test_auth_detect_parity` pins those two rows as True on purpose.

  3. `<<<ISSUES>>>…<<<END>>>` PRESENT ⇒ SUPPRESS THE RAISE, UNCONDITIONALLY. Load-bearing,
     and the structural analogue of `tool_calls > 0` in `sdk_result.turn_result`: PROTOCOL
     evidence rather than text evidence, suppress-only so it can never CAUSE a raise, and
     unforgeable by a dead credential — whose refusal IS the entire reply, and which
     therefore never emits the block. It does not get to be overruled by how auth-shaped the
     prose in front of it looks: that judgement is exactly what guards 1 and 2 get wrong.

The raise is a RuntimeError subclass on purpose (the same doctrine as the other service's
`AuthExpired`): `chainsteps.py` already catches it and prints
`Bughunter review: failed (…) — proceeding`, so no caller changes. The bug was never a
missing handler — it was that nothing ever raised.
"""

import re
import subprocess
import sys

try:  # registers BOTH spellings of `main`, which is what makes `review` importable at all
    import main as _bootstrap  # noqa: F401
except ImportError:  # pragma: no cover - flat/package dual import
    from runner import main as _bootstrap  # noqa: F401

# The one live `main` object, and its siblings reached through the same seam — never
# imported by value, so a patch the suite applies to `main` still reaches this code.
main = sys.modules['runner.main']
review = main._seam_module('review')
auth_detect = main._seam_module('auth_detect')

# GUARD 3. Deliberately the same delimiters `_parse_review_issues` looks for: the question
# is "did the reviewer speak the protocol", so anything narrower would answer a different
# question than the parser asks.
_ISSUES_BLOCK_RE = re.compile(r'<<<ISSUES>>>.*?<<<END>>>', re.DOTALL)


class ReviewUnavailable(RuntimeError):
    """A review stage reached no verdict at all — the spawn errored, or it timed out.

    The sibling of `ReviewCredentialFailure`, and it exists for the same reason: the
    advisory handlers already treat an exception as "skip the review, proceed with the
    ticket", so raising changes nothing about what lands. What changes is that an empty
    issue list stops meaning two different things. `[]` is the reviewer saying it read the
    diff and found nothing; a reviewer that never answered now says so — and the
    ReasoningBank's clean-run credit (`lessons.capture_lessons`, `verified`) turns on
    exactly that difference, because crediting recalled lessons for a review that never
    happened reinforces them on evidence nobody gathered."""


class ReviewCredentialFailure(RuntimeError):
    """The review model answered with a credential refusal instead of a review.

    A RuntimeError so the advisory handlers that already wrap both sites keep working: the
    review is skipped and the ticket proceeds, which is what an advisory stage should do —
    the change is that it now says so instead of reporting a clean review."""


#: A stage whose persona body this runner does not have. The files ship beside the runner
#: (`.claude/agents/`); a checkout or a bundle without them ran no review and said nothing.
NO_PERSONA = 'reviewer persona not available'
PERSONAS_OFF = 'reviews are switched off on this runner (VARIC_PERSONAS=0)'


def no_persona() -> str:
    """Why a stage with no persona body did not run: switched off, or not shipped."""
    return PERSONAS_OFF if main._runner_env('PERSONAS', '1') != '1' else NO_PERSONA


def why_not(exc) -> str:
    """One sentence a ticket can show for a stage that reached no verdict: the vendor's
    own refusal when a vendor ended it, else what happened, never a traceback or a reply."""
    cause = exc
    while cause is not None:
        if isinstance(cause, main._stop_mod.RunInterrupted):
            return cause.message
        if isinstance(cause, subprocess.TimeoutExpired):
            return 'the reviewer did not answer in time'
        cause = cause.__cause__
    said = ' '.join(str(exc).split()).split(' Reply:')[0]
    return main._redact_secrets(said) or type(exc).__name__


def sentences(notes) -> str:
    """Several stages' reasons as one note: a full stop between two, none added at the end."""
    return ' '.join(n if n[-1] in '.!?”' or n is notes[-1] else n + '.' for n in notes)


def review_issues(res, model=None) -> list[str]:
    """The reviewer's issues, or a raise when there was no reviewer.

    Returns exactly what `_parse_review_issues` returns for every reply that is really a
    review — including the empty list for a reviewer that answered off-protocol WITHOUT
    leading in auth prose. A reviewer with nothing to say is not a credential failure, and
    this must not become a new way to block a ticket.

    IT IS BOTH CONDITIONS, not "the protocol was ignored". A reply that omits the block AND
    reads as a refusal at its head DOES raise — that is the whole point of the gate, and
    saying "the empty list for a reviewer that ignored the protocol entirely" described a
    function that could never fire. R237 states it precisely: no block AND no refusal."""
    text = review.assistant_text_for(res, model)
    if not _ISSUES_BLOCK_RE.search(text) and auth_detect.detect_auth_failure(text):
        raise ReviewCredentialFailure(
            'the review model answered with a credential failure instead of a review — '
            "this project's sign-in for "
            f'{model or "the review model"} is dead. Reply: {main._redact_secrets(text[:200])}'
        )
    if not _ISSUES_BLOCK_RE.search(text):
        # A runtime that failed outright (a codex 401 is `turn.failed` or a notice, never an
        # answer) left no prose to sniff: without this it read as "nothing to report".
        kind, why = main._classify_stream_failure(getattr(res, 'lines', None) or [], model)
        if kind == 'infra':
            raise ReviewUnavailable(f'the review model could not run: {main._redact_secrets(why)}')
    return main._parse_review_issues(text)
