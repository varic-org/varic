"""Round-2 adversarial cases for worktree_home (bughunter). Each test states the behaviour a
user needs; a red test is a live bug in the repo-level hooks design.

Run: cd services && python3 -m pytest -q runner/tests/test_worktree_home_adversarial_r2.py
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from runner import main
from runner.tests.test_worktree_home import forget_homes

RAN = 'echo "$1" >> "$(git rev-parse --git-common-dir)/hook-ran"\n'
# husky 9's real .husky/_/h: runs `<hooksPath>/../<hook>` -- the CLONE's tracked hook once
# hooksPath is absolute, whatever the worktree's branch says.
H = 'n=$(basename "$0")\ns=$(dirname "$(dirname "$0")")/$n\n[ ! -f "$s" ] && exit 0\nsh -e "$s" "$@"\n'
WRAP = '#!/usr/bin/env sh\n. "$(dirname "$0")/h"\n'
COMMITLINT = 'grep -qE "^(feat|fix|chore|docs|refactor|test)(\\(.+\\))?: " "$1" || { echo "subject must be type: subject" >&2; exit 1; }\n'


def git(cwd, *args, check=True):
    return subprocess.run(['git', '-C', cwd, '-c', 'user.email=t@t', '-c', 'user.name=t', *args],
                          capture_output=True, text=True, check=check)  # fmt: skip


def _write(path, text, mode=0o755):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text)
    os.chmod(path, mode)


def _husky9_clone(hooks):
    """A clone after `npm install` ran husky 9's prepare: hooksPath=.husky/_, `_` gitignored."""
    d = os.path.realpath(tempfile.mkdtemp(prefix='wtr2-'))
    git(d, 'init', '-q', '-b', 'main')
    _write(f'{d}/.gitignore', 'node_modules\n.husky/_\n', 0o644)
    _write(f'{d}/a.txt', '1\n', 0o644)
    for name, body in hooks.items():
        _write(f'{d}/.husky/{name}', body)
    git(d, 'add', '-A')
    git(d, 'commit', '-qm', 'feat: base', '--no-verify')
    _write(f'{d}/.husky/_/h', H)
    for name in ('pre-commit', 'commit-msg'):
        _write(f'{d}/.husky/_/{name}', WRAP)
    git(d, 'config', 'core.hooksPath', '.husky/_')
    return d


