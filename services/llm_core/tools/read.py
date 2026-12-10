"""`read_file` — the whole tool, both engines.

`read_file` / `read_file_outcome` are the surface, `_read_resolved` is the checkout
body once containment is settled, and `_ref_read` is the same contract against a git
ref (a stream's chat reads the STREAM'S branch, not the user's working checkout).

The two engines live together on purpose: `_ref_read`'s messages are written against
`read_file_outcome`'s `(text, outcome)` contract and its promise never to say a file
"does not exist", and separating them would put the contract and its second
implementation in different files.

Re-exported from `tools`; reaches back through `tools_ns.tools`.
"""

from pathlib import Path

from .limits import _UNSET
from .ns import tools

# ---------------------------------------------------------------------------
# read_file
# ---------------------------------------------------------------------------


def read_file(path: str, project_root=_UNSET, scope=None) -> str:
    """Read a file at *path* (relative to the project root) and return its contents.

    Returns a plain string in all cases — callers do not need to distinguish
    between success and error via exceptions; the return value itself carries
    the error message when something goes wrong.

    Rules enforced:
    - Path must stay within the project root (no ../ escapes).
    - Binary files are rejected (by extension or a content sniff); any text file
      in any language is accepted.
    - Files larger than 50 KB are truncated with a trailing notice.

    *project_root* may be an explicit ``None`` (real project with no available
    repo → returns the unavailable result, never BASE_DIR) or omitted entirely
    (tests / non-project → resolves to BASE_DIR).

    *scope* (refscope.ReadScope) redirects the read to a git ref — see
    read_file_outcome. Omitted / a worktree scope reads the checkout, unchanged.
    """
    return tools.read_file_outcome(path, project_root=project_root, scope=scope)[0]


def read_file_outcome(path: str, project_root=_UNSET, scope=None) -> tuple:
    """read_file plus the tool's OWN verdict, out-of-band: (text, outcome) with
    outcome ∈ 'ok' | 'truncated' | 'error' | 'no-repo'.

    The outcome exists because a SUCCESSFUL read's text is raw file content by
    design (unlike grep, whose content channels are marker-armored) — so any
    consumer that re-derives the verdict by sniffing the text can be lied to by
    a file that merely STARTS with marker vocabulary ('[error] upstream returned
    502' in a log file rendered a false "Could not read app.log" status). The
    verdict travels beside the text, from the only code that actually knows it.

    `scope` (refscope.ReadScope) is the branch-scoped read: a stream's chat reads
    the STREAM'S branch out of git, not the user's working checkout, because those
    are different trees and answering about the wrong one is what shipped the bug
    refscope's docstring records. None or a worktree scope takes the filesystem
    path below, byte-identical — General chat and every non-chat caller are
    untouched. An `unavailable` scope REFUSES; it never falls back to the
    checkout, which would be that same bug wearing a fix."""
    if scope is not None and not scope.reads_worktree:
        return tools._ref_read(path, scope)
    if project_root is None:
        return tools._NO_REPO_RESULT, 'no-repo'
    root = tools._get_project_root() if project_root is tools._UNSET else Path(project_root)

    path = tools.unalias(root, path)
    # Resolve to an absolute path; this collapses any ../ segments.
    try:
        resolved = (root / path).resolve()
    except Exception as exc:
        return f'[error] Could not resolve path: {exc}', 'error'

    # Security: reject paths that escape the project root.
    # This check must run BEFORE the extension check so that traversal attempts
    # always receive the security error regardless of the file extension.
    try:
        resolved.relative_to(root.resolve())
    except ValueError:
        return (f"[error] Path '{path}' escapes the project root and is not allowed."), 'error'

    # Existence and type check. The wording is deliberately about THIS PATH and never
    # about the repository: "File not found: X" was read by the model as evidence that X
    # does not exist anywhere, and it then answered the user that way (FB-33).
    #
    # Every filesystem question is inside ONE guard, for the reason edit_file already
    # documents: a 256-character path COMPONENT gives `OSError: [Errno 63] File name too
    # long` from stat() itself, not a False answer. `path` is model-supplied, and on the
    # cloud plane an escaping OSError is a 500 for the user's whole turn. edit_file and
    # grep_code both guarded this; read_file was the one that did not.
    try:
        return tools._read_resolved(resolved, path)
    except OSError as exc:
        return f"[error] Could not read '{tools._safe_echo(path)}': {exc}", 'error'


