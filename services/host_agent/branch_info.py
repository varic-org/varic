"""The branch a setup checks out, and the remote default branch's head (`setup_core.branch_facts`).

Read-only git, and nothing here fails a run: a question git cannot answer leaves its key out.
`remote` is the box's (a mirror clone of GitHub); `local` is a folder on this computer, where
the default is what the clone recorded (`origin/HEAD`) and nothing is fetched.
"""

from __future__ import annotations

from . import executor_git

_T = 30


def _ask(root, args, auth=None, protocols=()) -> str:
    try:
        out = executor_git._git(root, args, _T, protocols=protocols, auth=auth)
    except executor_git.GitError:
        return ''
    return out.decode('utf-8', 'replace').strip()


def _commit(root, ref: str) -> dict:
    got = _ask(root, ['log', '-1', '--format=%H %ct', ref, '--']).split()
    return {'commit': got[0], 'date': int(got[1])} if len(got) == 2 and got[1].isdigit() else {}


def _short(ref: str, prefix: str) -> str:
    return ref[len(prefix) :] if ref.startswith(prefix) else ''


def remote(mirror: str, workspace: str, ref: str, auth=None) -> dict:
    """`ref` as checked out in `workspace`, and the remote's default branch as GitHub says it
    now (`ls-remote --symref`), else as the mirror recorded it when it was cloned."""
    name = ref
    if ref == 'HEAD':
        name = _short(_ask(mirror, ['symbolic-ref', '-q', 'HEAD']), 'refs/heads/')
    out = {'name': name, **_commit(workspace, 'HEAD')}
    said = _ask(mirror, ['ls-remote', '--symref', 'origin', 'HEAD'], auth=auth,
                protocols=executor_git.SYNC_PROTOCOLS)  # fmt: skip
    default = ''
    for line in said.splitlines():
        if line.startswith('ref:') and line.endswith('\tHEAD'):
            default = _short(line.split()[1], 'refs/heads/')
    default = default or _short(_ask(mirror, ['symbolic-ref', '-q', 'HEAD']), 'refs/heads/')
    if default:
        head = _commit(mirror, f'refs/heads/{default}')
        out.update(default=default, default_commit=head.get('commit', ''),
                   default_date=head.get('date', 0))  # fmt: skip
    return out


def local(repo: str) -> dict:
    """The folder's checked-out branch, and `origin/HEAD` when the clone recorded one."""
    out = {'name': _short(_ask(repo, ['symbolic-ref', '-q', 'HEAD']), 'refs/heads/'),
           **_commit(repo, 'HEAD')}  # fmt: skip
    default = _short(
        _ask(repo, ['symbolic-ref', '-q', 'refs/remotes/origin/HEAD']), 'refs/remotes/origin/'
    )
    if default:
        head = _commit(repo, f'refs/remotes/origin/{default}')
        out.update(default=default, default_commit=head.get('commit', ''),
                   default_date=head.get('date', 0))  # fmt: skip
    return out
