"""The Changes pane, local half — real git repos, real branches, real diffs.

Every assertion runs against a REAL temporary repo built by real `git` commands (the
the shape its sibling suites use). Nothing here mocks git, because every promise this module
makes is a promise about what git actually reports:

  1. three-dot (`base...head`) — commits landed on the base AFTER the branch point are NOT
     this stream's changes, and a two-dot regression would quietly attribute them to it;
  2. a shipped stream says "shipped", not an empty list that reads as "nothing changed";
  3. a missing repo/branch is a `state` plus a sentence, never an exception the UI turns
     into a spinner that never stops;
  4. a moved branch refuses the lazy patch (409 + the new sha) instead of answering about a
     tree the user is no longer looking at;
  5. local mode NEVER emits a compare_url — that branch is on this disk and nowhere else.

Run from services/:
    python -m unittest llm_core.refscope.tests.test_changes -v
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from llm_core.refscope import changes as sc
from llm_core.refscope import host_git as pw

HEAD_BRANCH = 'runner/stream-1'


def _git(cwd, *args):
    r = subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True)
    assert r.returncode == 0, f'git {args}: {r.stderr}'
    return r.stdout


def _write(repo, rel, body):
    path = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='') as f:
        f.write(body)


def _commit(repo, msg):
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', msg)


class _RepoCase(unittest.TestCase):
    """A repo on `main` with a `runner/stream-1` branch, plus an isolated mirror root so the
    safety flags never write into the developer's real ~/.varic."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='varic-changes-')
        self.repo = os.path.join(self.tmp, 'repo')
        os.makedirs(self.repo)
        self._prev_root = os.environ.get(pw.GIT_SCRATCH_ENV)
        os.environ[pw.GIT_SCRATCH_ENV] = os.path.join(self.tmp, 'git-scratch')

        _git(self.repo, 'init', '-q', '-b', 'main')
        _git(self.repo, 'config', 'user.email', 'test@varic')
        _git(self.repo, 'config', 'user.name', 'Test')
        _write(self.repo, 'keep.txt', 'keep\n')
        _write(self.repo, 'edit.txt', 'one\ntwo\nthree\n')
        _write(self.repo, 'gone.txt', 'delete me\n')
        _write(self.repo, 'old/name.txt', 'renamed body stays identical\n' * 4)
        _commit(self.repo, 'base')
        self.base_sha = _git(self.repo, 'rev-parse', 'HEAD').strip()

    def tearDown(self):
        if self._prev_root is None:
            os.environ.pop(pw.GIT_SCRATCH_ENV, None)
        else:
            os.environ[pw.GIT_SCRATCH_ENV] = self._prev_root
        shutil.rmtree(self.tmp, ignore_errors=True)

    def branch_with_work(self):
        _git(self.repo, 'checkout', '-q', '-b', HEAD_BRANCH)
        _write(self.repo, 'added.txt', 'brand new\nsecond line\n')
        _write(self.repo, 'edit.txt', 'one\nTWO\nthree\n')
        os.remove(os.path.join(self.repo, 'gone.txt'))
        os.makedirs(os.path.join(self.repo, 'new'), exist_ok=True)  # git mv won't create it
        _git(self.repo, 'mv', 'old/name.txt', 'new/name.txt')
        with open(os.path.join(self.repo, 'logo.bin'), 'wb') as f:
            f.write(bytes(range(256)) * 4)
        _commit(self.repo, 'stream work')
        _git(self.repo, 'checkout', '-q', 'main')

    def changes(self, *, base='main', head=HEAD_BRANCH, shipped=False, repo=None):
        return sc.stream_changes(
            self.repo if repo is None else repo, head_branch=head, base_branch=base, shipped=shipped
        )


