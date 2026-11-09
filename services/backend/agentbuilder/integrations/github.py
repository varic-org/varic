"""GitHub connector (M2).

The first connector with real I/O — and the proof that adding a system is "one
manifest + its read/write code, nothing else changes." It declares:

  trigger  pr.opened
  sources  pr.diff (the changeset), repo (read a file)
  action   post_comment (reversible)

…and implements the GitHub API calls behind them via a thin, mockable client.

Execution locus (settled in M3/M4): reads happen wherever the review runs; the
`post_comment` action is executed by the platform only after a human approves a
Proposal — the agent never holds mutate creds. This module is import-safe and
makes no network call until a method is invoked.

Auth: a Personal Access Token for v1 (simplest). A GitHub App is the multi-user
upgrade later. The token is injected into GitHubClient — this module never reads
it from the environment itself, so it stays trivially testable.
"""

from __future__ import annotations

from functools import partial

import requests

from .base import Action, BlastRadius, IntegrationManifest, Source, Trigger

# Re-exported: ~20 call sites across both planes import these FROM HERE, and the split
# that moved them is not a reason for any of them to change address.
from .github_errors import (  # noqa: F401
    GitHubAccessError,
    GitHubError,
    GitHubMergeConflict,
    GitHubNotSent,
    _gh_message,
    _raise_status,
)
from .github_repo import _RepoReads
from .registry import REGISTRY

GITHUB_API = 'https://api.github.com'
DIFF_ACCEPT = 'application/vnd.github.v3.diff'
JSON_ACCEPT = 'application/vnd.github+json'
API_VERSION = '2022-11-28'

# The files API pages at 100 and GitHub stops serving a PR's files at 3000, so 30 full
# pages IS the real ceiling. Bounded rather than `while True`: one API change should not
# be able to turn a large PR into an endless loop.
FILES_PER_PAGE = 100
FILES_MAX_PAGES = 30

MANIFEST = IntegrationManifest(
    id='github',
    name='GitHub',
    triggers=(Trigger(id='pr.opened', label='Pull request opened'),),
    sources=(
        Source(id='pr.diff', label='Pull request diff'),
        Source(id='pr.comments', label='Pull request review comments'),
        Source(id='repo', label='Repository file (read)'),
        Source(id='repo.tree', label='Repository file listing (read)'),
    ),
    actions=(
        Action(id='post_comment', label='Post PR comment', blast_radius=BlastRadius.REVERSIBLE),
        Action(id='post_review', label='Post PR review', blast_radius=BlastRadius.REVERSIBLE),
        Action(id='land_fix', label='Land fix on PR branch', blast_radius=BlastRadius.DESTRUCTIVE),
        Action(
            id='reply_comment', label='Reply to review comment', blast_radius=BlastRadius.REVERSIBLE
        ),
    ),
)

#: Rides every reply this product posts, unseen on GitHub. A later run tells its own reply
#: from a person's by this and not by the author: a project acting as its owner's account
#: posts under the same login that person reviews with.
REPLY_MARK = '<!-- varic:reply -->'
#: How the reply to an addressed comment opens. Replies posted before the mark existed are
#: known by it.
ADDRESSED = 'Addressed in the latest commits on this PR'

REVIEW_EVENTS = ('COMMENT', 'APPROVE', 'REQUEST_CHANGES')

REGISTRY.register(MANIFEST)


