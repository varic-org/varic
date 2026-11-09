"""A setup worktree the app was quit under is cleaned up next time (Run 2, 2026-09-28).

Cmd+Q left `/var/folders/.../varic-setup-1nnxho0s` (554 MB) registered in the person's repo, and
a relaunch did not remove it. Only OUR worktrees go: named `varic-setup-*` in this machine's temp
folder. A worktree the person made themselves is never touched.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_workspace_leftovers -v
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import unittest

from setup_engine import agent as setup_agent
from setup_engine.home_harness import isolate_home


def _git(repo, *args):
    return subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True, check=True)


class Leftovers(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.repo, True)
        _git(self.repo, 'init', '-q')
        with open(os.path.join(self.repo, 'a.txt'), 'w') as fh:
            fh.write('a')
        _git(self.repo, 'add', '-A')
        _git(self.repo, '-c', 'user.email=o@x.test', '-c', 'user.name=o', 'commit', '-q', '-m', 's')

    def worktrees(self):
        out = _git(self.repo, 'worktree', 'list', '--porcelain').stdout
        return [
            os.path.realpath(line[9:]) for line in out.splitlines() if line.startswith('worktree ')
        ]

    def test_a_leaked_setup_worktree_is_removed_and_the_persons_own_is_kept(self):
        leaked = setup_agent._Workspace(self.repo)  # never closed: the app was quit under it
        mine = tempfile.mkdtemp(prefix='my-feature-')
        os.rmdir(mine)
        _git(self.repo, 'worktree', 'add', '--detach', mine, 'HEAD')
        self.addCleanup(shutil.rmtree, mine, True)

        gone = setup_agent.prune_leftovers(self.repo)

        self.assertEqual([os.path.realpath(g) for g in gone], [os.path.realpath(leaked.path)])
        self.assertFalse(os.path.exists(leaked.path))
        self.assertNotIn(os.path.realpath(leaked.path), self.worktrees())
        self.assertIn(os.path.realpath(mine), self.worktrees())

    def test_closing_a_workspace_unregisters_it_at_once(self):
        ws = setup_agent._Workspace(self.repo)
        with open(os.path.join(ws.path, 'big.bin'), 'wb') as fh:
            fh.write(b'0' * 1024)
        started = time.monotonic()
        ws.close()
        self.assertLess(time.monotonic() - started, 5)
        self.assertFalse(os.path.exists(ws.path))
        self.assertNotIn(os.path.realpath(ws.path), self.worktrees())


if __name__ == '__main__':
    unittest.main()
