"""An agent's tools for a pull request that is already open: `fetch_pull_request` brings its
branch into the agent's folder, `push_to_pull_request` pushes the agent's commits to it.

Both run on the worker, where the folder is (`host_agent/agent_pr.py`), with the GitHub token the
turn already holds, so they work the same with or without a sandbox and need no git login on
the machine. Varic's part is the plan: which repository and branch the pull request names, and
whether the agent may touch it. The answer never carries a token. A worker older than `SINCE`
does not know the tools, so it is never offered them.
"""

from __future__ import annotations

import re

import requests

from core import release

from . import agents_github, issue_keys
from .models import Workspace

#: The first release whose worker knows the `pull_request_branch` tool group.
SINCE = release.parse('2.0.2')
GROUP = 'pull_request_branch'
FETCH, PUSH = 'fetch_pull_request', 'push_to_pull_request'
_LINK = re.compile(r'https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)')
NO_KEY = (
    'This pull request names no ticket key: commit without one, and say so when you finish. '
    'Never rename its branch and never ask for a ticket for it.'
)


def box_knows(box) -> bool:
    """This computer, no box, or a dev build (no version) know the group; else by release."""
    if box is None or box.this_computer:
        return True
    got = release.parse(box.agent_version)
    return got is None or got >= SINCE


def groups(tools, github: bool, box) -> list:
    """The group, for a turn whose agent reaches GitHub and can run git (`bash`)."""
    return [GROUP] if github and 'bash' in (tools or ()) and box_knows(box) else []


def tool(turn, name, args) -> dict:
    """The plan the worker carries out: {repo, branch, number, note}."""
    from . import execution

    if name not in (FETCH, PUSH):
        raise ValueError(f'{name} is not one of the pull request tools.')
    agent = turn.agent
    ctx = execution.of_agent(agent)
    repo, number = _which(args, agents_github.repos(agent))
    token = agents_github.token(ctx)
    if not token:
        raise ValueError(agents_github.no_github())
    pr = _read(repo, number, token)
    head = pr.get('head') or {}
    source = (head.get('repo') or {}).get('full_name') or ''
    if source.lower() != repo.lower():
        raise ValueError(
            f'Pull request #{number} comes from another repository'
            f'{f" ({source})" if source else ""}: Varic does not work on its branch.'
        )
    branch = str(head.get('ref') or '')
    if name == PUSH:
        if pr.get('state') != 'open':
            ended = 'merged' if pr.get('merged') else 'closed'
            raise ValueError(f'Pull request #{number} is {ended}: nothing is pushed to it.')
        if branch == ((pr.get('base') or {}).get('repo') or {}).get('default_branch'):
            raise ValueError(
                f'Pull request #{number} comes from {branch}, the repository’s main branch: '
                'Varic does not push there.'
            )
    ws = (issue_keys.naming(ctx.project) if ctx.project is not None else ctx.workspace) or Workspace()  # fmt: skip
    note = commit_note(ws, branch, str(pr.get('title') or '')) if name == FETCH else ''
    return {'text': '', 'plan': {'repo': repo, 'branch': branch, 'number': number, 'note': note}}


def commit_note(ws, branch: str, title: str) -> str:
    """What a workspace that wants ticket keys says for a pull request that exists: the key its
    branch or title names, else to go on without one. '' when it wants none."""
    if not ws.require_issue_key:
        return ''
    try:
        found = re.search(ws.issue_key_pattern, branch) or re.search(ws.issue_key_pattern, title)
    except re.error:
        found = None
    if not found:
        return NO_KEY
    return (
        f'Ticket key for your commit messages: {found.group(0)} (this pull request’s). '
        'Never rename its branch and never ask for another ticket.'
    )


def _which(args, mine) -> tuple[str, int]:
    said = str(args.get('pull_request') or '').strip()
    repo = str(args.get('repo') or '').strip()
    if found := _LINK.match(said):
        repo, said = found[1], found[2]
    number = said.lstrip('#')
    if not number.isdigit():
        raise ValueError('Give pull_request: its number, or its link on github.com.')
    repo = repo or (mine[0] if len(mine) == 1 else '')
    match = next((m for m in mine if m.lower() == repo.lower()), '')
    if not match:
        raise ValueError(
            f'Give repo, one of yours: {", ".join(mine)}.' if mine else 'You have no repository.'
        )
    return match, int(number)


def _read(repo, number, token) -> dict:
    resp = requests.get(
        f'https://api.github.com/repos/{repo}/pulls/{number}', timeout=30,
        headers=agents_github._headers(token),
    )  # fmt: skip
    if resp.status_code == 404:
        raise ValueError(f'{repo} has no pull request #{number}.')
    if resp.status_code != 200:
        raise ValueError(f'GitHub did not give pull request #{number} ({resp.status_code}).')
    return resp.json()
