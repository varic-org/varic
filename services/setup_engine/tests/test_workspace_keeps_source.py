"""Setup's throwaway copy keeps the project's own source (2026-12-12, uat).

A box checks a project out as a worktree of its mirror, so the checkout's `.git` is a FILE.
`_Workspace` only knew a `.git` directory, fell back to a copy, and the copy skipped every
folder named `build`/`dist`/`target` -- including the tracked
`frontend/packages/marvin-icons/build/index.mjs`. The agent then asked the person to restore a
file that was on GitHub all along.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_workspace_keeps_source -v
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest

from setup_engine import agent as setup_agent
from setup_engine.home_harness import isolate_home

SOURCE = os.path.join('pkg', 'icons', 'build', 'index.mjs')


def _git(*args, cwd):
    subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True)


def _write(root, rel, text='x'):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as fh:
        fh.write(text)


class KeepsSourceTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.base, True)
        self.repo = os.path.join(self.base, 'repo')
        os.makedirs(self.repo)
        _git('init', '-q', '-b', 'master', cwd=self.repo)
        _write(self.repo, SOURCE, 'export default 1')
        _write(self.repo, 'package.json', '{}')
        _git('add', '-A', cwd=self.repo)
        _git('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'i', cwd=self.repo)

    def _workspace(self, repo):
        ws = setup_agent._Workspace(repo, self.base)
        self.addCleanup(ws.close)
        return ws

    def test_a_box_checkout_with_a_git_file_is_a_worktree_with_its_build_folder(self):
        mirror = os.path.join(self.base, 'mirror.git')
        _git('clone', '-q', '--mirror', self.repo, mirror, cwd=self.base)
        checkout = os.path.join(self.base, 'checkout')
        _git('worktree', 'add', '-q', '--detach', checkout, 'master', cwd=mirror)
        self.assertTrue(os.path.isfile(os.path.join(checkout, '.git')))
        ws = self._workspace(checkout)
        self.assertTrue(ws._worktree)
        self.assertTrue(os.path.isfile(os.path.join(ws.path, SOURCE)))

    def test_the_copy_keeps_a_tracked_build_folder_and_skips_rebuilt_ones(self):
        _write(self.repo, os.path.join('node_modules', 'a', 'index.js'))
        _write(self.repo, os.path.join('pkg', 'icons', 'dist', 'out.js'))
        dest = os.path.join(self.base, 'copy')
        shutil.copytree(self.repo, dest, ignore=setup_agent._rebuilt(self.repo))
        self.assertTrue(os.path.isfile(os.path.join(dest, SOURCE)))
        self.assertFalse(os.path.exists(os.path.join(dest, 'node_modules')))
        self.assertFalse(os.path.exists(os.path.join(dest, 'pkg', 'icons', 'dist')))

    def test_a_folder_that_is_no_git_repo_still_skips_build_output(self):
        plain = os.path.join(self.base, 'plain')
        _write(plain, os.path.join('build', 'out.js'))
        _write(plain, 'package.json', '{}')
        ws = self._workspace(plain)
        self.assertFalse(ws._worktree)
        self.assertTrue(os.path.isfile(os.path.join(ws.path, 'package.json')))
        self.assertFalse(os.path.exists(os.path.join(ws.path, 'build')))


if __name__ == '__main__':
    unittest.main()
