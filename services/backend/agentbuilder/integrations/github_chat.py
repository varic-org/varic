"""The connected GitHub account as a READ-ONLY chat source: what AI Chat may look up in the
repositories that account can read.

NOT AN MCP SERVER. It is a built-in `llm_core.sources.Server` whose "session" is this file,
so it sits behind the same three-tool catalog (`sources` / `source_tools` / `source_call`)
as every dialled source, on every chat runtime, and its calls are counted, capped and
reported by the one `SourcesRuntime`. Chat only: a workflow step is never handed it.

READ-ONLY BY CONSTRUCTION. `_READS` is the whole surface: a fixed table of request builders
(`github_chat_requests.py`), each returning path SEGMENTS and query PARAMETERS for one GET. Nothing the model sends is
ever a URL, a path prefix or a method — owner, repo, path and ref are validated segments,
each percent-encoded on its own, and the query travels as `params`. The host is the
client's own `base_url`. There is no POST in this file.

THE TOKEN STAYS IN THE CLIENT. `GitHubClient` (the one PR reviews use) carries it in its
headers; every answer here is built from GitHub's response body, never from the request.

Tests: `agentbuilder/tests/test_github_chat.py` (hermetic: a fake session, no network).
"""

from __future__ import annotations

import base64
import time
from urllib.parse import quote

import requests

from llm_core.sources.mcp_sdk import SourceDown

from .github_chat_requests import (  # noqa: F401 — the caps are read off this module
    CALL_SECONDS,
    COMMITS_CAP,
    DIR_CAP,
    FILE_CHARS,
    FRAGMENT_CHARS,
    ISSUES_PAGE,
    LINE_CHARS,
    LIST_CAP,
    MAX_FILE_BYTES,
    MAX_PAGE,
    REPOS_PER_PAGE,
    RESULT_CHARS,
    SEARCH_CAP,
    _Bad,
    _page,
    _path,
    _q_commits,
    _q_contents,
    _q_file,
    _q_issues,
    _q_pulls,
    _q_readme,
    _q_repositories,
    _q_search,
)
from .github_errors import _gh_message

#: What the person does about a refused account — the one remedy, said the same everywhere.
RECONNECT = 'reconnect GitHub on the Integrations page'

# ── what the model reads ─────────────────────────────────────────────────────


def _clip(text, limit=LINE_CHARS):
    text = ' '.join(str(text or '').split())
    return text if len(text) <= limit else text[: limit - 1] + '…'


def _day(stamp):
    return str(stamp or '')[:10]


def _login(obj):
    return str((obj or {}).get('login') or '?')


def _a_repositories(body, args):
    rows = body if isinstance(body, list) else []
    page = _page(args)
    if not rows:
        return (
            'No repositories on this page.'
            if page > 1
            else 'This GitHub account can read no repositories.'
        )
    noun = 'repository' if len(rows) == 1 else 'repositories'
    head = f'{len(rows)} {noun} this GitHub account can read (page {page}'
    more = len(rows) >= REPOS_PER_PAGE and page < MAX_PAGE
    head += f'; more on page {page + 1}):' if more else '):'
    lines = [
        f'{r.get("full_name")} — default branch {r.get("default_branch") or "?"}, '
        f'{"private" if r.get("private") else "public"}'
        + (f' — {_clip(r.get("description"))}' if r.get('description') else '')
        for r in rows
    ]
    return '\n'.join([head, *lines])


def _a_directory(body, args):
    if isinstance(body, dict):
        return (
            f'{body.get("path")} is a {body.get("type") or "file"}, not a folder — '
            'read it with read_file.'
        )
    rows = body if isinstance(body, list) else []
    where = '/'.join(_path(args)) or '(repository root)'
    lines = [
        f'{e.get("name")}/' if e.get('type') == 'dir' else f'{e.get("name")} ({e.get("size")} B)'
        for e in rows[:DIR_CAP]
    ]
    head = f'{args.get("repo")}:{where} — {len(rows)} entries'
    if len(rows) > DIR_CAP:
        head += f', showing the first {DIR_CAP}'
    return '\n'.join([head + ':', *lines])


