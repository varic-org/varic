"""What a workstream changed, read ONE way for everything that asks.

Two things ask: the Changes pane (`api/streams.py`) and a chat Review (`chat_review.py`).
They must never describe two different diffs, so both read through here.

There are two sources, and which one answers is the project's, not the caller's:

  * a project on this computer -> the folder, through the box (`local_changes`);
  * a cloud project            -> GitHub's three-dot compare of the pushed branch
    (`api._stream_compare`, which keeps its 5-minute cache and its seams in `api/streams.py`).

`summary` never raises: every way there can be nothing to show is a state and a sentence.
`file_patch` raises `Unavailable`, whose message is the sentence to show.
"""

from ninja.errors import HttpError

from . import api, local_box, local_changes
from .models import RunSession
from .slugs import repo_path

Unavailable = local_changes.Unavailable

# GitHub's file-status vocabulary is wider than ours. Map explicitly — passing their
# strings through would leak 'copied'/'changed'/'unchanged' into a UI that only knows
# four states.
GH_STATUS = {
    'added': 'added',
    'copied': 'added',
    'removed': 'removed',
    'renamed': 'renamed',
    'modified': 'modified',
    'changed': 'modified',
    'unchanged': 'modified',
}
_CUT = '\n… diff truncated — open it on GitHub to see the rest.'


def refs(stream, project) -> tuple:
    """(base_ref, head_ref) for a stream's diff.

    NAMING TRAP: `stream.base_branch` is the stream's WORK branch (whatever the project's
    `branch_template` minted, e.g. `runner/feat/checkout-redesign-s58`) — it is the HEAD of
    the diff, not the base. The base is the stream's target branch,
    falling back to the project default. Getting this backwards renders every diff
    inverted, which reads as plausible right up until someone reverts the wrong file."""
    base = stream.target_branch or project.default_branch or 'main'
    return base, stream.base_branch


def shipped(stream) -> bool:
    return stream.merge_state in (
        RunSession.MergeState.SHIPPED,
        RunSession.MergeState.SHIPPED_TO_BRANCH,
    )


def compare_url(project, base: str, head: str) -> str:
    """The github.com compare page for this diff. '' when we don't know the repo.
    GitHub's `compare/a...b` is already THREE-DOT (merge-base) semantics — the same
    semantics the folder gets from `git diff base...head`. Keep both three-dot or the
    same stream renders differently in cloud vs desktop."""
    if not project.github_repo:
        return ''
    return f'https://github.com/{repo_path(project.github_repo)}/compare/{base}...{head}'


def compare_head_sha(data: dict) -> str:
    """The sha the diff's head resolved to. Compare has no top-level head field: the last
    commit IS the head, and with no commits the head has not moved off the merge base."""
    commits = data.get('commits') or []
    if commits:
        return commits[-1].get('sha') or ''
    for k in ('merge_base_commit', 'base_commit'):
        sha = (data.get(k) or {}).get('sha')
        if sha:
            return sha
    return ''


def capped(patch: str) -> tuple:
    """(patch, truncated) under the pane's per-file cap."""
    if len(patch) <= api._PATCH_CHAR_CAP:
        return patch, False
    return patch[: api._PATCH_CHAR_CAP] + _CUT, True


def _changed_file(f: dict) -> dict:
    patch = f.get('patch') or ''
    additions, deletions = f.get('additions') or 0, f.get('deletions') or 0
    return {
        'path': f.get('filename') or '',
        'old_path': f.get('previous_filename') or '',
        'status': GH_STATUS.get(f.get('status') or '', 'modified'),
        'additions': additions,
        'deletions': deletions,
        # GitHub omits `patch` for binaries AND for files over its own patch cap; only the
        # former also reports zero line counts. `patch_available` is what the UI gates on.
        'binary': not patch and additions == 0 and deletions == 0,
        'patch_available': bool(patch),
    }


def _compare(project, base, head, refresh=False) -> dict:
    """The cached compare, with every refusal as the one exception."""
    from agentbuilder.integrations.github import GitHubError

    try:
        return api._stream_compare(project, base, head, refresh=refresh)
    except (HttpError, GitHubError) as exc:
        # Token resolution (identity-gated) and GitHub both refuse in remedy copy.
        raise Unavailable(str(exc)) from exc


def summary(project, stream, refresh: bool = False) -> dict:
    """`StreamChangesOut`'s fields: the file list and line counts, no patch bodies.

    `state` is ready | empty | shipped | unavailable. Never raises on a GitHub or folder
    problem: an unreachable repo, a missing sign-in or a rate limit come back as
    'unavailable' with the remedy copy in `detail`."""
    base, head = refs(stream, project)
    if local_box.runs_here(project):
        # The branch is in the folder and nowhere else: read it there, not from GitHub.
        return local_changes.summary(project, base, head, shipped(stream))
    out = {
        'base_ref': base,
        'head_ref': head,
        'head_sha': '',
        'files': [],
        'additions': 0,
        'deletions': 0,
        'files_truncated': False,
        'files_total': 0,
        'compare_url': compare_url(project, base, head),
    }
    if shipped(stream):
        # A shipped stream was merged --ff-only and its branch was left in place, so the
        # merge base IS the tip and the diff is legitimately empty. Saying "no changes"
        # here would be true and completely misleading.
        detail = (
            f'This workstream shipped — its work is already merged into {base}, so there is '
            'nothing left to compare. Use the compare link to see what it landed.'
        )
        return {**out, 'state': 'shipped', 'detail': detail}
    if not project.github_repo:
        detail = (
            'No GitHub repository is connected to this project, so there is nothing to '
            'compare. Connect one in project settings.'
        )
        return {**out, 'state': 'unavailable', 'detail': detail}
    try:
        data = _compare(project, base, head, refresh)
    except Unavailable as exc:
        return {**out, 'state': 'unavailable', 'detail': str(exc)}

    raw = data.get('files') or []
    out['head_sha'] = compare_head_sha(data)
    out['additions'] = sum(f.get('additions') or 0 for f in raw)
    out['deletions'] = sum(f.get('deletions') or 0 for f in raw)
    # GitHub caps its own files array at 300 and gives no "there were more" signal, so an
    # exactly-300 diff reports truncated. Over-reporting beats silently hiding files.
    out['files_truncated'] = len(raw) >= api._CHANGES_FILE_CAP
    out['files_total'] = len(raw)
    out['files'] = [_changed_file(f) for f in raw[: api._CHANGES_FILE_CAP]]
    if not out['files']:
        return {**out, 'state': 'empty', 'detail': 'This workstream has not changed any files yet.'}
    return {**out, 'state': 'ready', 'detail': ''}


def file_patch(project, stream, path: str) -> dict:
    """`{'head_sha', 'patch', 'truncated'}` for one file, from the same read as `summary`.
    `patch` is `''` when there is no text diff for that path: it is binary, too large for
    the source to render, or not one of the changed files."""
    base, head = refs(stream, project)
    if local_box.runs_here(project):
        return local_changes.file_patch(project, base, head, path)
    data = _compare(project, base, head)
    match = next((f for f in (data.get('files') or []) if f.get('filename') == path), {})
    patch, truncated = capped(match.get('patch') or '')
    return {'head_sha': compare_head_sha(data), 'patch': patch, 'truncated': truncated}