def _file_block(f: dict) -> str:
    """One files-API entry rendered as a unified-diff block.

    The `diff --git a/<old> b/<new>` header is not decoration: `split_diff_by_file` keys on
    exactly that line, so an assembled diff is indistinguishable from a generated one to
    every downstream consumer, and the `@@` line numbers in GitHub's `patch` survive intact
    for inline comments.

    A file GitHub returns WITHOUT a `patch` (binary, or individually too large) keeps its
    header and gains a one-line note instead of vanishing. A review that silently skipped
    files would be worse than one that names what it could not read.
    """
    new = f.get('filename') or ''
    old = f.get('previous_filename') or new
    status = f.get('status') or ''
    head = f'diff --git a/{old} b/{new}\n'
    patch = f.get('patch')
    if not patch:
        return (
            f'{head}--- a/{old}\n+++ b/{new}\n'
            f'(no patch from GitHub for this {status or "changed"} file — '
            f'{f.get("changes", 0)} changes; binary or too large to patch)\n'
        )
    src = '/dev/null' if status == 'added' else f'a/{old}'
    dst = '/dev/null' if status == 'removed' else f'b/{new}'
    body = patch if patch.endswith('\n') else f'{patch}\n'
    return f'{head}--- {src}\n+++ {dst}\n{body}'


