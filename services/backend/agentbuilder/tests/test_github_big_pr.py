"""Cloud twin of orchestrator/tests/test_github_big_pr_diff.py — a PR too big for `.diff`.

The failure was seen on the DESKTOP plane (PR #11311, user-focus/talk-to-your-users, 800
changed files → 406 `too_large` → 'AI service error (GitHubError)'), but this client is
declared byte-identical to that one, so it had the same two defects: no fallback past
GitHub's 300-file cap on the `.diff` media type, and a fallthrough error message built from
`resp.text[:200]` that the local engine's `sanitize_error` could only ever collapse.

Kept in lockstep deliberately — the docstrings on both clients say drift caused past bugs,
and a cap fixed on one plane only is exactly that drift.
"""

from django.test import SimpleTestCase

from agentbuilder.findings import split_diff_by_file
from agentbuilder.integrations.github import (
    FILES_MAX_PAGES,
    FILES_PER_PAGE,
    GitHubClient,
    GitHubError,
)

REPO = 'user-focus/talk-to-your-users'
NUMBER = 11311

TOO_LARGE = {
    'message': (
        'Sorry, the diff exceeded the maximum number of files (300). Consider using '
        "'List pull requests files' API or locally cloning the repository instead."
    ),
    'errors': [{'resource': 'PullRequest', 'field': 'diff', 'code': 'too_large'}],
    'status': '406',
}


class _Resp:
    def __init__(self, status, payload=None, text=''):
        self.status_code = status
        self._payload = payload
        self.text = text
        self.headers = {}

    def json(self):
        if self._payload is None:
            raise ValueError('not json')
        return self._payload


def _file(name, *, status='modified', patch='@@ -1,2 +1,2 @@\n-a\n+b', **extra):
    f = {'filename': name, 'status': status, 'changes': 2, **extra}
    if patch is not None:
        f['patch'] = patch
    return f


class _Session:
    """`.diff` answers 406; `/files` replays `pages` (a list of file-dict lists)."""

    def __init__(self, pages, diff_status=406, files_status=200):
        self.pages = pages
        self.diff_status, self.files_status = diff_status, files_status
        self.calls = []

    def get(self, url, headers=None, timeout=None):
        self.calls.append(url)
        if '/files' not in url:
            if self.diff_status == 200:
                return _Resp(200, text='diff --git a/x b/x\n@@ -1 +1 @@\n-a\n+b\n')
            return _Resp(self.diff_status, TOO_LARGE)
        if self.files_status != 200:
            return _Resp(self.files_status, {'message': 'upstream is unwell'})
        idx = int(url.rsplit('page=', 1)[1]) - 1
        return _Resp(200, self.pages[idx] if idx < len(self.pages) else [])

    @property
    def file_calls(self):
        return [u for u in self.calls if '/files' in u]


def _client(pages, **kw):
    sess = _Session(pages, **kw)
    return GitHubClient('tok', session=sess), sess


class BigPRDiffTests(SimpleTestCase):
    def test_a_406_falls_back_to_the_files_api(self):
        pages = [[_file(f'src/f{i}.ts') for i in range(FILES_PER_PAGE)] for _ in range(8)]
        pages.append([])
        client, sess = _client(pages)
        diff = client.get_pr_diff(REPO, NUMBER)
        self.assertEqual(diff.count('diff --git '), 800)
        self.assertTrue(sess.file_calls)

    def test_the_assembled_diff_survives_split_diff_by_file(self):
        pages = [[_file('src/a.ts'), _file('src/b.ts', status='added')], []]
        client, _ = _client(pages)
        files = split_diff_by_file(client.get_pr_diff(REPO, NUMBER))
        self.assertEqual([f['path'] for f in files], ['src/a.ts', 'src/b.ts'])

    def test_paging_stops_at_the_first_short_page(self):
        pages = [[_file(f'a{i}.ts') for i in range(FILES_PER_PAGE)], [_file('tail.ts')]]
        client, sess = _client(pages)
        client.get_pr_diff(REPO, NUMBER)
        self.assertEqual(len(sess.file_calls), 2)

    def test_a_healthy_diff_never_touches_the_files_api(self):
        client, sess = _client([[]], diff_status=200)
        self.assertIn('diff --git', client.get_pr_diff(REPO, NUMBER))
        self.assertEqual(sess.file_calls, [])

    def test_a_file_with_no_patch_is_named_not_dropped(self):
        pages = [[_file('logo.png', patch=None)], []]
        client, _ = _client(pages)
        diff = client.get_pr_diff(REPO, NUMBER)
        self.assertIn('diff --git a/logo.png b/logo.png', diff)
        self.assertIn('no patch from GitHub', diff)

    def test_a_rename_names_both_sides(self):
        pages = [[_file('new/p.ts', status='renamed', previous_filename='old/p.ts')], []]
        client, _ = _client(pages)
        self.assertIn('diff --git a/old/p.ts b/new/p.ts', client.get_pr_diff(REPO, NUMBER))

    def test_added_and_removed_files_use_dev_null(self):
        pages = [[_file('new.ts', status='added'), _file('gone.ts', status='removed')], []]
        client, _ = _client(pages)
        diff = client.get_pr_diff(REPO, NUMBER)
        self.assertIn('--- /dev/null\n+++ b/new.ts', diff)
        self.assertIn('--- a/gone.ts\n+++ /dev/null', diff)

    def test_at_the_ceiling_it_refuses_rather_than_truncating(self):
        full = [_file(f'f{i}.ts') for i in range(FILES_PER_PAGE)]
        client, _ = _client([full] * (FILES_MAX_PAGES + 2))
        with self.assertRaises(GitHubError) as cm:
            client.get_pr_diff(REPO, NUMBER)
        self.assertIn(str(FILES_MAX_PAGES * FILES_PER_PAGE), str(cm.exception))
        self.assertIn('local clone', str(cm.exception))

    def test_a_failure_mid_paging_is_reported_not_swallowed(self):
        client, _ = _client([[]], files_status=500)
        with self.assertRaises(GitHubError) as cm:
            client.get_pr_diff(REPO, NUMBER)
        self.assertIn('page 1', str(cm.exception))
        self.assertIn('upstream is unwell', str(cm.exception))


class ErrorClarityTests(SimpleTestCase):
    """The local engine keys off `authored` to decide whether a message keeps its words,
    so this plane owes that flag and a message worth keeping."""

    def _raise(self, status, payload=None, text=''):
        class _S:
            def get(self, url, headers=None, timeout=None):
                return _Resp(status, payload, text)

        with self.assertRaises(GitHubError) as cm:
            GitHubClient('tok', session=_S()).get_pr_diff(REPO, NUMBER)
        return str(cm.exception)

    def test_github_errors_are_authored(self):
        self.assertTrue(GitHubError.authored)

    def test_a_500_reports_githubs_own_reason(self):
        msg = self._raise(500, {'message': 'Server Error'})
        self.assertIn('500', msg)
        self.assertIn('Server Error', msg)

    def test_a_non_json_body_still_yields_the_status(self):
        self.assertIn('502', self._raise(502, None, text='<html>bad gateway</html>'))
