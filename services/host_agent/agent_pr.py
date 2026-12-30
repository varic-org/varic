"""`open_pull_request` from an agent's turn: the commits are in its folder on this worker, so the
worker pushes them between Varic's two steps (`devtools/agents_issues.py`): `plan` names the
branch, this pushes HEAD there, `open` opens the pull request on the branch pushed.

It pushes with the GitHub token the turn's spec already carries (the one its folder was cloned
with); Varic's answers never carry one. The folder is the turn's checkout of its first repo
(`agent_unit._workdir`); another of its repos is the clone under `.repos/<owner>__<name>`.

The folder is the agent's to write, its `.git/config` included, so git never pushes FROM it
with the token: HEAD is fetched into a bare repository of Varic's own (`executor_git`'s hardened
git: no hooks, no helpers, no filters) and pushed from there to github.com, never forced.

`fetch_pull_request` and `push_to_pull_request` (`devtools/agents_pr_branch.py`) are the same
for a pull request that is open already: Varic's `plan` names its branch, and the branch comes
into the folder, or HEAD goes out to it, through that bare repository.
"""

from __future__ import annotations

import os
import shutil
import tempfile

from agents_core import worktree_git
from agents_core.rules import varic_name

from . import executor_git as git

NAME = 'open_pull_request'
FETCH, PUSH = 'fetch_pull_request', 'push_to_pull_request'
PUSH_TIMEOUT_S = 120
MOVED = (
    ' When the branch moved on GitHub: call fetch_pull_request, run git rebase origin/{branch}, '
    'and push again.'
)


def call(ask, spec: dict, tool: str, args: dict) -> dict:
    """`ask(tool, args) -> answer` is Varic's; every other tool goes straight to it."""
    name = varic_name(tool)
    if name in (FETCH, PUSH):
        return _branch(ask, spec, tool, name, args)
    if name != NAME:
        return ask(tool, args)
    plan = ask(tool, {**args, 'step': 'plan'})
    if plan.get('error') or not plan.get('plan'):
        return plan
    repo, branch = plan['plan']['repo'], plan['plan']['branch']
    token = spec.get('github_token') or ''
    if not token:
        return {'error': f'This worker has no GitHub credential for {repo} in this turn.'}
    try:
        push(folder(spec, repo), repo, branch, token)
    except git.GitError as exc:
        return {'error': f'Could not push your commits to {branch}: {exc.msg}'}
    return ask(tool, {**args, 'step': 'open', 'branch': branch})


def _branch(ask, spec: dict, tool: str, name: str, args: dict) -> dict:
    plan = ask(tool, {**args, 'step': 'plan'})
    if plan.get('error') or not plan.get('plan'):
        return plan
    p = plan['plan']
    repo, branch = p['repo'], p['branch']
    token = spec.get('github_token') or ''
    if not token:
        return {'error': f'This worker has no GitHub credential for {repo} in this turn.'}
    where = folder(spec, repo)
    if name == FETCH:
        try:
            sha = fetch(where, repo, branch, token)
        except git.GitError as exc:
            return {'error': f'Could not fetch {branch}: {exc.msg}'}
        said = (
            f'Pull request #{p["number"]} is on branch {branch}, now in your folder as '
            f'origin/{branch} at {sha[:12]}. Work on it with: git checkout -B {branch} '
            f'origin/{branch}'
        )
        return {'text': ' '.join(filter(None, [said + '.', p.get('note')]))}
    try:
        sha = push(where, repo, branch, token)
    except git.GitError as exc:
        moved = MOVED.format(branch=branch)
        return {'error': f'Could not push to {branch}.{moved} git said: {exc.msg[:200]}'}
    return {'text': f'Pushed {sha} to {branch}, the branch of pull request #{p["number"]}.'}


def folder(spec: dict, repo: str) -> str:
    """Where `repo`'s commits are: the turn's folder (a chat's own worktree, when it has one),
    or its clone under the agent's checkout's `.repos/`."""
    base = spec.get('workdir') or ''
    if repo.lower() == (spec.get('github_repo') or '').lower():
        return base
    return os.path.join(spec.get('repos_root') or base, '.repos', repo.replace('/', '__'))


def fetch(folder: str, repo: str, branch: str, token: str) -> str:
    """`repo`'s `branch` as `origin/<branch>` in `folder`; its sha. HEAD goes into the bare
    repository first, so only what the folder lacks is downloaded."""
    if not os.path.exists(os.path.join(folder, '.git')):
        raise git.GitError('notgit', 'Your folder is not a git repository.')
    branch = git.rev(branch)
    tmp = tempfile.mkdtemp(prefix='varic-pr-')
    try:
        git._git(tmp, ['init', '-q', '--bare'], 30)
        try:
            git._git(tmp, ['fetch', '-q', '--no-tags', os.path.realpath(folder), 'HEAD'],
                     PUSH_TIMEOUT_S, protocols=('file',))  # fmt: skip
        except git.GitError:
            pass  # a folder with no commit yet: everything is downloaded
        with git.credential(token) as auth:
            git._git(tmp, ['fetch', '-q', '--no-tags', f'https://github.com/{repo}.git',
                           f'+refs/heads/{branch}:refs/heads/{branch}'],
                     PUSH_TIMEOUT_S, protocols=('https',), auth=auth)  # fmt: skip
        sha = git._git(tmp, ['rev-parse', f'refs/heads/{branch}'], 30).decode().strip()
        git._git(folder, ['fetch', '-q', '--no-tags', tmp,
                          f'+refs/heads/{branch}:refs/remotes/origin/{branch}'],
                 PUSH_TIMEOUT_S, protocols=('file',))  # fmt: skip
        return sha
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def push(folder: str, repo: str, branch: str, token: str) -> str:
    """HEAD of `folder` pushed to `repo`'s `branch`; its sha."""
    if not os.path.exists(os.path.join(folder, '.git')):
        raise git.GitError('notgit', 'Your folder is not a git repository.')
    if held := worktree_git.leaked(folder):
        raise git.GitError(
            'secret', f'the commits hold {", ".join(held)}, a private env file. Take it out first.'
        )
    branch = git.rev(branch)
    tmp = tempfile.mkdtemp(prefix='varic-pr-')
    try:
        git._git(tmp, ['init', '-q', '--bare'], 30)
        git._git(tmp, ['fetch', '-q', '--no-tags', os.path.realpath(folder), 'HEAD'],
                 PUSH_TIMEOUT_S, protocols=('file',))  # fmt: skip
        sha = git._git(tmp, ['rev-parse', 'FETCH_HEAD'], 30).decode().strip()
        with git.credential(token) as auth:
            git._git(tmp, ['push', '-q', f'https://github.com/{repo}.git', f'{sha}:refs/heads/{branch}'],
                     PUSH_TIMEOUT_S, protocols=('https',), auth=auth)  # fmt: skip
        return sha
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
