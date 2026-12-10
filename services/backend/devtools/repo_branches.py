"""A repo's branch names from GitHub, for anything that wants to offer a picker.

A LEAF: it imports nothing from this package but `slugs`, itself a leaf, so both callers
reach it with no cycle — `api_projects.list_project_branches` (the create-stream picker)
and `api_extension_branches` (the extension panel's branch chooser). Both call it as
`repo_branches.fetch(...)`; binding it by value (`from .repo_branches import fetch`) is the
split trap this codebase has already paid for, where the patch lands here and the caller
never sees it.

Lifted out of `api_projects._remote_branches`, whose return was `list | None` — a shape
that answers "GitHub would not talk to us" and "this repo has no branches" with the same
value. That collapse costs the streams picker nothing (it falls back to the default branch
either way) and is not survivable for the extension panel, which has to tell the designer
WHICH of the two happened: one is fixed by connecting GitHub, the other by waiting a
minute. Hence `BranchFetch`, which says how the answer ended as well as what it is.

TWO QUESTIONS, TWO PROTOCOLS. No query means REST `/branches`: the repo's first
`MAX_BRANCHES`, cached. A query means GraphQL `refs(query:)`, a CASE-INSENSITIVE SUBSTRING
search over every branch in the repo that also returns the EXACT number of matches.

That replaced REST `git/matching-refs/heads/{q}`, which could only match a PREFIX, took `q`
in a URL path segment, and 404'd instead of answering "nothing matched". Four mechanisms
existed only to survive it and are deleted rather than ported: `quote()`ing `q` into a path,
a character reject list, an ask-wide/answer-narrow re-filter around a stripped trailing
slash, and the rule that a 404 on page 1 meant empty. What replaces all four is one line —
`q` is a GraphQL VARIABLE, never part of the query document.
"""

import time
from typing import NamedTuple

import requests

from .credresolve import github_token_for
from .slugs import repo_path

PER_PAGE = 100
MAX_PAGES = 3
MAX_BRANCHES = PER_PAGE * MAX_PAGES  # plenty for a picker; a bigger repo gets searched

_GRAPHQL = 'https://api.github.com/graphql'

# `q` IS A VARIABLE, AND THAT IS THE ENTIRE SECURITY POSTURE OF THIS FILE. The document
# below is a constant; what the designer typed travels beside it in `variables`, where
# GitHub's parser reads it as JSON data and never as query syntax. A document assembled by
# concatenation (`f'...query:"{q}"...'`) is injectable, and compensating for that is what
# v1's quoting and reject-list machinery was for. One rule replaces all of it: do not
# interpolate. There is nothing left to escape, so there is nothing left to escape wrongly.
#
# `refPrefix` scopes the search to branches, so `nodes[].name` is ALREADY the bare branch
# name — no `refs/heads/` to strip, unlike the REST endpoint this replaced. `totalCount`
# counts the matches over the WHOLE repo rather than the page, which is what lets a caller
# say "showing 100 of 4,312" instead of guessing — and guessing is what produced the bug
# this feature exists to fix, a picker announcing "this repo has 300" about a repo with
# five thousand branches. One query costs 1 point of GraphQL's own 5,000/hour budget,
# which REST's does not share.
_SEARCH = """
query($owner: String!, $name: String!, $q: String!, $n: Int!) {
  repository(owner: $owner, name: $name) {
    refs(refPrefix: "refs/heads/", query: $q, first: $n) {
      totalCount
      nodes { name }
    }
  }
}
"""

# Why we have no list. Callers turn these into their own status codes, so they are named
# rather than boolean: "connect GitHub to this project" and "GitHub did not answer" are
# different sentences with different remedies, and a caller that could only see `None`
# would have to guess which one to show.
# No credential RESOLVES for the project, or it has no repo. A stored secret that will
# not decrypt lands here too, and used to land in UNREACHABLE: the resolver treats a
# secret nobody can read as one the project does not have, uniformly, so that the claim
# gate fails honestly instead of 500-ing (R127). One answer beats a per-picker one.
NOT_CONNECTED = 'not_connected'
UNREACHABLE = 'unreachable'  # GitHub refused, or timed out

_CACHE_TTL = 300
_repo_branch_cache: dict = {}


class BranchFetch(NamedTuple):
    """`complete` is FALSE for any prefix of the truth, not only for a cap hit: pages 2 and
    3 failing after page 1 landed also leaves a short list, and a picker that presented it
    as the whole repo would be lying in exactly the way `complete` exists to prevent.

    `total` is EXACT, and search-only: GraphQL's `totalCount` over the whole repo. It stays
    0 on the unfiltered path, which counts nothing — a REST list cannot know how many
    branches it did not fetch, and 0 there is not a claim that there are none. Defaulted, so
    the existing positional construction sites are untouched.
    """

    names: list[str]
    complete: bool
    reason: str | None  # None ⇒ we reached GitHub and `names` is what it said
    total: int = 0