class Round2(unittest.TestCase):
    def clone(self, hooks):
        d = _husky9_clone(hooks)
        self.addCleanup(shutil.rmtree, d, True)
        self.addCleanup(forget_homes, d)
        return d

    def wt(self, clone, name, branch):
        wt = main._worktree_home.path(name, clone)
        git(clone, 'worktree', 'add', '-q', '-b', branch, wt, 'HEAD')
        main._worktree_home.prepare(wt)  # R3: the runner copies the clone's helper in
        return wt

    def test_runner_commit_on_behalf_under_commitlint_is_not_blamed_on_the_ai(self):
        """husky 9 + commitlint: the runner's `<KEY> <title>` is refused. ADAPTED (R3, user
        decision 1): the runner retries with the AI's own message plus a `Refs: KEY` trailer;
        with no AI message the AI is asked for one ("rejected the message"), never told it broke
        the code."""
        clone = self.clone({'commit-msg': COMMITLINT})
        wt = self.wt(clone, 'varic-worktree-1', 's1')
        _write(f'{wt}/a.txt', '2\n', 0o644)
        ticket = {'id': 'T-1', 'title': 'Add login', '_commit_prefix': 'PROJ-1'}
        head, why = main._commit_uncommitted_work(wt, ticket)
        self.assertEqual(head, '')
        self.assertIn('rejected the message', why[1])
        head, why = main._commit_uncommitted_work(wt, ticket, 'feat: add login')
        self.assertTrue(head, why)
        self.assertIn('Refs: PROJ-1', git(wt, 'log', '-1', '--format=%B').stdout)

    def test_the_worktrees_own_hook_runs_not_the_clones(self):
        """The stream branch changed .husky/pre-commit; a commit in its worktree must run the
        branch's hook (as on a laptop). Absolute hooksPath runs the clone's checked-out copy."""
        clone = self.clone({'pre-commit': RAN.replace('"$1"', 'clone-hook')})
        wt = self.wt(clone, 'varic-worktree-2', 's2')
        _write(f'{wt}/.husky/pre-commit', RAN.replace('"$1"', 'branch-hook'))
        git(wt, 'commit', '-qam', 'feat: change hook', '--no-verify')
        _write(f'{wt}/a.txt', '3\n', 0o644)
        git(wt, 'commit', '-qam', 'feat: x')
        with open(f'{clone}/.git/hook-ran') as f:
            self.assertIn('branch-hook', f.read())

    def test_an_agents_npm_install_in_one_worktree_does_not_unhook_the_others(self):
        """husky's prepare (`git config core.hooksPath .husky/_`) run by an agent's own
        `npm install` in worktree A writes the SHARED config: worktree B's hooks vanish."""
        clone = self.clone({'pre-commit': RAN.replace('"$1"', 'ran')})
        a = self.wt(clone, 'varic-worktree-3', 's3')
        b = self.wt(clone, 'varic-worktree-4', 's4')
        git(a, 'config', 'core.hooksPath', '.husky/_')  # what husky's prepare does, run in A
        _write(f'{b}/a.txt', '4\n', 0o644)
        git(b, 'commit', '-qam', 'feat: b')
        self.assertTrue(os.path.exists(f'{clone}/.git/hook-ran'), "B's commit ran no hook")

    def test_a_dead_units_worktree_does_not_wedge_the_next_unit(self):
        """ADAPTED (R3: worktrees are back in /tmp, lost with the dead unit's PrivateTmp, so
        its directory is gone and only the registration is left). Box: one unit per unit of work, VARIC_TAG=-w<id>, shared clone, PrivateTmp. A unit
        killed mid-run used to lose its /tmp worktree with its PrivateTmp (prune deregistered
        it). Now it persists in the clone holding the stream branch, and the next unit (new tag)
        sweeps only its own tag: `worktree add` refuses the branch forever."""
        clone = self.clone({})
        dead = self.wt(clone, 'varic-worktree-w1-5', 'stream-9')
        # R3 fix 11: runner worktrees are locked against other units' prune; the dead unit's
        # lock names its tag and a pid that no longer runs.
        git(clone, 'worktree', 'unlock', dead)
        git(clone, 'worktree', 'lock', '--reason', 'varic tag=-w1 pid=999999', dead)
        shutil.rmtree(dead)
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(clone)
        with mock.patch.dict(os.environ, {'VARIC_TAG': '-w2'}):
            new = main._worktree_home.path('varic-worktree-w2-6', clone)
            git(clone, 'worktree', 'prune')
            main._attach_mod.clear_stale_runner_worktrees('stream-9', new)
            add = git(clone, 'worktree', 'add', '-q', new, 'stream-9', check=False)
        self.assertEqual(add.returncode, 0, add.stderr)

    def test_a_hook_in_dot_git_hooks_rejecting_is_the_ais(self):
        """lefthook / simple-git-hooks / pre-commit (python) install into .git/hooks with no
        core.hooksPath. Their rejection is still the repo's hook's verdict on the AI's change."""
        clone = self.clone({})
        git(clone, 'config', '--unset', 'core.hooksPath')
        _write(
            f'{clone}/.git/hooks/pre-commit',
            '#!/bin/sh\necho "ruff: E501 line too long" >&2\nexit 1\n',
        )
        wt = self.wt(clone, 'varic-worktree-7', 's7')
        _write(f'{wt}/a.txt', '5\n', 0o644)
        _head, why = main._commit_uncommitted_work(wt, {'id': 'T-1', 'title': 'x'})
        self.assertEqual(why[0], 'agent', why)  # ADAPTED: read from trace2, not the wording
        self.assertIn('E501', why[1])

    def test_an_ai_caused_module_not_found_is_the_ais(self):
        """A pre-commit build/test the AI broke (`Module not found: Can't resolve './Logn'`)
        is the AI's to fix, not a machine fault."""
        clone = self.clone({})
        why = "ERROR in ./src/App.tsx\nModule not found: Error: Can't resolve './Logn'"
        hook = [{'event': 'child_start', 'child_id': 0, 'child_class': 'hook', 'hook_name': 'pre-commit'},
                {'event': 'child_exit', 'child_id': 0, 'code': 1}]  # fmt: skip
        self.assertEqual(main._worktree_home._classify(hook, 1, why, clone)[0], 'agent')


if __name__ == '__main__':
    unittest.main()
