"""End-to-end integration tests for Local Execution Mode (M1).

Unlike test_local_mode.py (which mirrors the gating *expressions* in the test body),
these tests drive the REAL `_run_cell` against a REAL temp git repo with EMPTY github
credentials, and assert on the status actually POSTed to the (stubbed) server.

This is the test that proves the load-bearing M1 claim:
    creds-less local run that produced commits  ->  status == 'done' (SUCCESS).
"""

import importlib
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import runner.main as main
from runner.tests.test_worktree_home import forget_homes


def _git(cwd, *args):
    subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True)


def _make_repo():
    """A real git repo with one commit on the default branch."""
    d = tempfile.mkdtemp(prefix='varic-local-')
    _git(d, 'init', '-q')
    _git(d, 'config', 'user.email', 'test@test.com')
    _git(d, 'config', 'user.name', 'Test')
    _git(d, 'config', 'commit.gpgsign', 'false')
    with open(os.path.join(d, 'README.md'), 'w') as f:
        f.write('hello\n')
    _git(d, 'add', '-A')
    _git(d, 'commit', '-q', '-m', 'init')
    return d


class TestLocalModeIntegration(unittest.TestCase):
    def setUp(self):
        self._env_keys = (
            'VARIC_LOCAL_REPO',
            'VARIC_RUN_DB',
            'VARIC_ORCHESTRATOR',
            'VARIC_BASE_BRANCH',
        )
        self._orig_env = {k: os.environ.get(k) for k in self._env_keys}
        self._orig_cwd = os.getcwd()
        self.repo = _make_repo()
        # Local mode on; no per-run DB (avoids Postgres); python orchestrator path.
        os.environ['VARIC_LOCAL_REPO'] = self.repo
        os.environ['VARIC_RUN_DB'] = '0'
        os.environ['VARIC_ORCHESTRATOR'] = 'python'
        os.environ.pop('VARIC_BASE_BRANCH', None)
        importlib.reload(main)
        self._data = {'job_ids': [42], 'ticket_ids': ['T-1']}
        # _run_cell does git operations against process cwd (no -C); local mode chdirs
        # at startup. We're not calling start(), so emulate that chdir here.
        os.chdir(self.repo)

    def tearDown(self):
        os.chdir(self._orig_cwd)
        for k, v in self._orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        importlib.reload(main)
        subprocess.run(['rm', '-rf', self.repo], check=False)
        forget_homes(self.repo)

    def _run(self, creds, batch_done, make_commit=True):
        """Drive the real _run_cell. Returns (statuses POSTed, branch stamps, git argv seen)."""
        posted = []
        stamped = []
        git_calls = []

        real_run = subprocess.run

        def watching_run(cmd, *a, **kw):
            # Record git argv so we can assert no `push` and no `gh`/`fetch origin`
            # ever runs in local mode — without breaking the real git operations.
            try:
                if isinstance(cmd, (list, tuple)) and cmd:
                    git_calls.append(list(cmd))
            except Exception:
                pass
            return real_run(cmd, *a, **kw)

        def fake_post(url, json, headers, **kw):
            if url.endswith('/complete/'):
                posted.append(json.get('status'))
            return True

        def fake_implement(ticket_ids, worktree_path, branch, *a, **kw):
            # Simulate a real worker: make a commit on the run branch in the worktree.
            if make_commit:
                fn = os.path.join(worktree_path, 'feature.txt')
                with open(fn, 'w') as f:
                    f.write('work\n')
                _git(worktree_path, 'config', 'user.email', 'test@test.com')
                _git(worktree_path, 'config', 'user.name', 'Test')
                _git(worktree_path, 'add', '-A')
                _git(worktree_path, 'commit', '-q', '-m', 'feat: work')
            return main.BatchResult(
                done=list(batch_done), blocked=[t for t in ticket_ids if t not in batch_done]
            )

        patches = [
            mock.patch.object(main, '_fetch_credentials', return_value=creds),
            mock.patch.object(
                main, '_fetch_rulebook', return_value=('', None)
            ),  # tuple since cfd8d411
            mock.patch.object(main, '_post_with_retry', side_effect=fake_post),
            mock.patch.object(main, '_implement_batch', side_effect=fake_implement),
            mock.patch.object(main, '_heartbeat_loop', return_value=None),
            mock.patch(
                'runner.main.requests.patch',
                side_effect=lambda url, **kw: stamped.append(url) or mock.MagicMock(),
            ),
            mock.patch('runner.main.subprocess.run', side_effect=watching_run),
        ]
        for p in patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches])

        data = {
            'harness': {
                'worker_model': 'claude-haiku-4-5-20251001',
                'review_model': 'claude-sonnet-4-6',
            },
            **self._data,
        }
        main._run_cell(
            data, token='tok', base_url='http://x', headers={'Authorization': 'Bearer tok'}
        )
        return posted, stamped, git_calls

    @staticmethod
    def _no_push_or_gh(git_calls):
        for c in git_calls:
            if c and c[0] == 'git' and 'push' in c:
                return False, f'git push ran in local mode: {c}'
            if c and c[0] == 'gh':
                return False, f'gh ran in local mode: {c}'
            if c and c[0] == 'git' and len(c) >= 3 and c[1] == 'fetch' and c[2] == 'origin':
                return False, f'git fetch origin ran in local mode: {c}'
        return True, ''

    # --- THE core M1 claim: creds-less local run with commits -> status 'done'.
    def test_credsless_local_run_is_success(self):
        # Empty github creds — exactly what an M1 stub orchestrator hands over.
        creds = {'github_token': '', 'github_repo': '', 'anthropic_key': '', 'default_branch': ''}
        posted, stamped, git_calls = self._run(creds, batch_done=['T-1'])
        self.assertEqual(
            posted, ['done'], 'creds-less local run that produced a commit MUST post status=done'
        )
        # Branch-stamp (Option B) must still fire.
        self.assertTrue(stamped, 'branch stamp must fire in local mode')
        ok, why = self._no_push_or_gh(git_calls)
        self.assertTrue(ok, why)

    # --- A local branch is left behind (no push, but the ref persists).
    def test_local_branch_left_behind(self):
        creds = {'github_token': '', 'github_repo': '', 'anthropic_key': '', 'default_branch': ''}
        self._run(creds, batch_done=['T-1'])
        # The run branch should exist as a local ref in the repo.
        out = subprocess.run(
            ['git', 'branch', '--list', 'runner/job-42'],
            cwd=self.repo,
            capture_output=True,
            text=True,
        )
        self.assertIn(
            'runner/job-42', out.stdout, 'local mode must leave the run branch as a local ref'
        )

    # --- No-commit local run still completes (failed), never wedges.
    def test_local_run_no_commit_is_failed_not_wedged(self):
        creds = {'github_token': '', 'github_repo': '', 'anthropic_key': '', 'default_branch': ''}
        posted, _, git_calls = self._run(creds, batch_done=[], make_commit=False)
        self.assertEqual(
            posted,
            ['failed'],
            'a local run that produced no commit is failed (per-job-branch commit guard)',
        )
        ok, why = self._no_push_or_gh(git_calls)
        self.assertTrue(ok, why)

    # --- M5: local + github creds → the runner ALSO attempts a push (local + PR axis).
    #     The push targets a bogus remote so it fails with a warning, but status stays
    #     'done' (push failure is non-fatal) and the local branch still exists.
    def test_local_with_creds_attempts_push_and_stays_done(self):
        creds = {
            'github_token': 'tok',
            'github_repo': 'owner/repo',
            'anthropic_key': '',
            'default_branch': 'main',
        }
        posted, stamped, git_calls = self._run(creds, batch_done=['T-1'])
        self.assertEqual(posted, ['done'], 'local + creds run stays done even if the push fails')
        pushed = any(c and c[0] == 'git' and 'push' in c for c in git_calls)
        self.assertTrue(pushed, 'local + creds MUST attempt a git push (the local + PR axis)')
        self.assertTrue(stamped, 'branch stamp must still fire')
        # The local branch must still exist regardless of push outcome.
        out = subprocess.run(
            ['git', 'branch', '--list', 'runner/job-42'],
            cwd=self.repo,
            capture_output=True,
            text=True,
        )
        self.assertIn('runner/job-42', out.stdout)

    # --- M5 control: local WITHOUT creds must NOT push and stays 'done' (unchanged M1).
    def test_local_no_creds_does_not_push(self):
        creds = {'github_token': '', 'github_repo': '', 'anthropic_key': '', 'default_branch': ''}
        posted, _, git_calls = self._run(creds, batch_done=['T-1'])
        self.assertEqual(posted, ['done'])
        ok, why = self._no_push_or_gh(git_calls)
        self.assertTrue(ok, why)

    # --- M5 invariant (#2): the M5 collapse of the two explicit `if not cred_github_repo`
    #     guards into a single `has_github_creds` must NOT re-introduce a push/PR with a
    #     missing half of the creds pair. Drive the REAL _run_cell with PARTIAL creds and
    #     assert no `git push` and no `gh` ever runs (so a bare `gh pr create` can never
    #     target the ambient varic repo). Unit matrix models the boolean; this proves it
    #     at the real-execution level where the regression would actually bite.
    def test_local_partial_creds_never_pushes(self):
        for i, (tok, repo) in enumerate(((('tok'), ''), ('', 'owner/repo'))):
            with self.subTest(token=bool(tok), repo=bool(repo)):
                # Distinct job id per iteration → fresh worktree/branch, no cross-iter collision.
                self._data = {'job_ids': [4200 + i], 'ticket_ids': ['T-1']}
                creds = {
                    'github_token': tok,
                    'github_repo': repo,
                    'anthropic_key': '',
                    'default_branch': 'main',
                }
                posted, _, git_calls = self._run(creds, batch_done=['T-1'])
                self.assertEqual(posted, ['done'], 'local + partial creds stays done (branch-only)')
                ok, why = self._no_push_or_gh(git_calls)
                self.assertTrue(ok, f'partial creds must not push/gh: {why}')

    # --- M5 invariant (#2): when creds ARE present, EVERY gh invocation must carry
    #     `--repo owner/repo` (never a bare `gh pr create` that resolves the ambient repo).
    #     The push target is hardcoded to github.com, so a real push to a bogus repo fails
    #     and gh is never reached. To exercise the gh leg, stub `git push` to succeed and
    #     `gh pr view` to report "no existing PR", letting the real `gh pr create` argv flow
    #     through the watching shim where we assert --repo owner/repo is always present.
    def test_creds_gh_calls_always_carry_repo_flag(self):
        creds = {
            'github_token': 'tok',
            'github_repo': 'owner/repo',
            'anthropic_key': '',
            'default_branch': 'main',
        }

        real_run = subprocess.run
        gh_argv = []

        def stub_run(cmd, *a, **kw):
            if isinstance(cmd, (list, tuple)) and cmd:
                # Force the push to "succeed" so the gh leg is reachable.
                if cmd[0] == 'git' and 'push' in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout='', stderr='')
                if cmd[0] == 'gh':
                    gh_argv.append(list(cmd))
                    # `gh pr view` → exit non-zero so the "PR already exists" guard is
                    # false and we proceed to `gh pr create`. `gh pr create` → success.
                    if 'view' in cmd:
                        return subprocess.CompletedProcess(cmd, 1, stdout='', stderr='no pr')
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout='https://github.com/owner/repo/pull/1', stderr=''
                    )
            return real_run(cmd, *a, **kw)

        with (
            mock.patch.object(main.shutil, 'which', return_value='/usr/bin/gh'),
            mock.patch('runner.main.subprocess.run', side_effect=stub_run),
        ):
            # _run installs its own watching_run; nest this stub directly via a manual call.
            self._run_with_run_stub(creds)

        self.assertTrue(gh_argv, 'with creds + gh present and push ok, gh must run')
        for c in gh_argv:
            self.assertIn('--repo', c, f'bare gh call (no --repo) reaches ambient repo: {c}')
            idx = c.index('--repo')
            self.assertEqual(
                c[idx + 1], 'owner/repo', f'--repo must target the project repo, got: {c}'
            )

    # --- delivery_mode: with creds present, `branch` must PUSH the branch but open NO PR.
    #     Mirror of the gh test: stub `git push` to succeed so the delivery leg is reachable,
    #     then assert the push happened AND `gh` never ran (the `gh pr create` block is gated
    #     out). Proves branch-only delivery still lands the branch on the remote.
    def test_delivery_mode_branch_pushes_but_skips_pr(self):
        self._data = {'job_ids': [4400], 'ticket_ids': ['T-1'], 'delivery_mode': 'branch'}
        creds = {
            'github_token': 'tok',
            'github_repo': 'owner/repo',
            'anthropic_key': '',
            'default_branch': 'main',
        }

        real_run = subprocess.run
        pushed = []
        gh_argv = []

        def stub_run(cmd, *a, **kw):
            if isinstance(cmd, (list, tuple)) and cmd:
                if cmd[0] == 'git' and 'push' in cmd:
                    pushed.append(list(cmd))
                    return subprocess.CompletedProcess(cmd, 0, stdout='', stderr='')
                if cmd[0] == 'gh':
                    gh_argv.append(list(cmd))
                    return subprocess.CompletedProcess(cmd, 0, stdout='', stderr='')
            return real_run(cmd, *a, **kw)

        with (
            mock.patch.object(main.shutil, 'which', return_value='/usr/bin/gh'),
            mock.patch('runner.main.subprocess.run', side_effect=stub_run),
        ):
            self._run_with_run_stub(creds)

        self.assertTrue(pushed, 'branch-only delivery must still push the branch')
        self.assertEqual(
            gh_argv, [], f'delivery_mode=branch must open no PR, but gh ran: {gh_argv}'
        )

    def _run_with_run_stub(self, creds):
        """Like _run, but assumes subprocess.run is already patched by the caller."""

        def fake_post(url, json, headers, **kw):
            return True

        def fake_implement(ticket_ids, worktree_path, branch, *a, **kw):
            fn = os.path.join(worktree_path, 'feature.txt')
            with open(fn, 'w') as f:
                f.write('work\n')
            _git(worktree_path, 'config', 'user.email', 'test@test.com')
            _git(worktree_path, 'config', 'user.name', 'Test')
            _git(worktree_path, 'add', '-A')
            _git(worktree_path, 'commit', '-q', '-m', 'feat: work')
            return main.BatchResult(done=list(ticket_ids), blocked=[])

        patches = [
            mock.patch.object(main, '_fetch_credentials', return_value=creds),
            mock.patch.object(
                main, '_fetch_rulebook', return_value=('', None)
            ),  # tuple since cfd8d411
            mock.patch.object(main, '_post_with_retry', side_effect=fake_post),
            mock.patch.object(main, '_implement_batch', side_effect=fake_implement),
            mock.patch.object(main, '_heartbeat_loop', return_value=None),
            mock.patch(
                'runner.main.requests.patch', side_effect=lambda url, **kw: mock.MagicMock()
            ),
        ]
        for p in patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches])
        main._run_cell(
            {
                'harness': {
                    'worker_model': 'claude-haiku-4-5-20251001',
                    'review_model': 'claude-sonnet-4-6',
                },
                **self._data,
            },
            token='tok',
            base_url='http://x',
            headers={'Authorization': 'Bearer tok'},
        )

    # --- Base-branch + local arm (line ~2458): no `git fetch origin`, base point
    #     resolves from LOCAL refs, and a creds-less run is still SUCCESS.
    def test_base_branch_local_arm_no_fetch_and_success(self):
        os.environ['VARIC_BASE_BRANCH'] = '1'
        importlib.reload(main)
        self._data = {'job_ids': [42], 'ticket_ids': ['T-1'], 'base_branch': 'accumulate/run-7'}
        try:
            creds = {
                'github_token': '',
                'github_repo': '',
                'anthropic_key': '',
                'default_branch': '',
            }
            posted, stamped, git_calls = self._run(creds, batch_done=['T-1'])
            self.assertEqual(
                posted, ['done'], 'creds-less local base-branch run with a commit MUST post done'
            )
            ok, why = self._no_push_or_gh(git_calls)
            self.assertTrue(ok, why)
            # Branch left as a local ref under the server-provided base name.
            out = subprocess.run(
                ['git', 'branch', '--list', 'accumulate/run-7'],
                cwd=self.repo,
                capture_output=True,
                text=True,
            )
            self.assertIn('accumulate/run-7', out.stdout)
        finally:
            self._data = {'job_ids': [42], 'ticket_ids': ['T-1']}


if __name__ == '__main__':
    unittest.main()