def _a_file(body, args):  # noqa: ARG001 — every renderer takes the call's arguments
    if isinstance(body, list):
        return 'That path is a folder — list it with list_directory.'
    kind, path = body.get('type') or 'file', body.get('path') or ''
    if kind != 'file':
        return f'{path} is a {kind}, not a file, and cannot be read here.'
    size = int(body.get('size') or 0)
    if size > MAX_FILE_BYTES:
        return (
            f'{path} is too large to read here ({size} bytes; the limit is '
            f'{MAX_FILE_BYTES}). Use search_code to find the part you need.'
        )
    try:
        raw = base64.b64decode(body.get('content') or '')
        if b'\x00' in raw:
            raise ValueError('binary')
        text = raw.decode('utf-8')
    except ValueError:
        return f'{path} is a binary file ({size} bytes), not text, so it is not shown.'
    if len(text) > FILE_CHARS:
        return (
            f'{path} — showing the first {FILE_CHARS} of {len(text)} characters. The rest '
            f'is NOT below.\n\n{text[:FILE_CHARS]}'
        )
    return f'{path} ({size} bytes):\n\n{text}'


def _a_search(body, args):
    items = (body or {}).get('items') or []
    if not items:
        return (
            f'No code in {args.get("repo")} matches. GitHub code search covers only the '
            'default branch and only repositories it has indexed, so a new, very large or '
            'inactive repository can return nothing: list_directory and read_file read it '
            'directly.'
        )
    total = int((body or {}).get('total_count') or len(items))
    lines = []
    for item in items[:SEARCH_CAP]:
        fragment = next(
            (m.get('fragment') for m in item.get('text_matches') or [] if m.get('fragment')), ''
        )
        lines.append(
            str(item.get('path')) + (f' — {_clip(fragment, FRAGMENT_CHARS)}' if fragment else '')
        )
    shown = min(len(items), SEARCH_CAP)
    return '\n'.join([f'{shown} of {total} matching files in {args.get("repo")}:', *lines])


def _a_commits(body, args):
    rows = body if isinstance(body, list) else []
    if not rows:
        return f'No commits found in {args.get("repo")}.'
    lines = []
    for row in rows[:COMMITS_CAP]:
        commit = row.get('commit') or {}
        author = commit.get('author') or {}
        subject = (commit.get('message') or '').splitlines()[0:1]
        lines.append(
            f'{str(row.get("sha") or "")[:7]} {_day(author.get("date"))} '
            f'{author.get("name") or "?"} — {_clip(subject[0] if subject else "")}'
        )
    return '\n'.join([f'The {len(lines)} most recent commits in {args.get("repo")}:', *lines])


def _numbered(rows, noun, repo, more=False):
    if not rows:
        return f'{repo} has no open {noun}s.'
    lines = [
        f'#{r.get("number")} {_clip(r.get("title"))} — by {_login(r.get("user"))}, '
        f'updated {_day(r.get("updated_at"))}'
        for r in rows[:LIST_CAP]
    ]
    head = f'{len(lines)} open {noun}s in {repo}'
    more = more or len(rows) >= LIST_CAP
    return '\n'.join([head + (' (there are more):' if more else ':'), *lines])


def _a_pulls(body, args):
    return _numbered(body if isinstance(body, list) else [], 'pull request', args.get('repo'))


def _a_issues(body, args):
    page = body if isinstance(body, list) else []
    rows = [r for r in page if 'pull_request' not in r]
    # A full page is not the whole list: what was dropped from it may have hidden issues.
    cut = len(page) >= ISSUES_PAGE
    if cut and not rows:
        return (
            f'The {len(page)} most recently opened items in {args.get("repo")} are all pull '
            'requests; any open issues are older than those and are not listed here.'
        )
    return _numbered(rows, 'issue', args.get('repo'), more=cut)


_REPO_ARG = {'type': 'string', 'description': 'the repository, as owner/name'}
_REF_ARG = {'type': 'string', 'description': 'a branch, tag or commit; default branch if absent'}
_PATH_ARG = {'type': 'string', 'description': 'a path from the repository root, like src/app.py'}