class ReadyDiff(_RepoCase):
    def setUp(self):
        super().setUp()
        self.branch_with_work()
        self.out = self.changes()
        self.byname = {f['path']: f for f in self.out['files']}

    def test_state_is_ready_and_names_both_refs(self):
        self.assertEqual('ready', self.out['state'])
        self.assertEqual('', self.out['detail'])
        # Branch NAMES, not refs/heads/* — the Django twin has only names, and this field is
        # rendered ("main → runner/stream-1"), so the two modes must not read differently.
        self.assertEqual('main', self.out['base_ref'])
        self.assertEqual(HEAD_BRANCH, self.out['head_ref'])
        self.assertEqual(_git(self.repo, 'rev-parse', HEAD_BRANCH).strip(), self.out['head_sha'])

    def test_every_status_is_classified(self):
        self.assertEqual('added', self.byname['added.txt']['status'])
        self.assertEqual('modified', self.byname['edit.txt']['status'])
        self.assertEqual('removed', self.byname['gone.txt']['status'])
        self.assertEqual('renamed', self.byname['new/name.txt']['status'])
        self.assertEqual('old/name.txt', self.byname['new/name.txt']['old_path'])
        self.assertNotIn('keep.txt', self.byname)  # untouched files never appear
        self.assertNotIn('old/name.txt', self.byname)  # a rename is ONE row, not two

    def test_line_counts_and_totals(self):
        self.assertEqual(
            (2, 0), (self.byname['added.txt']['additions'], self.byname['added.txt']['deletions'])
        )
        self.assertEqual(
            (1, 1), (self.byname['edit.txt']['additions'], self.byname['edit.txt']['deletions'])
        )
        self.assertEqual(
            (0, 1), (self.byname['gone.txt']['additions'], self.byname['gone.txt']['deletions'])
        )
        self.assertEqual(sum(f['additions'] for f in self.out['files']), self.out['additions'])
        self.assertEqual(sum(f['deletions'] for f in self.out['files']), self.out['deletions'])

    def test_binary_file_is_flagged_and_offers_no_patch(self):
        logo = self.byname['logo.bin']
        self.assertTrue(logo['binary'])
        self.assertFalse(logo['patch_available'])
        self.assertEqual((0, 0), (logo['additions'], logo['deletions']))

    def test_text_files_all_offer_a_patch_including_the_deletion(self):
        for name in ('added.txt', 'edit.txt', 'gone.txt', 'new/name.txt'):
            self.assertTrue(self.byname[name]['patch_available'], name)

    def test_local_never_emits_a_compare_url(self):
        # The branch exists on this disk and nowhere else — a github.com/compare link 404s.
        self.assertEqual('', self.out['compare_url'])
        self.assertFalse(self.out['files_truncated'])


class ThreeDotSemantics(_RepoCase):
    def test_commits_landed_on_base_after_the_branch_point_are_not_ours(self):
        self.branch_with_work()
        _write(self.repo, 'someone_else.txt', 'landed on main after we branched\n')
        _commit(self.repo, 'unrelated main work')
        _write(self.repo, 'keep.txt', 'main moved this too\n')
        _commit(self.repo, 'more unrelated main work')

        out = self.changes()
        paths = {f['path'] for f in out['files']}
        self.assertEqual('ready', out['state'])
        self.assertNotIn('someone_else.txt', paths)  # two-dot would show these as REMOVED
        self.assertNotIn('keep.txt', paths)
        self.assertIn('added.txt', paths)

    def test_patch_of_a_file_main_also_touched_is_still_only_our_change(self):
        self.branch_with_work()
        _write(self.repo, 'edit.txt', 'MAIN\ntwo\nthree\n')
        _commit(self.repo, 'main edits the same file')
        patch = sc.file_patch(
            self.repo, head_branch=HEAD_BRANCH, base_branch='main', path='edit.txt', head_sha=''
        )['patch']
        self.assertIn('-two', patch)  # ours, against the MERGE-BASE
        self.assertIn('+TWO', patch)
        self.assertNotIn('MAIN', patch)  # two-dot would drag main's later edit in as a -/+


class EmptyAndShipped(_RepoCase):
    def test_a_branch_with_no_commits_of_its_own_is_empty(self):
        _git(self.repo, 'branch', HEAD_BRANCH)
        out = self.changes()
        self.assertEqual('empty', out['state'])
        self.assertTrue(out['detail'])
        self.assertEqual([], out['files'])
        self.assertEqual(_git(self.repo, 'rev-parse', HEAD_BRANCH).strip(), out['head_sha'])

    def test_a_shipped_stream_says_shipped_not_nothing_changed(self):
        # Ship is `git merge --ff-only` and never deletes the branch, so merge-base == tip
        # and the diff is GENUINELY empty. An empty list here would read as "you did nothing".
        self.branch_with_work()
        _git(self.repo, 'merge', '--ff-only', '-q', HEAD_BRANCH)
        out = self.changes(shipped=True)
        self.assertEqual('shipped', out['state'])
        self.assertIn('main', out['detail'])
        self.assertEqual([], out['files'])

    def test_a_shipped_stream_whose_branch_is_gone_still_says_shipped(self):
        self.branch_with_work()
        _git(self.repo, 'merge', '--ff-only', '-q', HEAD_BRANCH)
        _git(self.repo, 'branch', '-D', HEAD_BRANCH)
        out = self.changes(shipped=True)
        self.assertEqual('shipped', out['state'])
        self.assertTrue(out['detail'])


