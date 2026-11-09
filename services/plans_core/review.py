"""The `varic-review` block: what a Review turn ends its answer with.

Text in, a plain dict out, like the rest of `plans_core`. The client reads the same bytes
with `decodeReviewFence` (`apps/frontend/.../ChatTab/helpers.ts`); the two must agree on
what a review is, or a card renders that the server never named.
"""

from . import _fence_json

REVIEW_TAG = 'varic-review'
MAX = 10_000  # findings: past this it is not a count anyone wrote down


def parse_review_fence(text: str) -> tuple[dict | None, str]:
    """`({'findings': int, 'files_reviewed': [str]}, '')`, or `(None, reason)`.

    Malformed is PROSE, never a crash and never a review that did not happen. `findings`
    is what makes "Draft fix tickets" honest: a review that found nothing must not offer a
    button that drafts nothing. `files_reviewed` is the model's own claim; it is reported
    and checked against what the turn read, never trusted as proof."""
    # A line ends at a newline and nowhere else, as the client's `/\\r?\\n/` reads it:
    # `str.splitlines` also breaks on U+2028, a form feed and the rest.
    lines = (text or '').replace('\r\n', '\n').split('\n')
    data, reason = _fence_json('', REVIEW_TAG, terminal=True, lines=lines)
    if data is None:
        return None, reason
    findings = data.get('findings')
    # bool is an int in Python and `true` is not a count.
    if isinstance(findings, bool) or not isinstance(findings, int) or not 0 <= findings <= MAX:
        return None, 'bad_findings'
    raw = data.get('files_reviewed')
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        return None, 'bad_files_reviewed'
    files = [p.strip() for p in raw if isinstance(p, str) and p.strip()]
    return {'findings': findings, 'files_reviewed': files}, ''
