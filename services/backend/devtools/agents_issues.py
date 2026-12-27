"""An agent's "Issues & pull requests" tools (the `issues` tool): create an issue in the
workspace's tracker, and open a pull request named the way the workspace names them. Each is
offered only when the workspace can (`groups`); with no project, the workspace's naming and the
repo the agent works on.

`open_pull_request` runs in two steps because the commits are on the worker: `plan` names the
branch (free in the repository and on GitHub), the worker pushes HEAD there with the token its
turn already holds (`host_agent/agent_pr.py`; the answer never carries one), and `open` opens
the pull request and comments it on its issue once. A worker older than `ISSUES_SINCE` does
not know these tools, so it is never offered them.
"""

from __future__ import annotations

import logging
import re

import requests

from core import release
from integrations.tracker import TrackerError

from . import agents_github, branch_claim, branch_naming, issue_keys, tracker_agents, trackers
from .models import Workspace

#: The first release whose worker knows the `issues` and `pull_requests` tool groups and pushes
#: for `open_pull_request`; an older one raises on an unknown group.
ISSUES_SINCE = release.parse('1.0.15')
NAME = 'issues'
log = logging.getLogger(__name__)
CREATE, OPEN = 'create_issue', 'open_pull_request'
TITLE_MAX = 250
_LABEL = {'branch': 'branch name', 'pr_title': 'pull request title'}


def _where(agent):
    from . import execution

    ctx = execution.of_agent(agent)
    ws = issue_keys.naming(ctx.project) if ctx.project is not None else ctx.workspace
    return ctx, ws or Workspace(), agents_github.repos(agent)


def capable(agent, ctx=None, repos=None) -> dict:
    """Which of the tools the workspace can give this agent now: a tracker that creates
    issues (and agents may), a GitHub that reaches its repo."""
    if ctx is None:
        ctx, _, repos = _where(agent)
    if not box_knows(ctx.box):
        return {'issues': False, 'pull_requests': False}
    repo = repos[0] if repos else ''
    return {
        'issues': not tracker_agents.refusal(ctx.project, ctx.workspace, repo),
        'pull_requests': agents_github.available(ctx, repos),
    }


def box_knows(box) -> bool:
    """This computer, no box, or a dev build (no version) know the tools; else by release."""
    if box is None or box.this_computer:
        return True
    got = release.parse(box.agent_version)
    return got is None or got >= ISSUES_SINCE


def groups(agent, ctx, repos) -> list:
    """The Varic tool groups this agent is offered: none unless it has the tool, and each only
    while its capability exists. Never a stub."""
    if NAME not in (agent.tools or []):
        return []
    return [g for g, ok in capable(agent, ctx, repos).items() if ok]


def rules(ws) -> str:
    """The workspace's naming as a short block for an agent that works on a repo, so raw git
    follows it too; '' when the workspace names things the default way."""
    said = [
        ws.branch_template and f'Branch: {ws.branch_template}',
        ws.pr_title_template and f'Pull request title: {ws.pr_title_template}',
        ws.commit_template and f'Commit messages start with: {ws.commit_template}',
        ws.require_issue_key
        and 'A ticket key matching {} in every {}.'.format(
            ws.issue_key_pattern, ', '.join(ws.issue_key_required_in).replace('_', ' ')
        ),
    ]
    said = [s for s in said if s]
    if not said:
        return ''
    return '\n'.join(
        [
            '## Naming in this workspace',
            *(f'- {s}' for s in said),
            '{ticket} is the ticket key, {type} feat or fix, {slug} a few words in kebab-case. '
            'Name branches, commits and pull requests this way, with git too.',
        ]
    )


def tool(turn, name, args) -> str | dict:
    if name == CREATE:
        return _create(turn, args)
    if name == OPEN:
        return _open(turn, args)
    raise ValueError(f'{name} is not one of the ticket tools.')


def _title(args) -> str:
    title = str(args.get('title') or '').strip()
    if not title:
        raise ValueError('Give it a title.')
    return title[:TITLE_MAX]


def _create(turn, args) -> str:
    ctx, _, repos = _where(turn.agent)
    body = str(args.get('body') or '').strip()
    body = f'{body}\n\n— Created by Varic (agent {turn.agent.name})'.strip()
    try:
        out = tracker_agents.file(
            ctx.project, _title(args), body, workspace=ctx.workspace, repo=repos[0] if repos else ''
        )
    except TrackerError as exc:
        raise ValueError(str(exc)) from None
    return f'Created {out["key"]}' + (f': {out["url"]}' if out['url'] else '.')


def names(ws, title: str, key: str, turn_id: int, taken=None) -> dict:
    """The branch and pull request title the workspace's naming gives this pull request;
    `taken(name)` moves the branch to `-2`, `-3`, … past names already in use."""
    token = f'a{turn_id}'
    branch = branch_naming.mint_branch(
        title, token, f'varic/agent-{turn_id}', template=ws.branch_template, issue=key, taken=taken
    )
    pr = branch_naming.render_pr_title(title, token, ws.pr_title_template, issue=key)
    return {'branch': branch, 'pr_title': pr or title}


def _missing(ws, named: dict) -> list:
    if not ws.require_issue_key:
        return []
    rx = re.compile(ws.issue_key_pattern)
    return [p for p in ws.issue_key_required_in if p in named and not rx.search(named[p])]


