"""The Changes pane's data layer — a stream's diff, read straight off the local clone.

LOCAL ONLY (the cloud half of these routes proxies to varic.ai, which answers from the
GitHub compare API). In desktop/local mode a stream's work branch usually exists on the
user's disk and NOWHERE else: the runner pushes only when it has GitHub credentials
(services/runner/main.py:5566-5584) and a local project typically has none. So there is no
remote to consult and no compare page to link to — `compare_url` is always '' here, because
a github.com/compare URL for a branch GitHub has never seen is a 404 with extra steps.

THE FIELD-NAME TRAP: `stream.base_branch` is the WORK branch (`runner/stream-<id>`), NOT the
base. The correct pair is head = `stream.base_branch`, base = `stream.target_branch` or the
project default. Nothing in here re-derives `runner/stream-<id>` — the caller reads the
stored column and passes it in.

THREE-DOT EVERYWHERE (`git diff base...head`, i.e. from the merge-base). The cloud twin
renders the same stream through GitHub compare, which is three-dot. Two-dot here would make
one stream look different in the desktop app than in the browser for no reason a user could
ever explain — so the semantics are pinned in the tests, not just in this comment.

Every failure is a `state` plus a sentence, never an exception the UI turns into a spinner
that never stops: a missing repo, a deleted branch or a git error is `unavailable`, and a
shipped stream (ff-merged, so merge-base == tip and the diff is genuinely empty) is
`shipped` rather than an empty list that reads as "nothing changed".
"""

import os

from . import host_git as _rg

# Caps. A stream is a human-sized unit of work; past these the pane is not a review surface
# any more, and the honest move is to say so rather than to stream 40MB into a browser tab.
MAX_FILES = 300
MAX_PATCH_CHARS = 400_000

_STATUS = {
    'A': 'added',
    'M': 'modified',
    'D': 'removed',
    'R': 'renamed',
    'C': 'added',
    'T': 'modified',
}

_UNAVAILABLE_REPO = (
    "This project's folder isn't on this machine any more, so there's nothing to compare."
)
_UNAVAILABLE_HEAD = (
    "This workstream's branch ({branch}) isn't in this project's folder — nothing to show yet."
)
_UNAVAILABLE_BASE = "The base branch ({branch}) isn't in this project's folder, so there's nothing to compare against."
_UNAVAILABLE_GIT = 'Git could not read this workstream: {detail}'
_SHIPPED = (
    'This workstream shipped into {branch} — its changes are already there, '
    'so there is nothing left to compare.'
)
_SHIPPED_GONE = 'This workstream shipped into {branch} and its branch is no longer in this folder.'
_EMPTY = 'Nothing has changed on this branch yet.'


class ChangesUnavailable(Exception):
    """A file patch cannot be produced (missing repo/branch/path). Maps to 404."""


class StaleHead(Exception):
    """The branch moved since the file list was fetched. Maps to 409, carrying the new sha
    so the client can refetch the list instead of rendering a patch from a tree that is no
    longer what the user is looking at."""

    def __init__(self, head_sha: str, detail: str):
        self.head_sha = head_sha
        self.detail = detail
        super().__init__(detail)


def _blank(state: str, detail: str, **over) -> dict:
    out = {
        'base_ref': '',
        'head_ref': '',
        'head_sha': '',
        'state': state,
        'detail': detail,
        'files': [],
        'additions': 0,
        'deletions': 0,
        'files_truncated': False,
        'compare_url': '',
    }
    out.update(over)
    return out


def _resolve_ref(repo: str, name: str) -> tuple:
    """A branch name → `(ref, sha)` that actually exists in this clone, or `('', '')`.

    Mirror of the runner's `_resolve_default_target` (main.py:3469-3478) with ONE deliberate
    departure: no `git fetch`. That runs inside a job and may spend network time; this is a
    GET on the UI's critical path, and a local project frequently has no remote to fetch from
    at all. Local heads win first — exactly as `_resolve_default_target` does on its
    LOCAL_REPO path — and `origin/<name>` is the fallback for a clone that tracks a remote.
    """
    if not name:
        return '', ''
    for cand in (f'refs/heads/{name}', f'refs/remotes/origin/{name}', name):
        r = _rg._git_repo(repo, ['rev-parse', '--verify', '--quiet', cand + '^{commit}'])
        if r.returncode == 0 and (r.stdout or '').strip():
            return cand, r.stdout.strip()
    return '', ''


