"""Reading a repository's CONTENTS — one file, or the whole tree — and the 404
disambiguation that makes both honest.

Split out of `github.py` for the 500-line ceiling, at the seam that was already there: the
rest of that module is about pull requests (diffs, comments, reviews, merges), and this is
about the repo itself. A mixin rather than free functions so `GitHubClient.get_repo_file`
stays the same address for every existing caller.

WHY THE 404 WORK IS HERE AND NOT IN `_raise_status`. A 404 on a content read has two
causes and the generic handler only knows one: it says "GitHub cannot see {repo} — either
it does not exist, or this sign-in has no access", which is a confident diagnosis of the
wrong thing when the repo is plainly visible and it is the PATH that is missing. The
reader is a MODEL. On its first real run against an unfamiliar repo an investigating step
guessed a path, was told the repository could not be seen, concluded it had no access at
all, and stopped looking — with every file it wanted one correct path away. A wrong error
message did not merely mislead; it ended the investigation. So every 404 here asks
`_repo_is_visible` first and says which of the two it is.

`list_repo_tree` is the other half of that fix and the better one: a step that can SEE the
tree does not have to guess a path in the first place.
"""

from __future__ import annotations

from urllib.parse import quote

from .github_errors import GitHubAccessError, _raise_status


class _RepoReads:
    """The repository-content half of `GitHubClient`. Mixed in, never instantiated —
    it reads `self.base_url` / `self.session` / `self._headers` / `self.timeout` from
    the client it is mixed into."""

    def get_repo_file(self, repo: str, path: str, ref: str | None = None) -> str:
        """Return the raw contents of a file in the repo at an optional ref.

        A 404 HERE HAS TWO CAUSES AND THE GENERIC HANDLER ONLY KNOWS ONE. It reads
        "GitHub cannot see {repo} — either it does not exist, or this sign-in has no
        access; a private repo needs the 'repo' scope", which is a confident diagnosis of
        the wrong thing when the repo is plainly visible and it is the PATH that is
        missing. The local plane already learned this on `compare()` and asks which it is;
        this is the same fix on the path an agent step actually calls.

        It matters more here than there, because the reader is a MODEL. On its first real
        run against an unfamiliar repo the investigating step guessed `src/checkout.py`,
        was told the repository could not be seen, and concluded from that message that it
        had no access at all — so it stopped looking and reported that it could not
        diagnose anything, while every file it wanted was one correct path away under
        `services/`. A wrong error message did not just mislead; it ended the
        investigation.
        """
        url = f'{self.base_url}/repos/{repo}/contents/{path}'
        if ref:
            url += f'?ref={ref}'
        resp = self.session.get(
            url, headers=self._headers('application/vnd.github.raw'), timeout=self.timeout
        )
        if resp.status_code == 404 and self._repo_is_visible(repo):
            # One extra call, only on a path that has already failed.
            raise GitHubAccessError(
                f'get_repo_file {repo}:{path} — {repo} is visible, so it is the PATH that '
                f'does not exist at this ref (404), not the repository or the sign-in. '
                f'{path!r} is not in that repo — try another path.'
            )
        if resp.status_code != 200:
            _raise_status(f'get_repo_file {repo}:{path}', resp, target=repo)
        return resp.text

    def _repo_is_visible(self, repo: str, timeout: float | None = None) -> bool:
        """Whether this sign-in can see the repo at all — asked ONLY to tell two 404s
        apart, so a failure to answer must not become the answer: anything other than a
        clean 200 reads as "cannot tell", which leaves the original message in place."""
        try:
            resp = self.session.get(
                f'{self.base_url}/repos/{repo}',
                headers=self._headers(),
                timeout=timeout or self.timeout,
            )
            return resp.status_code == 200
        except Exception:  # noqa: BLE001 — a probe that fails tells us nothing
            return False

    def list_repo_tree(self, repo: str, path: str = '', ref: str | None = None) -> tuple:
        """`(paths, truncated)` — every FILE under `path` on `ref`, in one call.

        ONE CALL FOR A WHOLE SUBTREE, and the scoping is GitHub's, not ours.
        `git/trees/<tree-ish>?recursive=1` takes a tree-ish, so `main:services` asks for
        that folder's subtree SERVER-SIDE. Fetching the repository and filtering here
        would work on checkout-sim and fall over on a monorepo — the point of a `path`
        argument is that the big response never gets built.

        `paths` are relative to `path` (GitHub's own framing for a scoped tree) and cover
        blobs only; a `tree` entry is implied by the paths under it and listing both is
        two rows for one fact.

        `truncated` IS GITHUB'S OWN FLAG AND IS PASSED STRAIGHT THROUGH. GitHub gives up
        on very large trees and says so in the payload. A caller that ignores it renders
        part of a repository as if it were all of it — the confident-and-wrong answer this
        whole tool exists to end — so the flag travels out of here rather than being
        swallowed, and the caller says so in words the model reads.

        A 404 is disambiguated exactly as `get_repo_file`'s is, and covers one more case:
        a tree-ish naming a FILE is not a tree, and GitHub answers that 404 too.
        """
        scoped = (path or '').strip('/')
        treeish = f'{ref or "HEAD"}:{scoped}' if scoped else (ref or 'HEAD')
        url = f'{self.base_url}/repos/{repo}/git/trees/{quote(treeish, safe="/:")}?recursive=1'
        resp = self.session.get(url, headers=self._headers(), timeout=self.timeout)
        where = scoped or '(repository root)'
        if resp.status_code == 404 and self._repo_is_visible(repo):
            raise GitHubAccessError(
                f'list_repo_tree {repo}:{where} — {repo} is visible, so it is the PATH '
                f'that is not a folder at this ref (404), not the repository or the '
                f'sign-in. Either nothing exists at {where!r}, or it is a file rather '
                f'than a folder. List a parent folder, or omit the path entirely to list '
                f'from the top of the repository.'
            )
        if resp.status_code != 200:
            _raise_status(f'list_repo_tree {repo}:{where}', resp, target=repo)
        body = resp.json() or {}
        paths = [
            str(e.get('path') or '')
            for e in (body.get('tree') or [])
            if e.get('type') == 'blob' and e.get('path')
        ]
        return paths, bool(body.get('truncated'))

    def default_branch(self, repo: str) -> str:
        """The repository's own default branch NAME, or '' when it cannot be read.

        Asked so a step that was given no ref can SAY which one it read. "read at the
        default branch" is not an answer a reader can check; "read at `main`" is. A
        failure to answer is not an error — it falls back to the implicit default, which
        is exactly today's behaviour, and the caller reports that it could not name it.
        """
        try:
            resp = self.session.get(
                f'{self.base_url}/repos/{repo}', headers=self._headers(), timeout=self.timeout
            )
            if resp.status_code != 200:
                return ''
            return str((resp.json() or {}).get('default_branch') or '').strip()
        except Exception:  # noqa: BLE001 — naming the ref is a nicety, never a failure
            return ''
