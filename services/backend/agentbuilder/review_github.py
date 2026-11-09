"""Findings + a diff -> ONE GitHub review payload: the verdict vocabulary, the severity
icons, the inline-vs-summary routing and the ```suggestion fences.

GitHub rejects the WHOLE review if an inline comment targets a line not present in the
diff, so what may be anchored is read off `review_diff.reviewable_lines` — the same walk
that numbers the diff the model is shown. Pure functions: no network, no key.
"""

from __future__ import annotations

import re

from .review_diff import reviewable_lines

# --- verdict → GitHub review, with inline comments filtered to the diff ------
#
# A review posts as ONE GitHub review: a summary body + inline line comments +
# a verdict (COMMENT / APPROVE / REQUEST_CHANGES). GitHub rejects the whole
# review if an inline comment targets a line not present in the diff, so we parse
# the diff for reviewable lines and route any finding we can't anchor into the
# summary body instead. Pure functions — no network, no key.

VERDICT_EVENT = {
    'comment': 'COMMENT',
    'approve': 'APPROVE',
    'changes': 'REQUEST_CHANGES',
    'request_changes': 'REQUEST_CHANGES',
}

VALID_VERDICTS = tuple(VERDICT_EVENT)


def normalize_verdict(verdict):
    """Canonicalise a caller-supplied review verdict, or raise ValueError.

    `VERDICT_EVENT.get(verdict, 'COMMENT')` silently DOWNGRADED anything it did not
    recognise, and neither GateDecision schema constrains the field — so 'Approve' or
    'REQUEST_CHANGES', the two spellings a caller is most likely to send, posted a plain
    COMMENT and the API answered 200. A verdict we cannot honour is a refusal, never a
    quiet substitution: the human asked to block a PR and we said "looks fine"."""
    key = (verdict or '').strip().lower()
    if key not in VERDICT_EVENT:
        raise ValueError(
            f'unknown review verdict {verdict!r} — use one of: {", ".join(VALID_VERDICTS)}'
        )
    return key


_SEV_ICON = {'critical': '🔴', 'warning': '🟠', 'info': '🔵'}


def suggest_verdict(findings: list) -> str:
    """The verdict to pre-select for a human: block on a critical, else comment,
    and approve when there's nothing to say."""
    if not findings:
        return 'approve'
    if any(getattr(f, 'severity', 'info') == 'critical' for f in findings):
        return 'changes'
    return 'comment'


_OUTSIDE_HEADING = (
    '**Findings outside the diff** — these are not on a line this PR '
    'changed, so GitHub cannot attach them to the code.'
)


def _field(f, name, default=None):
    """One accessor for a finding that may be a dataclass OR a plain dict (the gate
    persists proposals as dicts, so both shapes reach build_review)."""
    return f.get(name, default) if isinstance(f, dict) else getattr(f, name, default)


def _suggestion_block(text: str) -> str:
    """A GitHub ```suggestion fence, or '' when there is nothing to suggest.

    The fence is grown past the longest backtick run in the payload so a suggestion
    that itself contains fenced code cannot terminate the block early and spill raw
    markdown into the comment."""
    body = (text or '').rstrip('\n')
    if not body.strip():
        return ''
    runs = re.findall('`+', body)
    fence = '`' * max(3, (max((len(r) for r in runs), default=0) + 1))
    return f'{fence}suggestion\n{body}\n{fence}'


def _comment_body(icon: str, title: str, detail: str, suggestion: str) -> str:
    """One inline comment, in reading order: verdict line, then why, then the fix.

    The old shape was a single dense paragraph a reader had to parse and then hand-
    apply. Bolded title first gives the scan; the suggestion block gives the button.
    With no title (an older finding) it degrades to exactly the previous rendering."""
    blocks = []
    if (title or '').strip():
        blocks.append(f'{icon} **{title.strip()}**')
        blocks.append(detail)
    else:
        blocks.append(f'{icon} {detail}')
    blocks.append(_suggestion_block(suggestion))
    return '\n\n'.join(b.strip() for b in blocks if (b or '').strip()).strip()


def build_review(
    findings: list, diff: str, *, verdict: str | None = None, header: str = '', side: str = 'RIGHT'
) -> dict:
    """Assemble ONE GitHub review payload from findings. Findings with a path+line
    inside the diff become inline comments; the rest fold into the summary body,
    under an explicit heading that says WHY they are there.
    Returns {'event', 'body', 'comments'} ready for GitHubClient.create_review.

    A `suggestion` is rendered ONLY for a finding that anchored inline: a suggestion
    block is a proposed replacement for the line it hangs on, so in a summary bullet
    there is nothing for it to replace."""
    verdict = normalize_verdict(verdict) if verdict else suggest_verdict(findings)
    event = VERDICT_EVENT[verdict]
    valid = reviewable_lines(diff)
    inline, bullets = [], []
    for f in findings:
        path = _field(f, 'path')
        line = _field(f, 'line')
        sev = _field(f, 'severity', 'info') or 'info'
        detail = _field(f, 'body', '') or ''
        title = (_field(f, 'title', '') or '').strip()
        icon = _SEV_ICON.get(sev, '')
        if path and line and (path, int(line)) in valid:
            comment = {
                'path': path,
                'line': int(line),
                'side': side,
                'body': _comment_body(icon, title, detail, _field(f, 'suggestion') or ''),
            }
            start = _field(f, 'start_line')
            # Multi-line replacement: BOTH ends must be anchorable or GitHub 422s the
            # whole review. When they are not, silently fall back to the single line.
            if start and int(start) < int(line) and (path, int(start)) in valid:
                comment['start_line'] = int(start)
                comment['start_side'] = side
            inline.append(comment)
        else:
            loc = f'`{path}:{line}` — ' if path and line else (f'`{path}` — ' if path else '')
            head = f'**{title}** — ' if title else ''
            bullets.append(f'- {icon} {loc}{head}{detail}')
    body = header.strip()
    if bullets:
        body = (body + '\n\n' if body else '') + _OUTSIDE_HEADING + '\n\n' + '\n'.join(bullets)
    if not body and event in ('COMMENT', 'REQUEST_CHANGES'):
        # GitHub requires a body for COMMENT/REQUEST_CHANGES reviews.
        body = 'Automated review — see inline comments.' if inline else 'No issues found.'
    return {'event': event, 'body': body, 'comments': inline}
