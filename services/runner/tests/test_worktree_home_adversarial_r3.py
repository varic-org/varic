"""Round-3 adversarial cases for worktree_home (bughunter). Each test states what a user
needs; a red test is a live bug.

Run: cd services && python3 -m pytest -q runner/tests/test_worktree_home_adversarial_r3.py
"""

import os
import shutil
import threading
import unittest
from unittest import mock

from runner import main
from runner.tests.test_worktree_home import Base, git, write
from runner.tests.test_worktree_home_commit import MODEL, REJECT, TICKET, hook

fastpath = main._fastpath_mod


class Round3(Base):
    def test_a_hook_rejection_is_the_ais_even_when_the_runner_runs_under_a_git_process(self):
        """A runner whose env carries GIT_TRACE2_PARENT_SID (started from a git hook/alias,
        a supervisor that ran under git) gets every top-level event with a '/' in its sid:
        the filter drops them all and every lint failure reads 'no evidence' -> infra."""
        hook(self.repo, 'pre-commit', REJECT)
        wt = self.worktree()
        write(f'{wt}/a.txt', 'edited\n', 0o644)
        with mock.patch.dict(os.environ, {'GIT_TRACE2_PARENT_SID': 'outer-sid'}):
            _head, kind, name, _out = main._worktree_home.commit(wt, ['feat: x'])
        self.assertEqual((kind, name), ('agent', 'pre-commit'))

    def test_two_cells_starting_together_both_get_a_worktree_path(self):
        """--max-concurrency>1: same-project cells run as threads of ONE process. The spare
        link is named by pid only, so two threads making the first link collide."""
        os.makedirs(f'{self.repo}/node_modules/.bin', exist_ok=True)
        shutil.rmtree(main._worktree_home.home(self.repo), ignore_errors=True)
        errors = []
        barrier = threading.Barrier(16)

        def cell(n):
            barrier.wait()
            try:
                main._worktree_home.path(f'varic-worktree-{n}', self.repo)
            except Exception as exc:  # noqa: BLE001
                errors.append(repr(exc))

        threads = [threading.Thread(target=cell, args=(n,)) for n in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])

    def test_a_directory_left_where_the_link_goes_does_not_wedge_every_run(self):
        """Something made <home>/node_modules a real directory (an `npm install` run one level
        up, a tool's cache): os.replace over a directory raises -> every later run crashes."""
        os.makedirs(f'{self.repo}/node_modules/.bin', exist_ok=True)
        os.makedirs(f'{main._worktree_home.home(self.repo)}/node_modules/x', exist_ok=True)
        main._worktree_home.path('varic-worktree-9', self.repo)

    def test_a_fast_path_edit_that_changes_nothing_falls_back_not_infra(self):
        """The fast path's ops applied but left the tree as it was: 'nothing to commit'. That
        used to fall back to the agent loop; now it is BLOCKED infra 'the AI edited files but
        they could not be committed — not retried'."""
        wt = self.worktree()
        with (
            mock.patch.object(main, 'run_model', return_value=mock.Mock(lines=[])),
            mock.patch.object(main, 'assistant_text_for', return_value='ops'),
            mock.patch.object(main, '_metrics_for', return_value={}),
            mock.patch.object(main._degenerate, 'answer_failure', return_value=''),
            mock.patch.object(fastpath, '_parse_fast_path_ops', return_value=[{'op': 'x'}]),
            mock.patch.object(fastpath, '_apply_fast_path_ops', return_value=True),
        ):
            res = fastpath._run_fast_path(TICKET, wt, [], MODEL, {})
        self.assertIsNone(res, res and res.notes)

    def test_the_fix_worker_gets_the_hooks_tools_on_path(self):
        """_fix_attempt tells the AI to `git commit --amend` (hooks run) but builds its env
        without worktree_home.env: husky 9 only adds the worktree's own node_modules/.bin, so
        a hook's bare `lint-staged` exits 127 and the fix is never committed."""
        wt = self.worktree()
        seen = {}

        def run_model(**kw):
            seen['PATH'] = kw['base_env']['PATH']

        with mock.patch.object(main, 'run_model', run_model):
            main._fix_attempt(TICKET, ['lint'], wt, '', '', MODEL)
        bin_dir = os.path.join(main._worktree_home.home(self.repo), 'node_modules', '.bin')
        self.assertIn(bin_dir, seen['PATH'].split(os.pathsep))

    def test_a_subproject_hook_resolves_its_subprojects_tools(self):
        """Root .husky + deps only in frontend/ (no root package.json install): the warm-up
        installs frontend/node_modules, but only the ROOT node_modules is linked, so a hook's
        `cd frontend && <tool>` finds nothing in the worktree -> fails as if the AI broke it."""
        write(f'{self.repo}/frontend/package.json', '{"name": "fe"}', 0o644)
        write(f'{self.repo}/frontend/node_modules/.bin/lint-staged', '#!/bin/sh\nexit 0\n')
        hook(self.repo, 'pre-commit', 'cd frontend && lint-staged\n')
        wt = self.worktree()
        write(f'{wt}/a.txt', 'edited\n', 0o644)
        head, kind, name, out = main._worktree_home.commit(wt, ['feat: x'])
        self.assertTrue(head, (kind, name, out))

    def test_the_ai_message_with_a_longer_key_still_gets_the_trailer(self):
        """`key not in message` is a substring test: key PROJ-1 is 'in' "fix: PROJ-12 ...",
        so the trailer is skipped and the commit carries the wrong ticket."""
        hook(self.repo, 'commit-msg', 'grep -q "^fix" "$1" || exit 1\n')
        wt = self.worktree()
        write(f'{wt}/a.txt', 'edited\n', 0o644)
        head, *_ = main._worktree_home.commit(wt, ['PROJ-1 x', 'fix: see PROJ-12'], 'PROJ-1')
        self.assertTrue(head)
        self.assertIn('Refs: PROJ-1\n', git(wt, 'log', '-1', '--format=%B').stdout)


if __name__ == '__main__':
    unittest.main()
