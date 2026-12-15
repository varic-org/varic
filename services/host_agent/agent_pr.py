"""`open_pull_request` from an agent's turn: the commits are in its folder on this worker, so the
worker pushes them between Varic's two steps (`devtools/agents_issues.py`): `plan` names the
branch, this pushes HEAD there, `open` opens the pull request on the branch pushed.

It pushes with the GitHub token the turn's spec already carries (the one its folder was cloned
with); Varic's answers never carry one. The folder is the turn's checkout of its first repo
(`agent_unit._workdir`); another of its repos is the clone under `.repos/<owner>__<name>`.

The folder is the agent's to write, its `.git/config` included, so git never pushes FROM it
with the token: HEAD is fetched into a bare repository of Varic's own (`executor_git`'s hardened
git: no hooks, no helpers, no filters) and pushed from there to github.com, never forced.
"""

from __future__ import annotations

import os
import shutil
import tempfile

from agents_core.rules import varic_name

from . import executor_git as git

NAME = 'open_pull_request'
PUSH_TIMEOUT_S = 120


def call(ask, spec: dict, tool: str, args: dict) -> dict:
    """`ask(tool, args) -> answer` is Varic's; every other tool goes straight to it."""
    if varic_name(tool) != NAME:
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


def folder(spec: dict, repo: str) -> str:
    """Where `repo`'s commits are: the turn's folder (a chat's own worktree, when it has one),
    or its clone under the agent's checkout's `.repos/`."""
    base = spec.get('workdir') or ''
    if repo.lower() == (spec.get('github_repo') or '').lower():
        return base
    return os.path.join(spec.get('repos_root') or base, '.repos', repo.replace('/', '__'))


def push(folder: str, repo: str, branch: str, token: str) -> str:
    """HEAD of `folder` pushed to `repo`'s `branch`; its sha."""
    if not os.path.exists(os.path.join(folder, '.git')):
        raise git.GitError('notgit', 'Your folder is not a git repository.')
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