def _parse_numstat(raw: str) -> dict:
    """`git diff --numstat -z` → `{new_path: (additions, deletions, old_path)}`.

    Records are NUL-terminated. A plain entry is one record `adds\\tdels\\tpath`; a
    rename/copy is `adds\\tdels\\t` followed by TWO further records (old path, new path).
    Binary files report `-` for both counts.
    """
    out: dict = {}
    toks = raw.split('\0')
    i = 0
    while i < len(toks):
        rec, i = toks[i], i + 1
        if not rec:
            continue
        parts = rec.split('\t')
        if len(parts) < 3:
            continue
        adds, dels, path = parts[0], parts[1], parts[2]
        old = ''
        if path == '' and i + 1 < len(toks):
            old, path, i = toks[i], toks[i + 1], i + 2
        if path:
            out[path] = (adds, dels, old)
    return out


def _parse_name_status(raw: str) -> dict:
    """`git diff --name-status -z` → `{new_path: (letter, old_path)}`. R/C carry a score
    (`R100`) and are followed by two path records; everything else by one."""
    out: dict = {}
    toks = raw.split('\0')
    i = 0
    while i < len(toks):
        code, i = toks[i], i + 1
        if not code or i >= len(toks):
            continue
        if code[0] in ('R', 'C') and i + 1 < len(toks):
            out[toks[i + 1]] = (code[0], toks[i])
            i += 2
        else:
            out[toks[i]] = (code[0], '')
            i += 1
    return out


def _count(v: str) -> int:
    return int(v) if v.isdigit() else 0


def stream_changes(
    repo_path: str, *, head_branch: str, base_branch: str, shipped: bool = False
) -> dict:
    """The Changes pane payload for one stream. Never raises for an expected condition.

    `head_branch` is `stream.base_branch` (the work branch — see the module docstring);
    `base_branch` is `stream.target_branch` or the project default. `shipped` is the
    caller's read of `status == 'closed' and merge_state in (shipped, shipped_to_branch)`,
    which is what turns an empty diff from "nothing changed" into "already landed".
    """
    # base_ref/head_ref go out as the BRANCH NAMES the user knows, matching the Django twin
    # (which has only names to work with). The fully-qualified refs below are for git alone.
    named = {'base_ref': base_branch, 'head_ref': head_branch}
    if not repo_path or not os.path.isdir(repo_path):
        return _blank('unavailable', _UNAVAILABLE_REPO, **named)

    head_full, head_sha = _resolve_ref(repo_path, head_branch)
    base_full, base_sha = _resolve_ref(repo_path, base_branch)

    # Shipped short-circuits BEFORE the diff, mirroring the Django twin: ship is
    # `git merge --ff-only`, so merge-base == tip and the diff would be empty anyway — and an
    # empty file list reads as "you did nothing" rather than "it already landed".
    if shipped:
        detail = (_SHIPPED if head_sha else _SHIPPED_GONE).format(branch=base_branch)
        return _blank('shipped', detail, head_sha=head_sha, **named)

    if not head_sha:
        return _blank('unavailable', _UNAVAILABLE_HEAD.format(branch=head_branch or '?'), **named)
    if not base_sha:
        return _blank(
            'unavailable',
            _UNAVAILABLE_BASE.format(branch=base_branch or '?'),
            head_sha=head_sha,
            **named,
        )

    spec = f'{base_full}...{head_full}'
    num = _rg._git_repo(repo_path, ['diff', '--numstat', '-z', '-M', spec])
    if num.returncode != 0:
        return _blank(
            'unavailable',
            _UNAVAILABLE_GIT.format(detail=_rg._sanitize(num.stderr)),
            head_sha=head_sha,
            **named,
        )
    nst = _rg._git_repo(repo_path, ['diff', '--name-status', '-z', '-M', spec])
    if nst.returncode != 0:
        return _blank(
            'unavailable',
            _UNAVAILABLE_GIT.format(detail=_rg._sanitize(nst.stderr)),
            head_sha=head_sha,
            **named,
        )

    counts = _parse_numstat(num.stdout or '')
    statuses = _parse_name_status(nst.stdout or '')

    files: list = []
    additions = deletions = 0
    for path in sorted(counts):
        adds, dels, old = counts[path]
        letter, old_status = statuses.get(path, ('M', ''))
        binary = adds == '-'
        a, d = _count(adds), _count(dels)
        additions += a
        deletions += d
        files.append(
            {
                'path': path,
                'old_path': old or old_status,
                'status': _STATUS.get(letter, 'modified'),
                'additions': a,
                'deletions': d,
                'binary': binary,
                # A patch exists for every text change, deletions included (the removal hunk is
                # the point). Binary files have no hunk text to render.
                'patch_available': not binary,
            }
        )

    if not files:
        return _blank('empty', _EMPTY, head_sha=head_sha, **named)

    truncated = len(files) > MAX_FILES
    return {
        'base_ref': base_branch,
        'head_ref': head_branch,
        'head_sha': head_sha,
        'state': 'ready',
        'detail': '',
        'files': files[:MAX_FILES],
        'additions': additions,
        'deletions': deletions,
        'files_truncated': truncated,
        'compare_url': '',
    }


