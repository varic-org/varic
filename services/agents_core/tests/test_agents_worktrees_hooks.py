"""An agent's commit in its worktree runs the repo's own git hooks, as on a laptop.

A checkout whose `prepare` (husky) ran has a RELATIVE core.hooksPath in the shared config and
the hook helper (`.husky/_`, gitignored) only in the checkout. A worktree resolves the path to
its own copy (the branch's hooks), lacking the helper, so every commit failed. The helper is
copied in; the config is never written, nothing is linked (the worktree sits under the
checkout, so a hook's tools resolve from its node_modules).
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from agents_core import varic_tools, worktrees

RAN = 'echo ran >> "$(git rev-parse --git-common-dir)/hook-ran"\n'
HOOK = '#!/usr/bin/env sh\n. "$(dirname -- "$0")/_/husky.sh"\n' + RAN


def git(cwd, *args, check=True):
    return subprocess.run(
        ['git', '-C', str(cwd), '-c', 'user.email=t@t', '-c', 'user.name=t', *args],
        capture_output=True, text=True, check=check,
    )  # fmt: skip


class AgentWorktreeHooks(unittest.TestCase):
    def setUp(self):
        self.repo = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.repo, True)
        git(self.repo, 'init', '-q')
        (self.repo / '.gitignore').write_text('node_modules\n.husky/_\n')
        (self.repo / '.husky').mkdir()
        (self.repo / '.husky' / 'pre-commit').write_text(HOOK + 'node -e "require(\'fl\')"\n')
        os.chmod(self.repo / '.husky' / 'pre-commit', 0o755)
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-qm', 'base', '--no-verify')
        (self.repo / '.husky' / '_').mkdir()
        (self.repo / '.husky' / '_' / 'husky.sh').write_text('')
        (self.repo / 'node_modules' / 'fl').mkdir(parents=True)
        (self.repo / 'node_modules' / 'fl' / 'index.js').write_text('')

    def config(self):
        return (self.repo / '.git' / 'config').read_bytes()

    def commit(self, tree):
        tree.joinpath('a.txt').write_text('a')
        git(tree, 'add', '-A')
        return git(tree, 'commit', '-qm', 'x', check=False)

    def test_the_agents_commit_runs_the_branchs_hook_through_the_copied_helper(self):
        git(self.repo, 'config', 'core.hooksPath', '.husky')
        before = self.config()
        tree = worktrees.enter(self.repo, '5-1', boxed=False)
        self.assertEqual(self.config(), before, 'the repo config is never written')
        self.assertTrue((tree / '.husky' / '_' / 'husky.sh').exists(), 'helper copied')
        out = self.commit(tree)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue((self.repo / '.git' / 'hook-ran').exists())
        self.assertFalse(os.path.lexists(tree / 'node_modules'), 'nothing linked')

    def test_without_hooks_or_with_a_missing_dir_nothing_changes(self):
        before = self.config()
        worktrees.enter(self.repo, '5-2', boxed=False)
        self.assertEqual(self.config(), before)
        git(self.repo, 'config', 'core.hooksPath', 'nope')
        before = self.config()
        tree = worktrees.enter(self.repo, '5-3', boxed=False)
        self.assertEqual(self.config(), before)
        self.assertFalse((tree / 'nope').exists())

    def test_the_agent_is_told_never_to_skip_hooks(self):
        tool = next(
            t for t in varic_tools.GROUPS['pull_requests'] if t['name'] == 'open_pull_request'
        )
        self.assertIn('never with --no-verify', tool['description'])
        self.assertIn('fix what it reports in the code and commit again', tool['description'])
        self.assertIn("never by editing or disabling the repo's hook, lint", tool['description'])


if __name__ == '__main__':
    unittest.main()