def _spec(name, description, properties, required):
    schema = {'type': 'object', 'properties': properties, 'required': required}
    return {'name': name, 'description': description, 'input_schema': schema}


#: THE WHOLE SURFACE: tool name -> (request builder, answer renderer). Every one is a GET.
_READS = {
    'list_repositories': (_q_repositories, _a_repositories),
    'list_directory': (_q_contents, _a_directory),
    'read_file': (_q_file, _a_file),
    'read_readme': (_q_readme, _a_file),
    'search_code': (_q_search, _a_search),
    'list_commits': (_q_commits, _a_commits),
    'list_pull_requests': (_q_pulls, _a_pulls),
    'list_issues': (_q_issues, _a_issues),
}

TOOLS = [
    _spec(
        'list_repositories',
        f'The repositories this account can read, most recently pushed first, {REPOS_PER_PAGE} '
        'a page (optional `page`). Call this when the person has not named a repository.',
        {'page': {'type': 'integer', 'description': 'page number, from 1'}},
        [],
    ),
    _spec(
        'list_directory',
        'The files and folders at one path of a repository (the root when `path` is absent).',
        {'repo': _REPO_ARG, 'path': _PATH_ARG, 'ref': _REF_ARG},
        ['repo'],
    ),
    _spec(
        'read_file',
        f'One text file of a repository, up to {FILE_CHARS} characters.',
        {'repo': _REPO_ARG, 'path': _PATH_ARG, 'ref': _REF_ARG},
        ['repo', 'path'],
    ),
    _spec(
        'read_readme',
        "A repository's README — the fastest answer to what a repository is for.",
        {'repo': _REPO_ARG, 'ref': _REF_ARG},
        ['repo'],
    ),
    _spec(
        'search_code',
        'Search the code of ONE repository (default branch) for words or a symbol.',
        {'repo': _REPO_ARG, 'query': {'type': 'string', 'description': 'what to look for'}},
        ['repo', 'query'],
    ),
    _spec(
        'list_commits',
        f'The {COMMITS_CAP} most recent commits of a repository, optionally of one path or ref.',
        {'repo': _REPO_ARG, 'ref': _REF_ARG, 'path': _PATH_ARG},
        ['repo'],
    ),
    _spec(
        'list_pull_requests',
        'The open pull requests of a repository: number, title, author.',
        {'repo': _REPO_ARG},
        ['repo'],
    ),
    _spec(
        'list_issues',
        'The open issues of a repository: number, title, author.',
        {'repo': _REPO_ARG},
        ['repo'],
    ),
]

#: The source's one line in the catalog's `sources()` answer.
DESCRIPTION = (
    'the connected GitHub account, read-only: its repositories, their files, code search, '
    'commits, open pull requests and issues'
)


def brief(name) -> str:
    """What the model is TOLD when this source is on — `facts.brief`'s GitHub line."""
    return (
        f'GITHUB: a connected GitHub account is available as the source `{name}`, read-only. '
        'It reads the repositories that account can see: the person may name one as '
        'owner/name, and when they have not, list the repositories and ask which they mean '
        'rather than saying no repository is attached.'
    )


