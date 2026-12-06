"""The requests the GitHub chat source may make, and nothing else (`github_chat.py`).

THE ALLOW-LIST. One builder per read, each returning `(segments, params, accept)` for ONE
GET: path SEGMENTS that are percent-encoded one by one, and query PARAMETERS that travel as
`params`. Owner, repo, path and ref are validated here, so nothing the model sends is ever
a URL, a path prefix, a query string or a method. The caps every answer is held to are
named here too, beside the page sizes that enforce them at GitHub.

A leaf: it imports nothing from the family.
"""

from __future__ import annotations

import re

#: Repositories per `list_repositories` page, and the last page that may be asked for.
REPOS_PER_PAGE = 50
MAX_PAGE = 10
#: Entries one `list_directory` answer shows.
DIR_CAP = 200
#: A file larger than this is not read at all; a smaller one shows this many characters.
MAX_FILE_BYTES = 200_000
FILE_CHARS = 20_000
#: Matches one `search_code` answer shows, and the characters of each match's excerpt.
SEARCH_CAP = 20
FRAGMENT_CHARS = 200
#: Commits one `list_commits` answer shows; pull requests or issues one listing shows.
COMMITS_CAP = 20
LIST_CAP = 30
#: Rows the one `list_issues` request asks for: issues and pull requests together.
ISSUES_PAGE = 100
#: One line's free text (a description, a title, a commit subject).
LINE_CHARS = 120
#: No answer is longer than this, whatever GitHub returned.
RESULT_CHARS = 24_000
#: Seconds one call waits, at most.
CALL_SECONDS = 20

_TEXT_MATCH = 'application/vnd.github.text-match+json'
_OWNER = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})')
_NAME = re.compile(r'[A-Za-z0-9._-]{1,100}')
_REF = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,199}')
_CONTROL = re.compile(r'[\x00-\x1f\x7f\\]')
_QUALIFIER = re.compile(r'(?i)(?:^|\s)-?(?:repo|org|user|owner):')


class _Bad(ValueError):
    """An argument that names no request: the sentence the model reads instead."""


def _repo(args):
    raw = str(args.get('repo') or '').strip()
    owner, _, name = raw.partition('/')
    if not (_OWNER.fullmatch(owner) and _NAME.fullmatch(name)) or name in ('.', '..'):
        raise _Bad(
            f'{raw or "(no repo)"} is not a repository name — write it as owner/name, '
            'for example octocat/hello-world. list_repositories shows the ones available.'
        )
    return owner, name


def _path(args, required=False):
    raw = str(args.get('path') or '').strip()
    if not raw:
        if required:
            raise _Bad('No path given — send the file path inside the repository in `path`.')
        return []
    parts = raw.rstrip('/').split('/')
    if (
        raw.startswith('/')
        or '://' in raw
        or _CONTROL.search(raw)
        or len(raw) > 1000
        or any(part in ('', '.', '..') for part in parts)
    ):
        raise _Bad(
            f'{raw[:80]!r} is not a path inside a repository — give it relative to the '
            'repository root, like src/app.py, with no leading slash and no `..`.'
        )
    return parts


def _ref(args):
    raw = str(args.get('ref') or '').strip()
    if not raw:
        return ''
    if not _REF.fullmatch(raw) or '..' in raw or '//' in raw:
        raise _Bad(f'{raw[:80]!r} is not a branch, tag or commit name.')
    return raw


def _page(args):
    try:
        page = int(args.get('page') or 1)
    except (TypeError, ValueError, OverflowError):
        page = 1
    return min(max(page, 1), MAX_PAGE)


# ── the allow-list: one builder per read, each `(segments, params, accept)` ──


def _q_repositories(args):
    params = {'per_page': REPOS_PER_PAGE, 'page': _page(args), 'sort': 'pushed'}
    return ['user', 'repos'], params, None


def _q_contents(args, required=False):
    ref = _ref(args)
    path = _path(args, required)
    return ['repos', *_repo(args), 'contents', *path], ({'ref': ref} if ref else {}), None


def _q_file(args):
    return _q_contents(args, required=True)


def _q_readme(args):
    ref = _ref(args)
    return ['repos', *_repo(args), 'readme'], ({'ref': ref} if ref else {}), None


def _q_search(args):
    owner, name = _repo(args)
    query = ' '.join(str(args.get('query') or '').split())
    if not query or _CONTROL.search(query) or len(query) > 200:
        raise _Bad('No search text given — send the words or symbol to look for in `query`.')
    if _QUALIFIER.search(query):
        raise _Bad(
            'Leave repo:, org: and user: out of `query` — the repository is named in `repo`, '
            'and one search covers one repository.'
        )
    params = {'q': f'{query} repo:{owner}/{name}', 'per_page': SEARCH_CAP}
    return ['search', 'code'], params, _TEXT_MATCH


def _q_commits(args):
    params = {'per_page': COMMITS_CAP}
    ref, path = _ref(args), _path(args)
    if ref:
        params['sha'] = ref
    if path:
        params['path'] = '/'.join(path)
    return ['repos', *_repo(args), 'commits'], params, None


def _q_pulls(args):
    return ['repos', *_repo(args), 'pulls'], {'state': 'open', 'per_page': LIST_CAP}, None


def _q_issues(args):
    # GitHub's issues list carries pull requests too; a full page is asked for so that the
    # ones left after they are dropped still fill the answer.
    return ['repos', *_repo(args), 'issues'], {'state': 'open', 'per_page': ISSUES_PAGE}, None