def _safe_path(path: str) -> str:
    """The requested path is user input off a query string. It is only ever used as a git
    pathspec after `--`, so it cannot become a flag — but `..` would let a pathspec point
    outside the repo, so it is refused rather than normalised."""
    p = (path or '').strip()
    if p.startswith('./'):  # NOT lstrip('./') — that eats the dot of `.github/…`
        p = p[2:]
    if not p or p.startswith('/') or '..' in p.split('/'):
        raise ChangesUnavailable('That file path is not valid.')
    return p


def file_patch(
    repo_path: str, *, head_branch: str, base_branch: str, path: str, head_sha: str
) -> dict:
    """One file's unified diff, `base...head`, or a refusal.

    `head_sha` is the stamp the file list was built from. If the branch has moved since, the
    patch would describe a tree the user is not looking at — so this raises `StaleHead`
    (409) with the current sha instead of silently answering about something else.

    Renames: the pathspec is the NEW path only, so with the delete side excluded git cannot
    pair the two halves and renders the file as an addition. The row in the file list already
    carries `old_path`, which is where the rename is stated.
    """
    p = _safe_path(path)
    if not repo_path or not os.path.isdir(repo_path):
        raise ChangesUnavailable(_UNAVAILABLE_REPO)

    head_ref, current = _resolve_ref(repo_path, head_branch)
    if not current:
        raise ChangesUnavailable(_UNAVAILABLE_HEAD.format(branch=head_branch or '?'))
    if head_sha and head_sha != current:
        raise StaleHead(
            current, 'This workstream has changed since you opened it — reloading the file list.'
        )

    base_ref, base_sha = _resolve_ref(repo_path, base_branch)
    if not base_sha:
        raise ChangesUnavailable(_UNAVAILABLE_BASE.format(branch=base_branch or '?'))

    res = _rg._git_repo(
        repo_path, ['diff', '--unified=3', '-M', f'{base_ref}...{head_ref}', '--', p]
    )
    if res.returncode != 0:
        raise ChangesUnavailable(_UNAVAILABLE_GIT.format(detail=_rg._sanitize(res.stderr)))

    body = res.stdout or ''
    truncated = len(body) > MAX_PATCH_CHARS
    if truncated:
        body = body[:MAX_PATCH_CHARS] + '\n… (diff truncated)\n'
    return {'path': p, 'patch': body, 'truncated': truncated, 'head_sha': current}