class GithubReads:
    """The built-in source's session: `call(tool, args, timeout)` and `close()`, the two
    things `SourcesRuntime` asks of one. `client` is a `GitHubClient`, token inside."""

    instructions = DESCRIPTION

    def __init__(self, client):
        self.client = client

    def call(self, tool, args, timeout):
        """`(text, is_error)`. Raises only `SourceDown` — the account itself was refused,
        which drops the source with that reason; everything else is a sentence."""
        build, render = _READS[tool]
        args = args if isinstance(args, dict) else {}
        try:
            segments, params, accept = build(args)
        except _Bad as exc:
            return str(exc), True
        began = time.monotonic()
        try:
            resp = self._get(segments, params, accept, timeout)
        except requests.RequestException as exc:
            return f'GitHub did not answer ({type(exc).__name__}). Try once more.', True
        if resp.status_code != 200:
            left = min(timeout or CALL_SECONDS, CALL_SECONDS) - (time.monotonic() - began)
            return self._refusal(resp, tool, args, left), True
        try:
            body = resp.json()
        except ValueError:
            return 'GitHub answered with something that is not JSON.', True
        text = render(body, args)
        if len(text) > RESULT_CHARS:
            text = text[:RESULT_CHARS] + '\n… (cut here: the answer was longer)'
        return text, False

    def close(self):
        self.client.session.close()

    def _get(self, segments, params, accept, timeout):
        """THE ONE REQUEST THIS FILE MAKES. Each segment is encoded on its own, so no
        argument can add a path separator, a query or a host."""
        client = self.client
        url = client.base_url + '/' + '/'.join(quote(str(s), safe='') for s in segments)
        headers = client._headers(accept) if accept else client._headers()
        seconds = min(timeout or CALL_SECONDS, CALL_SECONDS)
        return client.session.get(url, headers=headers, params=params, timeout=seconds)

    def _refusal(self, resp, tool, args, left=CALL_SECONDS):
        status = resp.status_code
        headers = getattr(resp, 'headers', None) or {}
        if status == 401:
            raise SourceDown(f'refused the connected account (401): {RECONNECT}')
        limited = (
            status == 429
            or str(headers.get('X-RateLimit-Remaining', '')) == '0'
            or headers.get('Retry-After')
            or 'rate limit' in (getattr(resp, 'text', '') or '').lower()
        )
        if status in (403, 429) and limited:
            return f'GitHub is rate-limiting this account{_resets(headers)}. Ask again then.'
        if status == 403 and tool == 'list_repositories':
            raise SourceDown(
                f'refused to list repositories (403): the connected account lacks the '
                f'access for it — {RECONNECT} with repository access'
            )
        repo = str(args.get('repo') or 'that repository')
        if status == 403:
            return (
                f'GitHub refused access to {repo} (403): the connected account is not '
                f'allowed to read it. To change that, {RECONNECT}.'
            )
        if status == 404:
            return self._not_found(tool, args, repo, left)
        if status == 422 and tool == 'search_code':
            return (
                f'GitHub could not search {repo}: {_gh_message(resp) or "it refused the query"}. '
                'A repository it has not indexed cannot be searched — read it with '
                'list_directory and read_file instead.'
            )
        return f'GitHub returned {status}: {_gh_message(resp) or "no reason given"}.'

    def _not_found(self, tool, args, repo, left):
        """Which of a 404's two causes it is: the path, or the repository (`github_repo`).
        Asked in what is `left` of the call's one wait, and not at all with none left."""
        pathed = tool in ('list_directory', 'read_file', 'read_readme', 'list_commits')
        if pathed and left > 0 and self.client._repo_is_visible(repo, timeout=left):
            what = 'a README' if tool == 'read_readme' else repr(str(args.get('path') or ''))
            return (
                f'{repo} is readable, but it has no {what} at that ref (404). List the '
                'folder with list_directory rather than guessing another path.'
            )
        return (
            f'GitHub cannot see {repo} (404): it does not exist, or the connected account '
            'cannot read it. list_repositories shows the ones it can.'
        )


def _resets(headers):
    after = str(headers.get('Retry-After') or '').strip()
    if after.isdecimal():
        return f'; it lifts in about {max(int(after) // 60, 1)} min'
    reset = str(headers.get('X-RateLimit-Reset') or '').strip()
    if reset.isdecimal():
        minutes = max((int(reset) - int(time.time())) // 60 + 1, 1)
        return f'; the limit resets in about {minutes} min'
    return ''


def server(client, name, reads=None):
    """The `llm_core.sources.Server` a chat turn's runtime is built with. `reads`: another
    session with `GithubReads`' two methods, in place of one made from `client`
    (`devtools/team_github.py`: the team's account, read through its Varic server)."""
    from llm_core.sources import Server

    return Server(name, reads or GithubReads(client), TOOLS, description=DESCRIPTION)
