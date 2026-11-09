"""A run that died mid-ticket must not wedge its workstream.

Seen in the real app 2026-10-05: quit while a worker ran, relaunch. The ticket came back
under a new job id, `git worktree add` refused ("'runner/feat/…' is already used by
worktree at '/private/tmp/varic-worktree-…-2'") and it blocked, as did every later ticket
of that workstream. `attach.clear_stale_runner_worktrees` removes what the dead run left --
and nothing else: not a worktree the user made, not one a live job holds.

Real git, real temp repos. Every path under /tmp carries a tag unique to this process, so
nothing here can match a real runner's worktree.

    cd services && python3 -m unittest runner.tests.test_stale_worktree_recovery -v
"""

import fcntl
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from unittest import mock

from runner import main

attach = main._attach_mod

BRANCH = 'runner/feat/stream-1-s1'


class StaleWorktreeRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.tag = f'-swt{uuid.uuid4().hex[:10]}'
        self.repo = os.path.realpath(tempfile.mkdtemp(prefix='swt-repo-'))
        self.made = []
        self.locks = []
        env = {
            **os.environ,
            'GIT_CONFIG_GLOBAL': '/dev/null',
            'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_AUTHOR_NAME': 't',
            'GIT_AUTHOR_EMAIL': 't@t',
            'GIT_COMMITTER_NAME': 't',
            'GIT_COMMITTER_EMAIL': 't@t',
        }

        def git(args, check=True):
            return subprocess.run(
                ['git', '-C', self.repo, *args],
                capture_output=True,
                text=True,
                check=check,
                env=env,
            )

        self.git = git
        for patch in (
            mock.patch.object(main, '_git', git),
            mock.patch.dict(os.environ, {'VARIC_TAG': self.tag}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self._cleanup)
        git(['init', '-q', '-b', 'main'])
        git(['commit', '-q', '--allow-empty', '-m', 'init'])

    def _cleanup(self):
        for handle in self.locks:
            handle.close()
        for path in self.made:
            shutil.rmtree(path, ignore_errors=True)
        for name in os.listdir('/tmp'):
            if name.startswith(f'varic-run{self.tag}-'):
                os.unlink(os.path.join('/tmp', name))
        shutil.rmtree(self.repo, ignore_errors=True)

    def run_path(self, job):
        path = f'/tmp/varic-worktree{self.tag}-{job}'
        self.made.append(path)
        return path

    def hold_run_lock(self, job):
        """What `_run_cell` does for the life of a run."""
        handle = open(f'/tmp/varic-run{self.tag}-{job}.lock', 'w')
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.locks.append(handle)

    def attach_job(self, job):
        return attach.attach_worktree(
            branch=BRANCH,
            worktree_path=self.run_path(job),
            user_owned_branch=False,
            use_base_branch=True,
            is_local_delivery=True,
            fork_base='main',
            cred_default_branch='main',
        )[0]

    def listed(self):
        return self.git(['worktree', 'list', '--porcelain']).stdout

    def test_the_next_run_recovers_from_a_dead_runs_worktree(self):
        self.assertEqual(self.attach_job(2).returncode, 0)
        with open(os.path.join(self.run_path(2), 'half.txt'), 'w') as f:
            f.write('work the dead run never committed')
        # Job 2's runner is killed here: its lock is released, its worktree stays.
        result = self.attach_job(3)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(os.path.exists(self.run_path(2)))
        self.assertNotIn(f'varic-worktree{self.tag}-2', self.listed())
        self.assertIn(f'varic-worktree{self.tag}-3', self.listed())

    def test_a_requeue_under_the_same_job_id_recovers_too(self):
        self.assertEqual(self.attach_job(2).returncode, 0)
        result = self.attach_job(2)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_live_jobs_worktree_is_never_removed(self):
        self.assertEqual(self.attach_job(2).returncode, 0)
        self.hold_run_lock(2)
        result = self.attach_job(3)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(os.path.isdir(self.run_path(2)))
        self.assertIn(f'varic-worktree{self.tag}-2', self.listed())
        sentence = attach.reason(f'Could not create worktree: {result.stderr}')
        self.assertIn(f"This workstream's branch '{BRANCH}' is checked out in", sentence)
        self.assertNotIn('fatal', sentence)

    def test_the_users_own_linked_worktree_is_never_removed(self):
        mine = os.path.join(os.path.realpath(tempfile.mkdtemp(prefix='swt-mine-')), 'wt')
        self.made.append(os.path.dirname(mine))
        # Named like a runner's, holding the branch, no lock held: still the user's, because
        # it is not directly under /tmp.
        lookalike = os.path.join(os.path.dirname(mine), f'varic-worktree{self.tag}-9')
        self.git(['branch', BRANCH])
        self.git(['worktree', 'add', mine, BRANCH])
        self.git(['worktree', 'add', '-b', 'other', lookalike])
        with open(os.path.join(mine, 'wip.txt'), 'w') as f:
            f.write('uncommitted')
        result = self.attach_job(3)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(os.path.isfile(os.path.join(mine, 'wip.txt')))
        self.assertTrue(os.path.isdir(lookalike))

    def test_a_worktree_under_tmp_that_is_not_this_runners_is_never_removed(self):
        self.git(['branch', BRANCH])
        other_tag = self.run_path('x').replace(self.tag, f'{self.tag}-other') + '-2'
        self.made.append(other_tag)
        self.git(['worktree', 'add', other_tag, BRANCH])
        self.assertNotEqual(self.attach_job(3).returncode, 0)
        self.assertTrue(os.path.isdir(other_tag))

    def test_a_dead_runs_worktree_on_another_branch_is_left_alone(self):
        other = self.run_path(7)
        self.git(['worktree', 'add', '-b', 'runner/feat/another-stream', other])
        self.assertEqual(self.attach_job(3).returncode, 0)
        self.assertTrue(os.path.isdir(other))

    def test_the_main_working_tree_is_never_touched(self):
        self.git(['checkout', '-q', '-b', BRANCH])
        with open(os.path.join(self.repo, 'wip.txt'), 'w') as f:
            f.write('uncommitted')
        result = self.attach_job(3)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(os.path.isfile(os.path.join(self.repo, 'wip.txt')))
        self.assertIn(self.repo, attach.reason(result.stderr))

    def test_a_dead_runs_ticket_worktrees_and_branches_go_with_it(self):
        self.assertEqual(self.attach_job(2).returncode, 0)
        sub = f'/tmp/varic-wt{self.tag}-2-S1-002'
        self.made.append(sub)
        self.git(['-C', self.run_path(2), 'worktree', 'add', '-b', f'{BRANCH}-t-S1-002', sub])
        self.assertEqual(self.attach_job(3).returncode, 0)
        self.assertFalse(os.path.exists(sub))
        self.assertEqual(self.git(['branch', '--list', f'{BRANCH}-t-*']).stdout.strip(), '')

    # -- a project deleted mid-ticket: `clear_project_worktrees` ---------------------

    def _left_by_dead_runs(self):
        """Two dead runs on two branches, one with a per-ticket worktree."""
        self.assertEqual(self.attach_job(2).returncode, 0)
        sub = f'/tmp/varic-wt{self.tag}-2-S1-002'
        self.made.append(sub)
        self.git(['-C', self.run_path(2), 'worktree', 'add', '-b', f'{BRANCH}-t-S1-002', sub])
        self.git(['worktree', 'add', '-b', 'runner/feat/another-stream', self.run_path(7)])
        with open(os.path.join(self.run_path(7), 'half.txt'), 'w') as f:
            f.write('work the dead run never committed')
        return [self.run_path(2), sub, self.run_path(7)]

    def _the_users_own(self):
        """A worktree the user made beside their repo, one they made in /tmp, and one named
        like a runner's that is not directly under /tmp."""
        home = os.path.realpath(tempfile.mkdtemp(prefix='swt-mine-'))
        in_tmp = f'/tmp/swt-user{self.tag}'
        self.made += [home, in_tmp]
        mine = os.path.join(home, 'wt')
        lookalike = os.path.join(home, f'varic-worktree{self.tag}-9')
        for path, branch in ((mine, 'mine'), (in_tmp, 'mine-tmp'), (lookalike, 'lookalike')):
            self.git(['worktree', 'add', '-b', branch, path])
            with open(os.path.join(path, 'wip.txt'), 'w') as f:
                f.write('uncommitted')
        return [mine, in_tmp, lookalike]

    def test_a_deleted_projects_runner_worktrees_all_go_and_the_users_stay(self):
        gone, kept = self._left_by_dead_runs(), self._the_users_own()
        other_tag = f'/tmp/varic-worktree{self.tag}-other-2'
        self.made.append(other_tag)
        self.git(['worktree', 'add', '-b', 'other-install', other_tag])
        with open(os.path.join(self.repo, 'wip.txt'), 'w') as f:
            f.write('uncommitted')
        attach.clear_project_worktrees()
        for path in gone:
            self.assertFalse(os.path.exists(path), path)
        for path in kept:
            self.assertTrue(os.path.isfile(os.path.join(path, 'wip.txt')), path)
        self.assertTrue(os.path.isdir(other_tag))
        self.assertTrue(os.path.isfile(os.path.join(self.repo, 'wip.txt')))
        listed = [ln for ln in self.listed().splitlines() if ln.startswith('worktree ')]
        self.assertEqual(
            sorted(listed),
            sorted(f'worktree {os.path.realpath(p)}' for p in [self.repo, *kept, other_tag]),
        )
        # The work is not thrown away with the folder: every branch is still there.
        branches = self.git(['branch', '--format=%(refname:short)']).stdout.split()
        self.assertTrue(
            {BRANCH, f'{BRANCH}-t-S1-002', 'runner/feat/another-stream'} <= set(branches)
        )

    def test_a_deleted_projects_cleanup_leaves_a_live_jobs_worktree(self):
        gone = self._left_by_dead_runs()
        self.hold_run_lock(2)  # another project on the same folder, mid-ticket
        attach.clear_project_worktrees()
        self.assertEqual([os.path.isdir(p) for p in gone], [True, True, False])

    def test_the_cleanup_runs_as_its_own_process_in_the_projects_folder(self):
        gone, kept = self._left_by_dead_runs(), self._the_users_own()
        services = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        done = subprocess.run(
            [sys.executable, '-m', 'runner.clear_worktrees'],
            cwd=self.repo,
            capture_output=True,
            text=True,
            timeout=60,
            env={
                'PATH': os.environ['PATH'],
                'HOME': os.environ.get('HOME', ''),
                'PYTHONPATH': services,
                'VARIC_TAG': self.tag,
            },
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([os.path.exists(p) for p in gone], [False] * 3, done.stdout)
        self.assertEqual([os.path.isdir(p) for p in kept], [True] * 3)
        self.assertEqual(self.listed().count('worktree '), 1 + len(kept))

    def test_the_cleanup_outside_a_repository_removes_nothing_and_does_not_fail(self):
        nowhere = os.path.realpath(tempfile.mkdtemp(prefix='swt-norepo-'))
        self.made.append(nowhere)
        gone = self._left_by_dead_runs()
        with mock.patch.object(
            main,
            '_git',
            lambda args, check=True: subprocess.run(
                ['git', '-C', nowhere, *args], capture_output=True, text=True
            ),
        ):
            attach.clear_project_worktrees()
        self.assertEqual([os.path.isdir(p) for p in gone], [True] * 3)

    def test_any_other_failure_keeps_gits_own_words(self):
        self.assertEqual(
            attach.reason('fatal: not a valid object name'), 'fatal: not a valid object name'
        )


if __name__ == '__main__':  # pragma: no cover
    unittest.main()
