"""Revert and Ship of a workstream built by chatting, on the worker that holds its worktree.

Revert undoes one saved step with a new commit, where the chat's git runs (the sandbox for a
sandboxed builder). Ship pushes the chat's HEAD to the workstream's branch on GitHub the way
`agent_pr.push` does (from a bare repository of Varic's own, never forced, the token never in
the chat's folder), and Varic then opens the pull request. A project folder on this computer
also gets the branch moved in it, and with no GitHub that is all Ship does.

-> {checkpoint} or {shipped: {sha, pushed}}, or {error: a sentence for the person}.
"""

from __future__ import annotations

from pathlib import Path

from agents_core import worktree_git, worktrees
from llm_core.runtime.scrub import sanitize_error

from . import agent_pr
from . import executor_git as git

NO_STEPS = 'This workstream has no saved steps yet.'


def run(spec: dict, repo: str, required: bool) -> dict:
    job = spec['workstream']
    tree = Path(repo) / worktree_git.DIR / f'{spec["agent_id"]}-{job["session"]}'
    if not worktree_git.whole(tree):
        return {'error': NO_STEPS}
    if job['op'] == 'revert':
        return _revert(spec, job, repo, tree, required)
    return _ship(spec, job, repo, tree)


def _revert(spec, job, repo, tree, required) -> dict:
    try:
        made = worktrees.undo(repo, tree, job['before'], job['after'], job['message'],
                              boxed=spec['agent'].get('sandbox', True), required=required)  # fmt: skip
    except Exception as exc:
        return {'error': f'Could not revert the step: {sanitize_error(exc)[:300]}'}
    return {'error': made['refused']} if 'refused' in made else {'checkpoint': made}


def _ship(spec, job, repo, tree) -> dict:
    branch, pushed, sha = job['branch'], bool(job.get('repo')), ''
    if pushed:
        try:
            sha = agent_pr.push(str(tree), job['repo'], branch, spec.get('push_token') or '')
        except git.GitError as exc:
            return {'error': f'Could not push to {branch}: {exc.msg[:300]}'}
    if job.get('local'):
        try:
            sha = _move(repo, tree, branch)
        except RuntimeError as exc:
            if not pushed:
                return {'error': str(exc)[:300]}
    return {'shipped': {'sha': sha, 'pushed': pushed}}


def _is(repo, *args) -> bool:
    try:
        worktree_git.git(repo, *args)
    except RuntimeError:
        return False
    return True


def _move(repo, tree, branch) -> str:
    """Put the chat's work on `branch` in the person's folder, without touching their checkout."""
    if worktree_git.git(repo, 'branch', '--show-current') == branch:
        raise RuntimeError(
            f'{branch} is checked out in the project folder. Switch away from it first.'
        )
    tip = worktree_git.git(tree, 'rev-parse', 'HEAD')
    if _is(repo, 'rev-parse', '--verify', '--quiet', f'refs/heads/{branch}') and not _is(
        repo, 'merge-base', '--is-ancestor', f'refs/heads/{branch}', tip
    ):
        raise RuntimeError(
            f'{branch} has commits this workstream does not have, so it was left as it is.'
        )
    try:
        worktree_git.git(repo, 'branch', '--force', '--end-of-options', branch, tip)
    except RuntimeError as exc:
        raise RuntimeError(f'Could not move {branch}: {exc}') from None
    return tip