def _on_github(repo, token):
    """`taken` for GitHub's refs: a branch already there is someone's work."""

    def there(branch: str) -> bool:
        resp = requests.get(
            f'https://api.github.com/repos/{repo}/git/ref/heads/{branch}', timeout=15,
            headers=agents_github._headers(token),
        )  # fmt: skip
        if resp.status_code not in (200, 404):
            raise ValueError(f'GitHub did not say whether {branch} exists ({resp.status_code}).')
        return resp.status_code == 200

    return there


def _open(turn, args) -> str | dict:
    ctx, ws, mine = _where(turn.agent)
    repo = str(args.get('repo') or '').strip() or (mine[0] if len(mine) == 1 else '')
    if repo not in mine:
        raise ValueError(
            f'Give repo, one of yours: {", ".join(mine)}.' if mine else 'You have no repository.'
        )
    key = str(args.get('issue') or '').strip()
    if key:
        key = issue_keys.clean_key(key, 'issue')
    title = _title(args)
    named = names(ws, title, key, turn.id)
    if missing := _missing(ws, named):
        where = ' and '.join(_LABEL[p] for p in missing)
        raise ValueError(
            f'This workspace needs a ticket key matching {ws.issue_key_pattern} in the {where}: '
            'give issue.'
        )
    token = agents_github.token(ctx)
    if not token:
        raise ValueError(agents_github.no_github())
    step = args.get('step')
    if step == 'plan':
        on_github = _on_github(repo, token)
        free = names(
            ws, title, key, turn.id,
            taken=lambda b: branch_claim.taken_in_repo(repo, b) or on_github(b),
        )['branch']  # fmt: skip
        return {'text': '', 'plan': {'repo': repo, 'branch': free}}
    branch = str(args.get('branch') or '')
    if step != 'open' or not re.fullmatch(re.escape(named['branch']) + r'(-\d{1,2})?', branch):
        raise ValueError('Open pull requests with the open_pull_request tool, from your folder.')
    base = str(args.get('base') or '').strip() or _base(ctx, repo, token)
    given = _own_words(str(args.get('body') or ''))
    body = naming_ticket(given, key)
    resp = open_pr(repo, token, title=named['pr_title'], head=branch, base=base, body=body)
    if resp.status_code != 201:
        said = agents_github._json(resp)[:600]
        return f'Pushed {branch}; GitHub did not open the pull request ({resp.status_code}): {said}'
    pr = resp.json().get('html_url') or ''
    from .extension import agent as extension_agent

    extension_agent.pr_opened(turn, pr)
    said = key and trackers.write_back_pr(ctx.workspace, ctx.project, repo, key, pr)
    return f'Opened {pr} from {branch}.' + (f' {said}' if said else '')


_BYLINE = re.compile(
    r'(?:\n|^)[ \t]*(?:(?:\S+[ \t]+)?Generated with \[Claude Code\]\([^)\n]*\)'
    r'|Co-Authored-By:[ \t]*Claude[^\n]*)[ \t]*$',
    re.I,
)


def _own_words(body: str) -> str:
    """A pull request description without the closing lines a coding tool signs itself with."""
    body = body.strip()
    while found := _BYLINE.search(body):
        body = body[: found.start()].rstrip(' \t\n-_*')
    return body


def naming_ticket(body: str, key: str) -> str:
    """The pull request description `body`, saying which ticket it implements. Said once: a body
    that already names the key (often as a link) stays as it is."""
    if not key or re.search(rf'(?<![A-Za-z0-9]){re.escape(key)}(?!\d)', body):
        return body
    return '\n\n'.join(filter(None, [body, f'Implements {key}']))


def open_pr(repo, token, *, title, head, base, body):
    """GitHub's answer to opening the pull request: 201 when it did."""
    return requests.post(
        f'https://api.github.com/repos/{repo}/pulls', timeout=30, headers=agents_github._headers(token),
        json={'title': title, 'head': head, 'base': base, 'body': body},
    )  # fmt: skip


def describe_pr(pr: dict, token, body) -> None:
    """Say again what the open pull request `pr` holds. Best effort: the push already stands."""
    if not pr.get('url') or (pr.get('body') or '') == body:
        return
    try:
        requests.patch(pr['url'], timeout=30, headers=agents_github._headers(token), json={'body': body})  # fmt: skip
    except requests.RequestException as exc:
        log.info('pull request %s keeps its old description: %s', pr.get('html_url'), exc)


def open_pr_of(repo, token, head) -> dict:
    """The open pull request from `repo`'s branch `head`, as GitHub gives it; {} when none."""
    resp = requests.get(
        f'https://api.github.com/repos/{repo}/pulls', timeout=30, headers=agents_github._headers(token),
        params={'head': f'{repo.split("/")[0]}:{head}', 'state': 'open'},
    )  # fmt: skip
    if resp.status_code != 200:
        raise ValueError(f'GitHub did not list the pull requests of {head} ({resp.status_code}).')
    return next(iter(resp.json()), {})


def _base(ctx, repo, token) -> str:
    from . import branch_truth

    if ctx.project is not None and ctx.project.github_repo == repo:
        return branch_truth.of(ctx.project)
    resp = requests.get(
        f'https://api.github.com/repos/{repo}', timeout=30, headers=agents_github._headers(token)
    )
    if resp.status_code != 200:
        raise ValueError(
            f'GitHub did not say {repo}’s default branch ({resp.status_code}): give base.'
        )
    return resp.json()['default_branch']