def _read_resolved(resolved: Path, path: str) -> tuple:
    """read_file's body once containment is settled: (text, outcome). Split out
    only so that a single `except OSError` can cover every stat/open in it (see
    the caller)."""
    if not resolved.exists():
        return (
            f"[error] Nothing exists at '{path}' (resolved relative to the project root). "
            f'This says nothing about whether the file exists elsewhere in the repository '
            f'under a different path — use grep_code to locate it before concluding it is absent.'
        ), 'error'
    if not resolved.is_file():
        return (
            f"[error] '{path}' exists but is not a file (directory or special file). "
            f'Name a file inside it.'
        ), 'error'

    # Reject binaries — detected by extension or a NUL byte in the file head
    # (content sniff). Any text file in any language is accepted; there is no
    # source-extension whitelist, so no stack is silently unreadable.
    if not tools.looks_like_text(resolved):
        return (
            f"[error] '{resolved.name}' appears to be a binary file and cannot be read as text."
        ), 'error'

    # Read (with truncation for large files).
    size = resolved.stat().st_size
    with open(resolved, 'rb') as fh:
        raw = fh.read(tools._MAX_FILE_BYTES)
    content = raw.decode('utf-8', errors='replace')
    if size > tools._MAX_FILE_BYTES:
        return (
            content + f'\n\n[truncated: file is {size:,} bytes; only the first '
            f'{tools._MAX_FILE_BYTES:,} bytes are shown]'
        ), 'truncated'
    return content, 'ok'


def _ref_read(path: str, scope) -> tuple:
    """read_file against a git ref — `(text, outcome)`, same contract as the checkout path.

    EVERY message names the branch, and none of them says a file "does not exist". That is
    not politeness: the reported bug was chat asserting `src/firebase.ts` was absent when it
    was sitting on `runner/stream-19`, and a tool that answers "Nothing exists at X" is the
    sentence the model repeated. The scoped truth — not on this branch, and uncommitted work
    is not visible from here — is both narrower and correct, and it tells the model the two
    moves that can still find the file.
    """
    branch = scope.branch or scope.ref or 'this branch'
    if scope.state == scope.UNAVAILABLE:
        return (
            f"[error] This workstream's branch cannot be read: {scope.detail} No file can be "
            f"read for this workstream. Do NOT answer from the user's working checkout or "
            f'from memory — say the branch is unavailable and repeat the reason.'
        ), 'error'

    kind, text, size = tools.refscope.read_text(scope, path, tools._MAX_FILE_BYTES)
    if kind == 'ok':
        if size > tools._MAX_FILE_BYTES:
            return (
                text + f'\n\n[truncated: file is {size:,} bytes; only the first '
                f'{tools._MAX_FILE_BYTES:,} bytes are shown]'
            ), 'truncated'
        return text, 'ok'
    if kind == 'missing':
        # WHOSE branch it is changes what an absence MEANS. On the stream's own branch, "not
        # here" is a fact about the stream's work. On its base, the stream has written nothing
        # yet, so "not here" says nothing about the stream at all — and a model told the first
        # sentence while reading the second would report the stream's work missing from a tree
        # that could never have contained it.
        whose = (
            'which is the branch this workstream STARTS FROM — the workstream has no commits of '
            'its own yet, so nothing it is meant to build exists on any branch'
            if scope.reads_base
            else "which is the branch this workstream's work lives on"
        )
        return (
            f"[error] There is no '{tools._safe_echo(path)}' on branch `{branch}`, {whose}. This "
            f'is NOT a statement that the file is absent from the project: it may exist at '
            f'a different path (use grep_code to locate it), or it may exist only as an '
            f"UNCOMMITTED edit in the user's working folder, which is not visible from a "
            f'branch read.'
        ), 'error'
    if kind == 'tree':
        return (
            f"[error] '{tools._safe_echo(path)}' is a directory on branch `{branch}`, not a "
            f'file. Name a file inside it.'
        ), 'error'
    if kind == 'binary':
        return (
            f"[error] '{tools._safe_echo(path)}' on branch `{branch}` appears to be a binary "
            f'file and cannot be read as text.'
        ), 'error'
    if kind == 'escape':
        return f"[error] Path '{tools._safe_echo(path)}': {text or 'refused'}.", 'error'
    return (
        f"[error] Git could not read '{tools._safe_echo(path)}' on branch `{branch}`: "
        f'{text or "unknown error"}. This is a tool failure, not a statement about the '
        f'branch.'
    ), 'error'