class Unavailable(_RepoCase):
    def test_missing_repo_folder(self):
        out = self.changes(repo=os.path.join(self.tmp, 'not-here'))
        self.assertEqual('unavailable', out['state'])
        self.assertTrue(out['detail'])
        self.assertEqual([], out['files'])

    def test_missing_head_branch(self):
        out = self.changes()
        self.assertEqual('unavailable', out['state'])
        self.assertIn(HEAD_BRANCH, out['detail'])

    def test_missing_base_branch(self):
        self.branch_with_work()
        out = self.changes(base='release/nope')
        self.assertEqual('unavailable', out['state'])
        self.assertIn('release/nope', out['detail'])
        # The head is still reported — the UI can name what it could not compare.
        self.assertTrue(out['head_sha'])

    def test_a_missing_file_path_is_a_refusal_not_a_crash(self):
        self.branch_with_work()
        for bad in ('', '/etc/passwd', '../outside.txt', 'a/../../b'):
            with self.assertRaises(sc.ChangesUnavailable):
                sc.file_patch(
                    self.repo, head_branch=HEAD_BRANCH, base_branch='main', path=bad, head_sha=''
                )


class LazyFilePatch(_RepoCase):
    def setUp(self):
        super().setUp()
        self.branch_with_work()
        self.head_sha = _git(self.repo, 'rev-parse', HEAD_BRANCH).strip()

    def test_patch_is_the_hunk_text_and_restamps_the_head(self):
        out = sc.file_patch(
            self.repo,
            head_branch=HEAD_BRANCH,
            base_branch='main',
            path='edit.txt',
            head_sha=self.head_sha,
        )
        self.assertEqual('edit.txt', out['path'])
        self.assertEqual(self.head_sha, out['head_sha'])
        self.assertFalse(out['truncated'])
        self.assertIn('@@', out['patch'])
        self.assertIn('-two', out['patch'])
        self.assertIn('+TWO', out['patch'])

    def test_a_stale_head_sha_is_refused_and_carries_the_new_one(self):
        _git(self.repo, 'checkout', '-q', HEAD_BRANCH)
        _write(self.repo, 'edit.txt', 'one\nTHREE\nthree\n')
        _commit(self.repo, 'the branch moved under the client')
        moved = _git(self.repo, 'rev-parse', HEAD_BRANCH).strip()
        _git(self.repo, 'checkout', '-q', 'main')

        with self.assertRaises(sc.StaleHead) as ctx:
            sc.file_patch(
                self.repo,
                head_branch=HEAD_BRANCH,
                base_branch='main',
                path='edit.txt',
                head_sha=self.head_sha,
            )
        self.assertEqual(moved, ctx.exception.head_sha)
        self.assertNotEqual(self.head_sha, ctx.exception.head_sha)
        self.assertTrue(ctx.exception.detail)

    def test_a_dotfile_directory_survives_path_normalisation(self):
        _git(self.repo, 'checkout', '-q', HEAD_BRANCH)
        _write(self.repo, '.github/workflows/ci.yml', 'name: ci\n')
        _commit(self.repo, 'add a workflow')
        _git(self.repo, 'checkout', '-q', 'main')
        out = sc.file_patch(
            self.repo,
            head_branch=HEAD_BRANCH,
            base_branch='main',
            path='./.github/workflows/ci.yml',
            head_sha='',
        )
        self.assertEqual('.github/workflows/ci.yml', out['path'])
        self.assertIn('name: ci', out['patch'])

    def test_an_oversized_patch_is_truncated_and_says_so(self):
        _git(self.repo, 'checkout', '-q', HEAD_BRANCH)
        _write(self.repo, 'huge.txt', ''.join(f'line {i}\n' for i in range(4000)))
        _commit(self.repo, 'a big file')
        _git(self.repo, 'checkout', '-q', 'main')
        prev, sc.MAX_PATCH_CHARS = sc.MAX_PATCH_CHARS, 500
        try:
            out = sc.file_patch(
                self.repo, head_branch=HEAD_BRANCH, base_branch='main', path='huge.txt', head_sha=''
            )
        finally:
            sc.MAX_PATCH_CHARS = prev
        self.assertTrue(out['truncated'])
        self.assertIn('truncated', out['patch'])
        self.assertLess(len(out['patch']), 600)


class FileCap(_RepoCase):
    def test_too_many_files_are_capped_and_flagged(self):
        _git(self.repo, 'checkout', '-q', '-b', HEAD_BRANCH)
        for i in range(5):
            _write(self.repo, f'f{i}.txt', f'file {i}\n')
        _commit(self.repo, 'five files')
        _git(self.repo, 'checkout', '-q', 'main')
        prev, sc.MAX_FILES = sc.MAX_FILES, 2
        try:
            out = self.changes()
        finally:
            sc.MAX_FILES = prev
        self.assertEqual('ready', out['state'])
        self.assertEqual(2, len(out['files']))
        self.assertTrue(out['files_truncated'])
        # The totals describe the WHOLE diff, not the truncated page.
        self.assertEqual(5, out['additions'])


class GitGuard(unittest.TestCase):
    def test_diff_is_an_allowlisted_verb_on_the_customer_repo(self):
        # Widened deliberately (repo_git._REPO_SAFE_VERBS) rather than bypassed —
        # if someone narrows it back, this module's every call raises AssertionError.
        self.assertIn('diff', pw._REPO_SAFE_VERBS)


if __name__ == '__main__':
    unittest.main()
