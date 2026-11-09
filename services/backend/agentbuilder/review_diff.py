"""ONE unified-diff walk, and the two things every consumer of a diff reads off it:
which `(path, line)` pairs an inline comment may legally target, and how the diff is
rendered for the model to cite.

Two parsers would be two truths, and a renderer that numbers a line the validator does
not accept is exactly the bug this exists to kill. The family's LEAF: it imports nothing
from its siblings, so what `review_github` and `review_prompt` both need cannot cycle.
"""

from __future__ import annotations


def _walk_diff(diff: str):
    """ONE unified-diff parser, walked once, yielding `(kind, path, new_no, text)`.

    Every consumer of a diff in this module goes through here — the validator that
    decides what may be anchored (`reviewable_lines`) and the renderer that shows the
    model which lines exist (`render_numbered_diff`). Two parsers would be two
    truths, and a renderer that numbers a line the validator does not accept is
    exactly the bug this exists to kill: the model cites it, the anchor is refused,
    and the finding is demoted to a summary bullet.

    kinds: 'file' (a +++ header), 'hunk' (an @@ header), 'add', 'ctx', 'del',
    'nonl'. `new_no` is the RIGHT-side line number and is None for anything that
    has no line in the new file.
    """
    path = None
    new_no = 0
    prev_minus = False
    for raw in (diff or '').splitlines():
        if raw.startswith('diff --git '):
            # End of the previous file's hunks. Without this reset the git metadata
            # block ('diff --git', 'index …', 'new file mode …') of file N+1 fell
            # through to the context-line branch below and was COUNTED as file N's
            # code — phantom reviewable lines past the end of every file but the last,
            # each one a 422 waiting for a model to cite it.
            path, new_no = None, 0
            continue
        if raw.startswith('--- '):
            prev_minus = True
            continue
        if raw.startswith('+++ ') and prev_minus:  # file header, not an added '+++' code line
            p = raw[4:].strip()
            path = None if p == '/dev/null' else (p[2:] if p.startswith('b/') else p)
            prev_minus = False
            yield ('file', path, None, raw)
            continue
        prev_minus = False
        if raw.startswith('@@'):
            try:  # @@ -a,b +c,d @@  → c is the new-side start line
                plus = raw.split('+', 1)[1]
                new_no = int(plus.split(',')[0].split(' ')[0].split('@')[0])
            except (IndexError, ValueError):
                new_no = 0
            yield ('hunk', path, None, raw)
            continue
        if path is None or new_no == 0:
            continue
        if raw.startswith('+'):
            yield ('add', path, new_no, raw[1:])
            new_no += 1
        elif raw.startswith('\\'):
            yield ('nonl', path, None, raw)  # "\ No newline at end of file"
        elif raw.startswith('-'):
            yield ('del', path, None, raw[1:])  # deletion: no RIGHT-side line
        else:
            yield ('ctx', path, new_no, raw[1:])
            new_no += 1


def reviewable_lines(diff: str) -> set:
    """The set of (path, new_line) an inline comment may target — added and
    context lines on the RIGHT side of a unified diff. Anything a GitHub review
    would 422 on is simply absent from this set."""
    return {(path, no) for kind, path, no, _ in _walk_diff(diff) if kind in ('add', 'ctx')}


def render_numbered_diff(diff: str) -> str:
    """The diff as the MODEL should see it: every line carries the number an inline
    comment may cite.

    A raw unified diff makes the model do arithmetic — count offsets from an `@@`
    header to guess an absolute line — and it guesses. A real review cited
    `custom_auth/views.py:4707`: a line that exists in the file but is not in the
    diff, so `build_review` could not anchor it and a file-specific finding landed
    in the summary blob. PR-Agent solves this by handing the model a pre-numbered
    hunk instead of asking it to derive one; this is our rendering of that idea,
    driven off `_walk_diff` so the numbers printed here are, by construction, the
    same numbers `reviewable_lines` accepts.

    Deleted lines are printed with an EMPTY number column — they have no line in the
    new file, so there is nothing to comment on and nothing to suggest a replacement
    for."""
    parts: list[str] = []
    for kind, path, no, text in _walk_diff(diff):
        if kind == 'file':
            parts.append('')
            parts.append(f'### FILE: {path}')
        elif kind == 'hunk':
            parts.append(text)
        elif kind == 'add':
            parts.append(f'{no:>6} + {text}')
        elif kind == 'ctx':
            parts.append(f'{no:>6}   {text}')
        elif kind == 'del':
            parts.append(f'{"":>6} - {text}')
    return '\n'.join(parts).strip()