class GitHubClient(_RepoReads):
    """Thin wrapper over the GitHub REST API.

    Testable by construction: pass a fake `session` exposing `.get(url, headers=)`
    and `.post(url, headers=, json=)` to exercise every path with no network and
    no token. Production passes a real requests.Session and a PAT.
    """

    def __init__(self, token: str, *, base_url: str = GITHUB_API, session=None, timeout: int = 30):
        self.token = token
        self.base_url = base_url.rstrip('/')
        self.session = session or requests.Session()
        self.timeout = timeout

    def _headers(self, accept: str = JSON_ACCEPT) -> dict:
        return {
            'Authorization': f'Bearer {self.token}',
            'Accept': accept,
            'X-GitHub-Api-Version': API_VERSION,
        }

    def get_pr_diff(self, repo: str, number: int) -> str:
        """Return the unified diff for a PR. `repo` is 'owner/name'.

        A PR past GitHub's 300-file cap gets its diff ASSEMBLED from the files API instead
        of failing. `.diff` is GitHub GENERATING the patch server-side, and it refuses over
        300 files with a 406 — that cap is GitHub's, not ours, so the fix is to stop
        depending on that endpoint rather than to raise a limit of our own. The fallback is
        GitHub's own documented advice and returns the same unified-diff text, so
        `split_diff_by_file` and every downstream consumer are unaffected.

        The ceiling moves 300 → 3000 (the files API's own limit), NOT to infinity. Past
        that only a local clone can answer, and `_diff_from_files` says so rather than
        returning a diff that is quietly missing files.
        """
        url = f'{self.base_url}/repos/{repo}/pulls/{number}'
        resp = self.session.get(url, headers=self._headers(DIFF_ACCEPT), timeout=self.timeout)
        if resp.status_code == 406:
            return self._diff_from_files(repo, number)
        if resp.status_code != 200:
            _raise_status(f'get_pr_diff {repo}#{number}', resp, target=repo)
        return resp.text

    def _diff_from_files(self, repo: str, number: int) -> str:
        """The unified diff for a PR too large for `.diff`, paged out of the files API.

        Refuses rather than truncates at the ceiling: 30 consecutive FULL pages means the
        PR is at or past the 3000 files GitHub will serve, and a diff missing an unknown
        number of files is the one outcome worse than an error.
        """
        blocks = []
        for page in range(1, FILES_MAX_PAGES + 1):
            url = (
                f'{self.base_url}/repos/{repo}/pulls/{number}/files'
                f'?per_page={FILES_PER_PAGE}&page={page}'
            )
            resp = self.session.get(url, headers=self._headers(), timeout=self.timeout)
            if resp.status_code != 200:
                _raise_status(f'get_pr_files {repo}#{number} page {page}', resp, target=repo)
            batch = resp.json() or []
            blocks.extend(_file_block(f) for f in batch)
            if len(batch) < FILES_PER_PAGE:
                return ''.join(blocks)
        raise GitHubError(
            f'get_pr_diff {repo}#{number} — this PR changes at least '
            f'{FILES_MAX_PAGES * FILES_PER_PAGE} files, which is the most GitHub will serve '
            f'for one pull request. Review it from a local clone instead.'
        )

    def get_pr_meta(self, repo: str, number: int) -> dict:
        """Return the PR's JSON metadata (state, merged, head/base refs+repos, html_url)."""
        url = f'{self.base_url}/repos/{repo}/pulls/{number}'
        resp = self.session.get(url, headers=self._headers(), timeout=self.timeout)
        if resp.status_code != 200:
            _raise_status(f'get_pr_meta {repo}#{number}', resp, target=repo)
        return resp.json()

    def list_review_comments(self, repo: str, number: int) -> list:
        """Return the PR's INLINE review comments, trimmed to the fields we use."""
        url = f'{self.base_url}/repos/{repo}/pulls/{number}/comments?per_page=100'
        resp = self.session.get(url, headers=self._headers(), timeout=self.timeout)
        if resp.status_code != 200:
            _raise_status(f'list_review_comments {repo}#{number}', resp, target=repo)
        return [
            {
                'id': c['id'],
                'user': (c.get('user') or {}).get('login'),
                'path': c.get('path'),
                'line': c.get('line') or c.get('original_line'),
                'body': c.get('body'),
                'html_url': c.get('html_url'),
                # A reply names its thread's first comment; a thread's first has none.
                'in_reply_to_id': c.get('in_reply_to_id'),
            }
            for c in resp.json()
        ]

    def compare(self, repo: str, base: str, head: str) -> dict:
        """Compare base...head: files (w/ patch), commits, and totals."""
        url = f'{self.base_url}/repos/{repo}/compare/{base}...{head}'
        resp = self.session.get(url, headers=self._headers(), timeout=self.timeout)
        if resp.status_code != 200:
            _raise_status(f'compare {repo} {base}...{head}', resp, target=repo)
        return resp.json()

    def merge_branches(self, repo: str, base: str, head: str, message: str = '') -> dict:
        """Merge `head` into `base` via the repo merges API. 409 (the base moved)
        raises GitHubMergeConflict; 204 means base already contains head."""
        url = f'{self.base_url}/repos/{repo}/merges'
        payload = {'base': base, 'head': head}
        if message:
            payload['commit_message'] = message
        resp = self.session.post(url, headers=self._headers(), json=payload, timeout=self.timeout)
        if resp.status_code == 201:
            return resp.json()
        if resp.status_code == 204:
            return {'sha': None, 'merged': False}  # base already contains head
        if resp.status_code == 409:
            raise GitHubMergeConflict(
                f'merge_branches {repo} {head} -> {base}: conflict — the base branch has moved'
            )
        _raise_status(f'merge_branches {repo} {head} -> {base}', resp, target=repo)

    def reply_to_review_comment(self, repo: str, number: int, comment_id: int, body: str) -> dict:
        """Post a threaded reply to one inline review comment."""
        url = f'{self.base_url}/repos/{repo}/pulls/{number}/comments/{comment_id}/replies'
        resp = self.session.post(
            url,
            headers=self._headers(),
            json={'body': f'{body}\n\n{REPLY_MARK}'},
            timeout=self.timeout,
        )
        if resp.status_code not in (200, 201):
            _raise_status(f'reply_to_review_comment {repo}#{number}', resp, target=repo)
        return resp.json()

    def post_pr_comment(self, repo: str, number: int, body: str) -> dict:
        """Post a top-level comment on a PR (issue comment). For a real review
        (a summary + inline line comments + a verdict) use create_review."""
        url = f'{self.base_url}/repos/{repo}/issues/{number}/comments'
        resp = self.session.post(
            url, headers=self._headers(), json={'body': body}, timeout=self.timeout
        )
        if resp.status_code not in (200, 201):
            _raise_status(f'post_pr_comment {repo}#{number}', resp, target=repo)
        return resp.json()

    def create_review(
        self,
        repo: str,
        number: int,
        *,
        event: str = 'COMMENT',
        body: str = '',
        comments: list | None = None,
        commit_id: str | None = None,
    ) -> dict:
        """Post ONE pull-request review: a summary `body`, a verdict `event`
        (COMMENT | APPROVE | REQUEST_CHANGES), and any inline `comments` — each
        a {path, line, side, body} anchored to a line in the diff (the modern
        line-based API; no fragile position arithmetic). GitHub 422s the whole
        review if a comment targets a line not in the diff, so callers should
        filter to reviewable lines first (see review.build_review).

        commit_id defaults to the PR head on GitHub's side when omitted."""
        if event not in REVIEW_EVENTS:
            raise GitHubNotSent(
                f'create_review: bad event {event!r} (expected one of {REVIEW_EVENTS})'
            )
        url = f'{self.base_url}/repos/{repo}/pulls/{number}/reviews'
        payload: dict = {'event': event}
        if body:
            payload['body'] = body
        if comments:
            payload['comments'] = comments
        if commit_id:
            payload['commit_id'] = commit_id
        resp = self.session.post(url, headers=self._headers(), json=payload, timeout=self.timeout)
        if resp.status_code not in (200, 201):
            _raise_status(f'create_review {repo}#{number}', resp, target=repo)
        return resp.json()


