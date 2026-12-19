from __future__ import annotations

import json
import logging
import re
import subprocess
from urllib.parse import unquote

import requests

from . import local_box

log = logging.getLogger('varic.devtools')
# A child of the app's server on Windows hangs on an inherited stdin or a console window.
QUIET = {'capture_output': True, 'text': True, 'timeout': 10, 'stdin': subprocess.DEVNULL,
         'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0)}  # fmt: skip
CAP = 12000
METHODS = ('GET', 'POST', 'PATCH', 'PUT', 'DELETE')


#: An agent's repos: owner/name, as GitHub spells them.
REPO = re.compile(r'[\w-][\w.-]*/(?!\.{1,2}$)[\w.-]+')
MAX_REPOS = 20


def token(ctx) -> str:
    """The GitHub token work in `ctx` acts with: its project's, else its workspace's -- the
    team's on the Varic server, the person's own ("just me") on this computer's, for the
    hosted workspace the work is for. Nothing else: a workspace with no GitHub connected has
    none (no `gh` login stands in). A team GitHub never reaches this computer: the team pass
    carries model keys only."""
    from .credresolve import github_token_for

    return github_token_for(ctx.project, workspace=ctx.workspace) or ''


def repo(project) -> str:
    """owner/name: the project's, else (on this computer) its folder's GitHub remote, else ''."""
    if (project.github_repo or '').count('/') == 1:
        return project.github_repo
    folder = local_box.repo_path(project) if local_box.runs_here(project) else ''
    if not folder:
        return ''
    try:
        url = subprocess.run(
            ['git', '-C', folder, 'remote', 'get-url', 'origin'], **QUIET
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        log.info('no git remote for %s: %s', folder, exc)
        return ''
    found = re.search(r'github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$', url)
    return found.group(1) if found else ''


def repos(agent) -> list[str]:
    """The repos `agent` works on: its own, else its project's."""
    if agent.repos:
        return list(agent.repos)
    found = repo(agent.project) if agent.project_id is not None else ''
    return [found] if found else []


def team_meant_for(agent, names) -> bool:
    """Whether a job check of `agent` may hold its GitHub for `names`. On this computer that
    GitHub is the person's own. On the Varic server it is the team's, and the check is
    member-written shell that reaches whatever the token reaches, so only when every repo it
    names is one of its workspace's projects'."""
    if local_box.on_this_computer():
        return True
    ours = _project_repos(agent.workspace_id)
    return all(n.lower() in ours for n in names)


def _project_repos(workspace_id) -> set[str]:
    from .models import Project

    ours = Project.objects.filter(workspace_id=workspace_id, deleted_at__isnull=True)
    return {r.lower() for r in ours.values_list('github_repo', flat=True) if r}


def check_repos(value) -> list[str]:
    if (
        not isinstance(value, list)
        or len(value) > MAX_REPOS
        or not all(isinstance(r, str) and REPO.fullmatch(r) for r in value)
    ):
        raise ValueError(f'Repos are up to {MAX_REPOS} GitHub repositories, each owner/name.')
    return list(dict.fromkeys(value))


def available(ctx, names) -> bool:
    return bool(names) and bool(token(ctx))


def no_github() -> str:
    from django.conf import settings

    return ('Connect GitHub for this workspace first.' if settings.PERSONAL_LOGINS_STORE
            else "Connect your team's GitHub in Integrations first.")  # fmt: skip


def listed(ctx) -> dict:
    """What the agent's GitHub reaches, for its repo picker: {connected, repos}. `clones`: the
    agent gets a copy of it to work in (`team_meant_for`), not only GitHub's API."""
    key = token(ctx)
    if not key:
        return {'connected': False, 'repos': []}
    try:
        resp = requests.get('https://api.github.com/user/repos', timeout=30, headers=_headers(key),
                            params={'per_page': 100, 'sort': 'pushed'})  # fmt: skip
    except requests.RequestException as exc:
        raise ValueError('Could not reach GitHub to list the repositories. Try again.') from exc
    if resp.status_code != 200:
        raise ValueError(f'GitHub did not list the repositories ({resp.status_code}).')
    ours = None if local_box.on_this_computer() else _project_repos(ctx.workspace.id)
    rows = [{'full_name': r['full_name'], 'private': bool(r.get('private')),
             'clones': ours is None or r['full_name'].lower() in ours} for r in resp.json()]  # fmt: skip
    return {'connected': True, 'repos': rows}


def tool(turn, name, args) -> str:
    """One GitHub API call for one of `turn`'s agent's repos. -> what the model reads."""
    from . import execution

    method = str(args.get('method') or 'GET').upper()
    if name != 'github' or method not in METHODS:
        raise ValueError('Use the github tool with GET, POST, PATCH, PUT or DELETE.')
    agent = turn.agent
    mine = repos(agent)
    where = str(args.get('repo') or '').strip() or (mine[0] if len(mine) == 1 else '')
    if where not in mine:
        raise ValueError(f'Give repo, one of yours: {", ".join(mine)}.' if mine
                         else 'You have no GitHub repository. Ask the person to choose one.')  # fmt: skip
    path = str(args.get('path') or '').strip()
    return call(execution.of_agent(agent), where, method, path, args.get('body'))


def call(ctx, where, method, path, body=None) -> str:
    """One call to repository `where` with `ctx`'s GitHub (the tool's, and a job's check)."""
    plain = path
    while (decoded := unquote(plain)) != plain:  # %2e%2e is a .. once sent
        plain = decoded
    if not path.startswith('/') or '..' in plain or '://' in plain or '\\' in plain:
        raise ValueError(
            'Give path relative to the repository, starting with /, e.g. /pulls?state=open.'
        )
    key = token(ctx)
    if not key or not REPO.fullmatch(where or ''):
        raise ValueError(f'This agent has no GitHub access. {no_github()}')
    resp = requests.request(
        method, f'https://api.github.com/repos/{where}{path}', timeout=30, headers=_headers(key),
        json=body if method != 'GET' else None,
    )  # fmt: skip
    text = resp.text if resp.headers.get('content-type', '').startswith('text/') else _json(resp)
    said = f'{resp.status_code} {resp.reason}\n{text}'
    said = said if len(said) <= CAP else said[:CAP] + '\n… (cut; ask for less, e.g. per_page=10)'
    return said + _more(resp)


def _headers(key) -> dict:
    return {'Authorization': f'Bearer {key}', 'Accept': 'application/vnd.github+json',
            'X-GitHub-Api-Version': '2022-11-28'}  # fmt: skip


def _more(resp) -> str:
    """GitHub lists 30 a page, oldest first for some (reviews, comments): the newest may be on the
    last page, so say there are more and where."""
    links = getattr(resp, 'links', None) or {}
    if not isinstance(links, dict) or 'next' not in links:
        return ''
    page = lambda rel: re.search(r'[?&]page=(\d+)', links.get(rel, {}).get('url', ''))
    nxt, last = page('next'), page('last')
    return (f'\n(More results on later pages: add page={nxt[1] if nxt else "?"}'
            f'{f"; the last page is {last[1]}" if last else ""}. Some lists, like reviews and '
            'comments, are oldest first, so the newest are on the last page.)')  # fmt: skip


def _json(resp) -> str:
    try:
        return json.dumps(_slim(resp.json()), separators=(',', ':'), ensure_ascii=False)
    except ValueError:
        return resp.text


def _slim(value, listed=False):
    if isinstance(value, list):
        return [_slim(v, True) for v in value]
    if isinstance(value, str) and listed and len(value) > 300:
        return value[:300] + '…'
    if not isinstance(value, dict):
        return value
    if set(value) >= {'login', 'id', 'type'}:
        return value['login']
    if 'full_name' in value and 'owner' in value:
        return value['full_name']
    return {k: _slim(v, listed) for k, v in value.items()
            if v not in (None, [], {}) and k != 'url' and not k.endswith(('_url', '_links', 'node_id'))
            or k == 'html_url'}  # fmt: skip
