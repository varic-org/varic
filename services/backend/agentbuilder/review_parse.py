"""The output contract — `Finding`, `ReviewResult` and the injectable `Reviewer` seam —
and the tolerant parser that fills it from whatever a model actually emitted.

The seam is why the model call is injectable: the engine and the tests pass a fake, and
production passes a concrete `Reviewer`. A LEAF, like `review_diff`: nothing here imports
a sibling, so everything that needs the contract can have it without a cycle.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Protocol

# --- structured output -------------------------------------------------------


@dataclass(frozen=True)
class Finding:
    """A single review comment. `path`/`line` are optional — when both are set the
    finding can later become an inline comment; otherwise it's a top-level note.

    `title` and `suggestion` are additive and default to empty/None, so a finding
    built by older code (or replayed from a gate proposal persisted before they
    existed) renders exactly as it used to: `body` alone under the severity icon.

    `suggestion`, when present, is an EXACT replacement for the anchored line — it
    becomes a GitHub ```suggestion block with a one-click Commit button, so it is
    only ever rendered for a finding that actually anchored inline. `start_line`
    extends that replacement upward to a multi-line span (start_line..line)."""

    body: str
    path: str | None = None
    line: int | None = None
    severity: str = 'info'  # info | warning | critical
    title: str = ''
    suggestion: str | None = None
    start_line: int | None = None


@dataclass
class ReviewResult:
    summary: str  # one-line diagnosis headline
    findings: list[Finding] = field(default_factory=list)


# --- the injectable model seam ----------------------------------------------


class Reviewer(Protocol):
    def review(self, diff: str, instructions: str) -> ReviewResult: ...


def _json_span(text: str) -> str:
    """The first BALANCED ``{...}`` object in `text`, or '' if there is none.

    Brace-matched rather than a greedy ``\\{.*\\}`` regex (the trick
    ``_github_error_reason`` uses on GitHub error bodies) because a model's trailing
    sentence can itself contain a brace, and a greedy match would over-capture it.
    Braces inside JSON string literals — and backslash escapes inside those strings —
    do not count toward the depth."""
    depth, start, in_str, esc = 0, -1, False, False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == '\\':
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == '{':
            if depth == 0:
                start = i
            depth += 1
        elif ch == '}':
            if depth:
                depth -= 1
                if depth == 0:
                    return text[start : i + 1]
    return ''


def _snippet(raw: str, limit: int = 120) -> str:
    """A one-line, length-capped echo of what the model actually said."""
    flat = ' '.join((raw or '').split())
    return (flat[:limit] + '…') if len(flat) > limit else (flat or '(nothing)')


def parse_review(raw: str) -> ReviewResult:
    """Parse a model's JSON response into a ReviewResult.

    Tolerant of the shapes a real model actually emits: a bare JSON object, a fenced
    ```json block, and — the case this used to throw away — JSON wrapped in PROSE
    ('Here is the review: {...}', a fence after a preamble, a trailing 'Let me know…').
    Only a leading fence was stripped before, so every one of those raised, and since
    the review node started failing hard on a parse error the model's real output was
    discarded behind a bare 'Expecting value: line 1 column 1'. The local transport is
    a CLI agent on the subscription, which is markedly more prone to a preamble than
    the cloud's API call.

    Raises ValueError — carrying a snippet of what the model ACTUALLY said, so the
    failure is actionable — on anything it cannot read as the contract."""
    text = (raw or '').strip()
    if text.startswith('```'):
        text = text.strip('`')
        if text.lstrip().startswith('json'):
            text = text.lstrip()[4:]
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        span = _json_span(text)
        if not span:
            raise ValueError(
                f'reviewer did not return valid JSON. It said: {_snippet(raw)}'
            ) from None
        try:
            data = json.loads(span)
        except json.JSONDecodeError:
            raise ValueError(
                f'reviewer did not return valid JSON. It said: {_snippet(raw)}'
            ) from None
    if not isinstance(data, dict):
        raise ValueError(f'reviewer did not return a JSON object. It said: {_snippet(raw)}')
    findings = [
        Finding(
            body=f['body'],
            path=f.get('path'),
            line=f.get('line'),
            severity=f.get('severity', 'info'),
            title=_as_text(f.get('title')),
            # A non-string suggestion is a model that misread the contract, and a
            # suggestion block is the one field where being wrong is expensive (it
            # ships a Commit button). Drop it rather than coerce it.
            suggestion=f.get('suggestion') if isinstance(f.get('suggestion'), str) else None,
            start_line=_as_line(f.get('start_line')),
        )
        for f in data.get('findings', [])
    ]
    return ReviewResult(summary=data.get('summary', ''), findings=findings)


def _as_text(v) -> str:
    return v.strip() if isinstance(v, str) else ''


def _as_line(v):
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None
