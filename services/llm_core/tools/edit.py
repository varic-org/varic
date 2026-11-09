"""`edit_file` — the tool that makes the thing you talk to the thing that edits.

Deliberately SEARCH/REPLACE and not a file write: an exactly-once search is a
precondition the tool can CHECK, the resulting diff is minimal enough for the gate's
oracle to keep its literal boundaries, and a blind overwrite cannot be reviewed.

Re-exported from `tools`; reaches back through `tools_ns.tools`.
"""

import contextlib
import os
from pathlib import Path

from .limits import _UNSET
from .ns import tools

# ── the EDIT tool (§9c: the thing you talk to is the thing that edits) ────────
# The argument, and it is correct: ask a question of Claude Code and it makes the change in
# the file. There should be no separate thing. Chat could always READ the code with tools;
# it could not change it, so a second agent re-derived the change from prose and disagreed
# with the first one.
#
# This is the missing tool. Deliberately SEARCH/REPLACE and not a file write — the same shape
# Claude Code's own Edit tool uses — for three reasons that are all about the gate downstream:
#   1. an exactly-once search is a precondition the tool can CHECK, so an ambiguous edit is
#      refused with a sentence instead of landing in the wrong place;
#   2. the resulting diff is minimal, which is what `edit_from_git_diff` turns back into the
#      gate's oracle. A whole-file rewrite produces one enormous hunk and the oracle loses
#      every literal boundary inside it;
#   3. a blind overwrite cannot be reviewed, and "approve" is a review.
#
# EVERY refusal is a returned STRING, never an exception — same contract as `read_file` and
# `grep_code`, because the model reads the result and must be able to act on it.

_EDIT_MAX_BYTES = 400 * 1024  # a source file we are willing to rewrite in place


def edit_file(path: str, search: str, replace: str, project_root=_UNSET) -> str:
    """Replace `search` with `replace` in `path`. Returns a human/model-readable result.

    Rules, in the order they are enforced (the order matters — a traversal attempt must be
    told it traversed, not that its snippet was ambiguous):
      1. the path stays inside the root (no `../` escapes);
      2. the file exists, is a file, and is text;
      3. `search` is non-empty and appears EXACTLY ONCE;
      4. the write is atomic-ish (write then replace) so a crash cannot truncate the file.

    `project_root` here is the MIRROR worktree, not the customer's checkout. That is the whole
    safety story: the agent reads and writes a private copy pinned at the customer's HEAD, the
    gate rules on what it did, and nothing reaches the customer's tree without a commit they
    approved.
    """
    if project_root is None:
        return tools._NO_REPO_RESULT
    root = tools._get_project_root() if project_root is tools._UNSET else Path(project_root)

    try:
        resolved = (root / path).resolve()
    except Exception as exc:  # noqa: BLE001
        return f'[error] Could not resolve path: {exc}'
    try:
        resolved.relative_to(root.resolve())
    except ValueError:
        return f"[error] Path '{path}' escapes the project root and is not allowed."

    # The stat itself can RAISE, not just answer False — a 5,000-character path gives
    # `OSError: [Errno 63] File name too long`, and an ENAMETOOLONG escaping this function
    # would abort the whole turn and lose the answer the user is waiting on. Every filesystem
    # question here is inside the guard for that reason, not only the size read.
    # (Found by `test_nothing_raises_no_matter_how_bad_the_input`.)
    try:
        if not resolved.exists():
            return f'[error] File not found: {path}'
        if not resolved.is_file():
            return f'[error] Path is not a file: {path}'
        if not tools.looks_like_text(resolved):
            return f"[error] '{path}' is not a text file and cannot be edited."
        if resolved.stat().st_size > tools._EDIT_MAX_BYTES:
            return (
                f"[error] '{path}' is larger than {tools._EDIT_MAX_BYTES:,} bytes — too big to "
                f'edit safely in one operation.'
            )
    except OSError as exc:
        return f"[error] Could not read '{path}': {exc}"

    if not search:
        return (
            '[error] The search text is empty. Give the exact existing snippet to replace '
            '— an empty search would match everywhere.'
        )
    if search == replace:
        return (
            f'[error] The search and replacement text are identical, so this edit would '
            f"change nothing in '{path}'."
        )

    try:
        original = resolved.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError) as exc:
        return f"[error] Could not read '{path}': {exc}"

    hits = original.count(search)
    if hits == 0:
        # The most common real failure, and the most important one to describe precisely: the
        # model is copying from what it believes the file says. Naming the count is what lets
        # it re-read instead of guessing again.
        return (
            f"[error] That exact snippet was not found in '{path}'. Read the file again and "
            f'copy the text byte-for-byte, including indentation.'
        )
    if hits > 1:
        return (
            f"[error] That snippet appears {hits} times in '{path}', so replacing it would "
            f'be ambiguous. Include more surrounding lines to make it unique.'
        )

    updated = original.replace(search, replace, 1)
    tmp = resolved.with_name(resolved.name + '.varic-edit.tmp')
    try:
        tmp.write_text(updated, encoding='utf-8')
        os.replace(tmp, resolved)
    except OSError as exc:
        with contextlib.suppress(OSError):
            tmp.unlink()
        return f"[error] Could not write '{path}': {exc}"

    changed = len([1 for a, b in zip(original.splitlines(), updated.splitlines()) if a != b])  # noqa: B905
    return f"[ok] Edited '{path}' — replaced 1 occurrence" + (
        f' ({changed} line(s) differ).' if changed else '.'
    )
