"""Adversarial cases for the runner's worktree hooks (bughunter).

Each test encodes a repo shape whose commits must NOT fail in a runner worktree.
Adapted to the repo-level design (worktree_home): `prepare(wt, clone)` is gone, so each case
now makes a worktree the runner's way (inside the clone, hooksPath made absolute) and asserts
a commit there succeeds -- the same "not blocked" intent.
Run: cd services && python3 -m pytest -q runner/tests/test_worktree_deps_adversarial.py
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from runner import main
from runner.tests.test_worktree_home import forget_homes

# What husky 9.1.7's index.js writes to .husky/_/husky.sh: a deprecation stub whose TEXT
# quotes the old `. "$(dirname -- "$0")/_/husky.sh"` line.
HUSKY9_STUB = (
    'echo "husky - DEPRECATED\\n\\nPlease remove the following two lines from $0:\\n\\n'
    '#!/usr/bin/env sh\\n. \\"\\$(dirname -- \\"\\$0\\")/_/husky.sh\\"\\n\\n'
    'They WILL FAIL in v10.0.0\\n"'
)
HUSKY9_PREPARE = r"""
const fs = require('fs'); const cp = require('child_process');
cp.execFileSync('git', ['config', 'core.hooksPath', '.husky/_']);
fs.mkdirSync('.husky/_', {recursive: true});
fs.writeFileSync('.husky/_/.gitignore', '*');
fs.writeFileSync('.husky/_/h', '#!/usr/bin/env sh\nn=$(basename "$0")\ns=$(dirname "$(dirname "$0")")/$n\n[ ! -f "$s" ] && exit 0\nsh -e "$s" "$@"\n', {mode: 0o755});
fs.writeFileSync('.husky/_/pre-commit', '#!/usr/bin/env sh\n. "$(dirname "$0")/h"', {mode: 0o755});
fs.writeFileSync('.husky/_/husky.sh', process.env.STUB);
"""


RAN = 'echo ran >> "$(git rev-parse --git-common-dir)/hook-ran"\n'


def git(cwd, *args):
    return subprocess.run(['git', '-C', cwd, '-c', 'user.email=t@t', '-c', 'user.name=t', *args],
                          capture_output=True, text=True, check=True)  # fmt: skip


def _commits_in_a_runner_worktree(clone, env=None):
    """(ok, why): a worktree made the runner's way, an edit committed in it."""
    wt = main._worktree_home.path('varic-worktree-1', clone)
    git(clone, 'worktree', 'add', '-q', wt, '-b', 'w1')
    main._worktree_home.prepare(wt)
    with open(os.path.join(wt, 'edit.txt'), 'w') as f:
        f.write('x\n')
    git(wt, 'add', '-A')
    done = subprocess.run(['git', '-C', wt, '-c', 'user.email=t@t', '-c', 'user.name=t',
                           'commit', '-qm', 'x'], capture_output=True, text=True, env=env)  # fmt: skip
    ran = os.path.exists(os.path.join(clone, '.git', 'hook-ran'))
    return done.returncode == 0 and ran, done.stderr or 'commit passed but its hook never ran'


class Adversarial(unittest.TestCase):
    def _tmp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.addCleanup(forget_homes, d)
        git(d, 'init', '-q')
        return d

    def _githooks_repo(self):
        d = self._tmp()
        os.mkdir(os.path.join(d, '.githooks'))
        hook = os.path.join(d, '.githooks', 'pre-commit')
        with open(hook, 'w') as f:
            f.write('#!/bin/sh\n' + RAN)
        os.chmod(hook, 0o755)
        git(d, 'add', '-A')
        git(d, 'commit', '-qm', 'base')
        git(d, 'config', 'core.hooksPath', '.githooks')  # plain hooks dir, no npm at all
        return d

    def test_non_npm_repo_with_hooks_dir_is_not_blocked(self):
        """A Python/Go repo (or a local-mode user checkout) with core.hooksPath=.githooks and
        no package.json: its hooks already run in a worktree. Must not BLOCK."""
        d = self._githooks_repo()
        ok, why = _commits_in_a_runner_worktree(d)
        self.assertTrue(ok, why)

    def test_hooks_dir_without_npm_installed_is_not_blocked(self):
        d = self._githooks_repo()
        # Adapted: PATH must still hold git (the commit needs it) and a shell; never npm.
        path = os.pathsep.join({os.path.dirname(shutil.which('git')), '/bin', '/usr/bin'})
        if shutil.which('npm', path=path):
            self.skipTest('npm sits beside git on this machine')
        ok, why = _commits_in_a_runner_worktree(d, {**os.environ, 'PATH': path})
        self.assertTrue(ok, why)

    def test_husky_v9_prepare_is_not_blocked(self):
        """husky 9 (hooksPath=.husky/_): _missing() reads the deprecation stub husky.sh as a
        hook that sources `_/husky.sh` and demands .husky/_/_/husky.sh -> BLOCKED."""
        d = self._tmp()
        os.makedirs(os.path.join(d, '.husky'))
        with open(os.path.join(d, '.husky', 'pre-commit'), 'w') as f:
            f.write(RAN)
        with open(os.path.join(d, 'prep.js'), 'w') as f:
            f.write(HUSKY9_PREPARE)
        with open(os.path.join(d, 'package.json'), 'w') as f:
            json.dump({'name': 'x', 'scripts': {'prepare': 'node prep.js'}}, f)
        with open(os.path.join(d, '.gitignore'), 'w') as f:
            f.write('node_modules\n.husky/_\n')
        git(d, 'add', '-A')
        git(d, 'commit', '-qm', 'base')
        env = {**os.environ, 'STUB': HUSKY9_STUB}
        subprocess.run(['npm', 'run', 'prepare'], cwd=d, capture_output=True, check=True, env=env)
        ok, why = _commits_in_a_runner_worktree(d)
        self.assertTrue(ok, why)


if __name__ == '__main__':
    unittest.main()
