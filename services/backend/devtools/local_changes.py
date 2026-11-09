"""The Changes pane for a project that runs on this computer: the diff comes from the folder.

Hosted answers the pane from GitHub's compare API (`api/streams.py`). A project here usually
has no GitHub repository, and its workstream branch exists in the person's folder and
nowhere else, so the same two answers are read through the box agent (`box_rpc` ->
`host_agent.executor`, op `git_changes`): one read-only question, between two COMMITS. What
is on the branch is what is shown; the working tree, with whatever the person has not
committed, is never read and never touched.

The payloads are the ones `api/streams.py` builds from GitHub, field for field, and the
semantics are the same three-dot diff (from the merge base). `compare_url` is always `''`:
there is no page on github.com for a branch GitHub has never seen.

Nothing here raises for a condition a person can cause. A folder that is gone, a branch that
is not there yet and a git failure are each `unavailable` with one sentence.
"""

from . import box_rpc

_NO_FOLDER = "Varic could not read this project's folder, so there is nothing to compare: {why}"
_NO_HEAD = (
    "This workstream's branch ({branch}) is not in this project's folder yet. It is created "
    'when the first ticket runs.'
)
_NO_BASE = (
    "The branch this workstream ships into ({branch}) is not in this project's folder, so "
    'there is nothing to compare against.'
)
_SHIPPED = (
    'This workstream shipped — its work is already merged into {branch}, so there is nothing '
    'left to compare.'
)
_EMPTY = 'This workstream has not changed any files yet.'
_TRUNCATED = "\n… diff truncated — the rest of this file's changes are not shown."


class Unavailable(Exception):
    """The folder could not answer; the message is the sentence to show."""


def _ask(project, base, head, path=''):
    args = {'project_id': project.id, 'base': base, 'head': head, 'path': path}
    try:
        reply = box_rpc.call(project.box, 'git_changes', args)
    except box_rpc.BoxError as exc:
        raise Unavailable(_NO_FOLDER.format(why=exc)) from exc
    if not reply.get('ok'):
        why = (reply.get('error') or {}).get('msg') or 'git could not answer.'
        raise Unavailable(_NO_FOLDER.format(why=why))
    data = reply['data']
    if not data['head_sha']:
        raise Unavailable(_NO_HEAD.format(branch=head or '?'))
    if not data['base_sha']:
        raise Unavailable(_NO_BASE.format(branch=base or '?'))
    return data


def summary(project, base, head, shipped) -> dict:
    """`StreamChangesOut`'s fields for one workstream."""
    out = {
        'base_ref': base,
        'head_ref': head,
        'head_sha': '',
        'files': [],
        'additions': 0,
        'deletions': 0,
        'files_truncated': False,
        'files_total': 0,
        'compare_url': '',
    }
    if shipped:
        # Merged fast-forward: the merge base IS the tip, so the diff is empty and "no
        # changes" would be true and misleading (the same answer hosted gives first).
        return {**out, 'state': 'shipped', 'detail': _SHIPPED.format(branch=base)}
    try:
        data = _ask(project, base, head)
    except Unavailable as exc:
        return {**out, 'state': 'unavailable', 'detail': str(exc)}
    out['head_sha'] = data['head_sha']
    if not data['files']:
        return {**out, 'state': 'empty', 'detail': _EMPTY}
    files = [{**f, 'patch_available': not f['binary']} for f in data['files']]
    counts = {k: data[k] for k in ('additions', 'deletions', 'files_truncated')}
    counts['files_total'] = data.get('files_total', len(files))
    return {**out, **counts, 'files': files, 'state': 'ready', 'detail': ''}


def file_patch(project, base, head, path) -> dict:
    """`{'head_sha', 'patch', 'truncated'}` for one file. `patch` is `''` when the file has
    no text diff: it is binary, or not part of this workstream's changes."""
    data = _ask(project, base, head, path)
    patch, truncated = data.get('patch') or '', bool(data.get('truncated'))
    if truncated:
        patch += _TRUNCATED
    return {'head_sha': data['head_sha'], 'patch': patch, 'truncated': truncated}
