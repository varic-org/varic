"""The production transport: `ClaudeReviewer`, one tool-free review call on whatever vendor
the project selected — `call` is `model_access.for_call`'s (`ModelCall` for Anthropic, its
key or its subscription on this computer; `VendorCall` for every other vendor, the user's
own server included), and it meters the pass.

THE ONE MODULE THE LOCAL MIRROR MUST NOT HAVE, and the reason it is a module at all: only
the transport differs between the review families (`test_review_lockstep`).
"""

from __future__ import annotations

from .review_parse import ReviewResult, parse_review
from .review_prompt import _SYSTEM, build_prompt


class ClaudeReviewer:
    """Default Reviewer. `call` meters the pass: the review lane is the highest-spend
    workflow in the product. `model` is the resolved id the call runs."""

    def __init__(self, call, model: str, max_tokens: int = 2000):
        self.call = call
        self.model = model
        self.max_tokens = max_tokens

    def review(self, diff: str, instructions: str) -> ReviewResult:
        text, _, _ = self.call.complete(
            self.model, _SYSTEM, build_prompt(diff, instructions), max_tokens=self.max_tokens
        )
        return parse_review(text)


def reviewer_for(project, model: str = '') -> ClaudeReviewer:
    """The reviewer for `project`: `model`, or the project default's best tier (a weak
    reviewer is worse than none, FB-16), on its vendor. `VendorRefused` with the sentence
    when nothing can review: nothing selected, no credential, a vendor not lit here."""
    from . import model_access

    call, resolved = model_access.for_call(project, model, 'agent', tier='best')
    return ClaudeReviewer(call, resolved)