def fetch(project, refresh: bool = False, *, query: str = '') -> BranchFetch:
    """Best-effort branch names via GitHub, using the project's own token.

    Cached 5 minutes; `refresh=True` bypasses the read (the analog of a `git fetch` — what a
    human opening a picker means). Only a fetch that actually reached GitHub is cached, so a
    hiccup is not remembered for five minutes.

    A non-empty `query` asks a different question over a different protocol — the branches
    whose name CONTAINS it, anywhere in the repo, rather than the repo's first
    `MAX_BRANCHES` — and takes no part in the cache at all, neither read nor written.
    `_search` says why. Keyword-only and defaulted, so the two existing positional call
    sites are untouched.
    """
    token = github_token_for(project)
    if token is None or not project.github_repo:
        return BranchFetch([], True, NOT_CONNECTED)
    if query:
        return _search(project, token, query)
    hit = _repo_branch_cache.get(project.id)
    if not refresh and hit and (time.time() - hit[0]) < _CACHE_TTL:
        return hit[1]

    repo = repo_path(project.github_repo)
    names: list[str] = []
    try:
        for page in range(1, MAX_PAGES + 1):
            resp = requests.get(
                f'https://api.github.com/repos/{repo}/branches?per_page={PER_PAGE}&page={page}',
                headers={
                    'Authorization': f'Bearer {token}',
                    'Accept': 'application/vnd.github+json',
                },
                timeout=10,
            )
            if resp.status_code != 200:
                return _partial(names)
            batch = [b['name'] for b in resp.json() if b.get('name')]
            names.extend(batch)
            if len(batch) < PER_PAGE:
                result = BranchFetch(names, True, None)
                _repo_branch_cache[project.id] = (time.time(), result)
                return result
    except Exception:
        # Everything from a DNS failure to a malformed page of JSON. All of it is "we could
        # not ask", none of it is the designer's to fix, and none of it may reach them as a
        # stack trace.
        return _partial(names)
    # Fell out of the loop ⇒ MAX_PAGES full pages. There may be more branches; say so.
    result = BranchFetch(names, False, None)
    _repo_branch_cache[project.id] = (time.time(), result)
    return result


def _partial(names: list[str]) -> BranchFetch:
    """A fetch that broke. With rows already in hand it is an incomplete LIST; with none it
    is a failure to ask at all, and the two are not the same answer."""
    return BranchFetch(names, False, None if names else UNREACHABLE)


def _search(project, token, q: str) -> BranchFetch:
    """The branches whose name CONTAINS `q`, asked of GitHub's GraphQL `refs(query:)`.

    ONE REQUEST, NO PAGING, because `totalCount` makes paging pointless. The honest answer
    to a query with four thousand matches is the first hundred plus the true count; three
    round trips to put 300 rows in a picker nobody scrolls buys nothing the count does not
    already say.

    UNCACHED IN BOTH DIRECTIONS, which is a decision and not an oversight.
    `_repo_branch_cache` is keyed on `project.id` ALONE, and its other reader
    (`api_projects.list_project_branches`) asks "what are this repo's branches" — so a
    search result written there is served as the whole repo for five minutes, and an
    unfiltered hit would be served back as a search result. Re-keying it on
    `(project.id, q)` is worse rather than better: a process-lifetime dict keyed on what
    someone is typing has no bound.

    `q` GOES OUT UNTOUCHED — no quoting, no normalising, no reject list. See `_SEARCH`. A
    space, a `*`, a lone `.` or a leading `-` is now simply a search that matches nothing,
    answered by GitHub instead of refused by us; naming belongs to the user, and a claim
    about which bytes could be in their branch names was never ours to make.
    """
    owner, _, name = repo_path(project.github_repo).partition('/')
    try:
        resp = requests.post(
            _GRAPHQL,
            json={
                'query': _SEARCH,
                'variables': {'owner': owner, 'name': name, 'q': q, 'n': PER_PAGE},
            },
            headers={
                'Authorization': f'Bearer {token}',
                'Accept': 'application/vnd.github+json',
            },
            timeout=10,
        )
        refs = _refs(resp)
        if refs is None:
            return _partial([])
        names = [r['name'] for r in refs['nodes'] if r.get('name')]
        total = refs['totalCount']
    except Exception:
        # A DNS failure, or a 200 whose body is not the shape this query asked for. All of
        # it is "we could not ask", and none of it may reach a designer as a stack trace.
        return _partial([])
    # `complete` is about the MATCHES: `first` capped the page, `totalCount` did not.
    return BranchFetch(names, len(names) >= total, None, total)


def _refs(resp) -> dict | None:
    """GraphQL's `refs` object, or None for every way a reply can fail to be one.

    A 200 IS NOT SUCCESS, and this function exists so that fact has one home. GraphQL
    reports a malformed query, a rate limit or a missing scope as an `errors` array beside
    HTTP 200, and a repository it will not name as `repository: null` — which is what a
    wrong owner, a renamed repo or a revoked token all produce.

    NONE OF THOSE IS AN EMPTY ANSWER. `totalCount: 0` is the empty answer, and it arrives
    through the normal exit below. Reading `repository: null` as "no branch matches" would
    tell a designer a fact about their repository that nothing here learned — the same lie
    the old REST endpoint's 404 told, in a new costume, and the exact "we could not ask"
    versus "there is nothing to show" collapse this module's header says it exists to
    prevent. So every failure here becomes `UNREACHABLE`, and `errors` is checked BEFORE
    `data`: a partial `data` beside an error is not an answer a picker may present as one.
    """
    if resp.status_code != 200:
        return None
    body = resp.json()
    if body.get('errors'):
        return None
    return ((body.get('data') or {}).get('repository') or {}).get('refs')


def default_of(project) -> str | None:
    """The repository's own default branch, as GitHub says it (`GET /repos/{repo}`), or None
    when it cannot be asked or will not answer. Never a guess: None is "unknown", and a
    caller must not turn it into `main`."""
    token = github_token_for(project)
    if token is None or not project.github_repo:
        return None
    try:
        resp = requests.get(
            f'https://api.github.com/repos/{repo_path(project.github_repo)}',
            headers={'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json'},
            timeout=10,
        )
        if resp.status_code != 200:
            return None
        name = resp.json().get('default_branch')
    except Exception:
        return None
    return name.strip()[:200] if isinstance(name, str) and name.strip() else None