class GitHubConnector:
    """Maps manifest capability ids to client calls. This is the generic seam the
    run engine drives: `read_source(id, params)` for investigation and
    `execute_action(id, params)` for an approved proposal — without the engine
    knowing anything GitHub-specific.

    Conforms to the `ConnectorHandler` protocol (Seam 3): read_source / run_query
    / execute_action, each accepting an optional host-bound `connection`. The
    `connection` is unused here (the client already carries its token) but is part
    of the protocol so the generic node layer can call every connector uniformly;
    the default keeps the legacy 2-arg calls in engine.py working.
    """

    integration_id = 'github'

    def __init__(self, client: GitHubClient):
        self.client = client

    def read_source(self, source_id: str, params: dict, connection=None):
        if source_id == 'pr.diff':
            return self.client.get_pr_diff(params['repo'], params['number'])
        if source_id == 'pr.comments':
            return self.client.list_review_comments(params['repo'], params['number'])
        if source_id == 'repo':
            return self.client.get_repo_file(params['repo'], params['path'], params.get('ref'))
        if source_id == 'repo.tree':
            # `(paths, truncated)` straight through — the truncation flag is half the
            # answer and a connector that dropped it would hand its caller a partial
            # repository wearing a complete one's clothes.
            return self.client.list_repo_tree(
                params['repo'], params.get('path') or '', params.get('ref')
            )
        raise GitHubError(f'unknown source {source_id!r}')

    def run_query(self, query_id: str, params: dict, connection=None) -> list:
        # GitHub declares no collection queries in v1.
        raise GitHubError(f'unknown query {query_id!r}')

    def execute_action(self, action_id: str, params: dict, connection=None):
        return self.action_call(action_id, params)()

    def action_call(self, action_id: str, params: dict):
        """The client call for an action, NOT yet made. Whatever this raises (an unknown
        action, a parameter the proposal does not carry) was raised before anything was
        sent, which is what `engine.approve_proposal` needs to know."""
        if action_id == 'post_comment':
            return partial(
                self.client.post_pr_comment, params['repo'], params['number'], params['body']
            )
        if action_id == 'post_review':
            return partial(
                self.client.create_review,
                params['repo'],
                params['number'],
                event=params.get('event', 'COMMENT'),
                body=params.get('body', ''),
                comments=params.get('comments') or None,
                commit_id=params.get('commit_id'),
            )
        if action_id == 'land_fix':
            return partial(
                self.client.merge_branches,
                params['repo'],
                params['base'],
                params['head'],
                params.get('message', ''),
            )
        if action_id == 'reply_comment':
            return partial(
                self.client.reply_to_review_comment,
                params['repo'],
                params['number'],
                params['comment_id'],
                params['body'],
            )
        raise GitHubError(f'unknown action {action_id!r}')
