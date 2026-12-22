"""A chat's saved steps: each turn's changes are one commit whose patches travel with it, a step
is undone with a new commit, and a new chat forks from its workstream's branch. The same script
runs in the sandbox's git container.

Run from services/:
    python -m unittest agents_core.tests.test_agents_steps -v
"""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agents_core import sandbox, worktree_git, worktrees

from .test_agents_worktrees import READY, commit, git

NAME = '5-1'


class StepTests(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp()).resolve()
        git(self.repo, 'init', '-q', '-b', 'main')
        self.repo.joinpath('a.txt').write_text('a\n')
        git(self.repo, 'add', '.')
        commit(self.repo, 'base')
        self.tree = self.repo / worktree_git.DIR / NAME

    def enter(self, *start):
        worktree_git.enter(self.repo, NAME, str(self.repo), *start)

    def edit(self, text, message, name='a.txt'):
        self.tree.joinpath(name).write_text(text)
        return worktree_git.step(self.repo, NAME, message)

    def test_a_step_carries_its_patch_and_all_the_chat_changed(self):
        self.enter()
        base = git(self.repo, 'rev-parse', 'HEAD').strip()
        self.assertEqual(worktree_git.step(self.repo, NAME, 'nothing'), {})
        one = self.edit('a\nb\n', 'add b')
        two = self.edit('a\nb\nc\n', 'add c')
        self.assertEqual((one['before'], two['before']), (base, one['after']))
        [f] = two['files']
        self.assertEqual(
            (f['path'], f['additions'], f['deletions'], f['cut']), ('a.txt', 1, 0, False)
        )
        self.assertTrue(f['patch'].startswith('diff --git ') and '+c' in f['patch'])
        self.assertNotIn('+b', f['patch'])
        whole = two['all']
        self.assertEqual(
            (whole['before'], whole['after'], whole['additions']), (base, two['after'], 2)
        )
        self.assertTrue('+b' in whole['files'][0]['patch'] and '+c' in whole['files'][0]['patch'])
        self.assertEqual(git(self.tree, 'log', '-1', '--format=%s').strip(), 'add c')

    def test_each_file_has_its_own_patch_whatever_its_name(self):
        self.enter()
        self.tree.joinpath('new file.txt').write_text('n\n')
        self.tree.joinpath('bin.dat').write_bytes(b'\x00\x01\x02')
        made = self.edit('z\n', 'three')
        by = {f['path']: f for f in made['files']}
        self.assertEqual(sorted(by), ['a.txt', 'bin.dat', 'new file.txt'])
        self.assertIn('+n', by['new file.txt']['patch'])
        self.assertNotIn('+n', by['a.txt']['patch'])
        self.assertTrue(by['bin.dat']['binary'])

    def test_a_patch_over_the_cap_is_cut_and_the_rest_are_kept(self):
        self.enter()
        self.tree.joinpath('big.txt').write_text('x' * 500 + '\n')
        with patch.object(worktree_git, 'FILE_CAP', 400):
            made = self.edit('a\nb\n', 'big')
        by = {f['path']: f for f in made['files']}
        self.assertEqual((by['big.txt']['patch'], by['big.txt']['cut']), ('', True))
        self.assertEqual(by['big.txt']['additions'], 1)
        self.assertTrue(by['a.txt']['patch'] and not by['a.txt']['cut'])

    def test_past_the_total_no_more_patches_are_kept(self):
        self.enter()
        self.tree.joinpath('b.txt').write_text('b\n')
        with patch.object(worktree_git, 'TOTAL_CAP', 150):
            made = self.edit('a\nb\n', 'two')
        self.assertEqual([f['cut'] for f in made['files']], [False, True])

    def test_a_step_is_undone_with_a_new_commit_and_a_conflict_leaves_nothing_half_done(self):
        self.enter()
        one = self.edit('a\nb\n', 'add b')
        two = self.edit('a\nB\n', 'change b')
        refused = worktree_git.undo(self.repo, NAME, one['before'], one['after'], 'Revert: add b')
        self.assertEqual(refused, {'refused': worktree_git.CONFLICT})
        self.assertEqual(git(self.tree, 'status', '--porcelain'), '')
        undone = worktree_git.undo(self.repo, NAME, two['before'], two['after'], 'Revert: change b')
        self.assertEqual(self.tree.joinpath('a.txt').read_text(), 'a\nb\n')
        self.assertEqual(undone['before'], two['after'])
        self.assertIn('-B', undone['files'][0]['patch'])
        self.assertEqual(undone['all']['additions'], 1)
        nxt = self.edit('a\nb\nc\n', 'add c')
        self.assertEqual(nxt['before'], undone['after'])

    def test_a_link_to_the_projects_dependencies_is_never_part_of_a_step(self):
        self.repo.joinpath('node_modules').mkdir()
        self.repo.joinpath('.gitignore').write_text('node_modules/\n')
        git(self.repo, 'add', '.gitignore')
        commit(self.repo, 'ignore')
        self.enter()
        self.tree.joinpath('node_modules').symlink_to(self.repo / 'node_modules')
        self.tree.joinpath('b.txt').symlink_to('a.txt')
        one = self.edit('a\nb\n', 'add b')
        self.assertEqual(sorted(f['path'] for f in one['files']), ['a.txt', 'b.txt'])
        self.assertEqual(git(self.tree, 'ls-files').split(), ['.gitignore', 'a.txt', 'b.txt'])
        self.edit('a\nb\nc\n', 'add c')
        self.assertNotIn('node_modules', self.repo.joinpath('.git', 'info', 'exclude').read_text())

    def test_what_tools_leave_behind_is_never_part_of_a_step_unless_the_project_tracks_it(self):
        self.repo.joinpath('kept.pyc').write_text('tracked on purpose\n')
        git(self.repo, 'add', '-f', 'kept.pyc')
        commit(self.repo, 'a tracked one')
        self.enter()
        for junk in ('__pycache__/a.cpython-313.pyc', 'pkg/__pycache__/b.pyc', '.pytest_cache/v', 'node_modules/x/i.js', '.DS_Store'):  # fmt: skip
            self.tree.joinpath(junk).parent.mkdir(parents=True, exist_ok=True)
            self.tree.joinpath(junk).write_text('x')
        self.tree.joinpath('kept.pyc').write_text('changed\n')
        one = self.edit('a\nb\n', 'add b')
        self.assertEqual(sorted(f['path'] for f in one['files']), ['a.txt', 'kept.pyc'])
        self.assertEqual(git(self.tree, 'ls-files').split(), ['a.txt', 'kept.pyc'])
        # left out for this chat alone: the person's own checkout is told nothing
        self.assertNotIn('node_modules', self.repo.joinpath('.git', 'info', 'exclude').read_text())
        undone = worktree_git.undo(self.repo, NAME, one['before'], one['after'], 'Revert')
        self.assertEqual(sorted(f['path'] for f in undone['files']), ['a.txt', 'kept.pyc'])

    def test_a_repository_made_inside_the_worktree_is_saved_as_its_files(self):
        self.enter()
        app = self.tree / 'app'
        app.mkdir()
        git(app, 'init', '-q', '-b', 'main')
        app.joinpath('main.py').write_text('print(1)\n')
        git(app, 'add', '.')
        commit(app, 'scaffold')
        one = self.edit('a\nb\n', 'make an app')
        self.assertEqual(sorted(f['path'] for f in one['files']), ['a.txt', 'app/main.py'])
        self.assertFalse(app.joinpath('.git').exists())
        app.joinpath('main.py').write_text('print(2)\n')
        two = self.edit('a\nb\n', 'change it')
        self.assertEqual([f['path'] for f in two['files']], ['app/main.py'])

    def test_a_repository_with_no_commit_made_inside_the_worktree_never_stops_steps_saving(self):
        self.enter()
        deep = self.tree / 'pkg' / 'app'
        deep.mkdir(parents=True)
        git(deep, 'init', '-q', '-b', 'main')
        deep.joinpath('main.py').write_text('print(1)\n')
        one = self.edit('a\nb\n', 'make an app')
        self.assertEqual(sorted(f['path'] for f in one['files']), ['a.txt', 'pkg/app/main.py'])
        self.assertTrue(self.edit('a\nb\nc\n', 'next')['files'])

    def test_a_step_already_undone_by_hand_refuses_an_undo_and_leaves_nothing_half_done(self):
        self.enter()
        one = self.edit('a\nb\n', 'add b')
        self.edit('a\n', 'take b out again')
        refused = worktree_git.undo(self.repo, NAME, one['before'], one['after'], 'Revert')
        self.assertEqual(refused, {'refused': worktree_git.GONE})
        self.assertEqual(git(self.tree, 'status', '--porcelain'), '')
        self.assertTrue(self.edit('a\nc\n', 'add c')['files'])

    def test_unsaved_changes_refuse_an_undo(self):
        self.enter()
        one = self.edit('a\nb\n', 'add b')
        self.tree.joinpath('a.txt').write_text('dirty\n')
        refused = worktree_git.undo(self.repo, NAME, one['before'], one['after'], 'Revert')
        self.assertEqual(refused, {'refused': worktree_git.DIRTY})

    def test_a_new_chat_forks_from_its_workstreams_branch_when_there_is_one(self):
        git(self.repo, 'checkout', '-q', '-b', 'mine')
        commit(self.repo, 'on mine')
        mine = git(self.repo, 'rev-parse', 'HEAD').strip()
        git(self.repo, 'checkout', '-q', 'main')
        self.enter('mine', 'main')
        self.assertEqual(git(self.tree, 'rev-parse', 'HEAD').strip(), mine)
        self.assertEqual(git(self.repo, 'rev-parse', 'mine').strip(), mine)
        self.assertEqual(git(self.repo, 'symbolic-ref', '--short', 'HEAD').strip(), 'main')

    def test_with_no_such_branch_yet_it_forks_from_the_target_then_head(self):
        git(self.repo, 'checkout', '-q', '-b', 'release')
        commit(self.repo, 'on release')
        release = git(self.repo, 'rev-parse', 'HEAD').strip()
        git(self.repo, 'checkout', '-q', 'main')
        self.enter('feat/new', 'release')
        self.assertEqual(git(self.tree, 'rev-parse', 'HEAD').strip(), release)
        worktree_git.enter(self.repo, '5-2', str(self.repo), 'feat/new', 'gone')
        self.assertEqual(git(self.repo / worktree_git.DIR / '5-2', 'rev-parse', 'HEAD'),
                         git(self.repo, 'rev-parse', 'main'))  # fmt: skip

    def test_a_branch_only_on_origin_or_ahead_there_is_the_start(self):
        tip = git(self.repo, 'rev-parse', 'HEAD').strip()
        git(self.repo, 'update-ref', 'refs/remotes/origin/theirs', tip)
        git(self.repo, 'branch', 'behind', tip)
        git(self.repo, 'checkout', '-q', '-b', 'tmp')
        commit(self.repo, 'newer')
        newer = git(self.repo, 'rev-parse', 'HEAD').strip()
        git(self.repo, 'update-ref', 'refs/remotes/origin/behind', newer)
        self.assertEqual(worktree_git._start(self.repo, ['theirs']), 'refs/remotes/origin/theirs')
        self.assertEqual(worktree_git._start(self.repo, ['behind']), 'refs/remotes/origin/behind')
        git(self.repo, 'update-ref', 'refs/remotes/origin/tmp', tip)
        self.assertEqual(worktree_git._start(self.repo, ['tmp']), 'refs/heads/tmp')


class BoxedStepTests(unittest.TestCase):
    """The sandbox's git container is given only the script on stdin: stood in for here by a
    plain python given exactly that, so a step that needs anything else fails."""

    def test_a_sandboxed_chats_step_is_saved_by_the_script_in_the_container(self):
        repo = Path(tempfile.mkdtemp()).resolve()
        git(repo, 'init', '-q', '-b', 'main')
        commit(repo, 'base')
        worktree_git.enter(repo, NAME, str(repo))
        tree = repo / worktree_git.DIR / NAME
        tree.joinpath('a.txt').write_text('a\n')
        seen, real = [], subprocess.run

        def container(argv, **kw):
            seen.append(argv)
            at = argv.index('python3')
            inner = [str(repo) if a == sandbox.WORK else a for a in argv[at + 3 :]]
            return real([sys.executable, '-I', '-', *inner], input=kw['input'],
                                  capture_output=True, encoding='utf-8', cwd=tempfile.mkdtemp())  # fmt: skip

        rt = SimpleNamespace(bin='docker', name='docker')
        with (
            patch.object(sandbox, 'runtime', return_value=rt),
            patch.object(sandbox, 'has_image', return_value=True),
            patch.object(worktrees.subprocess, 'run', side_effect=container),
            patch.object(worktree_git, 'git', side_effect=AssertionError('git ran on the host')),
        ):
            made = worktrees.step(repo, tree, 'add a', boxed=True)
            undone = worktrees.undo(repo, tree, made['before'], made['after'], 'Revert: add a',
                                    boxed=True)  # fmt: skip
        self.assertEqual(seen[0][-4:], ['step', sandbox.WORK, NAME, 'add a'])
        self.assertIn('none', seen[0])
        self.assertIn('+a', made['files'][0]['patch'])
        self.assertEqual(made['all']['additions'], 1)
        self.assertEqual(undone['all']['files'], [])
        self.assertFalse(tree.joinpath('a.txt').exists())


@unittest.skipUnless(READY, 'needs a running container runtime with the agent image')
class RealBoxStepTests(unittest.TestCase):
    def test_in_the_real_sandbox_a_chat_forks_from_its_branch_and_saves_and_undoes_a_step(self):
        repo = Path(tempfile.mkdtemp(dir=Path.home())).resolve()
        self.addCleanup(shutil.rmtree, repo, ignore_errors=True)
        git(repo, 'init', '-q', '-b', 'main')
        commit(repo, 'base')
        git(repo, 'checkout', '-q', '-b', 'mine')
        commit(repo, 'on mine')
        mine = git(repo, 'rev-parse', 'HEAD').strip()
        git(repo, 'checkout', '-q', 'main')
        with patch.object(worktree_git, 'git', side_effect=AssertionError('git ran on the host')):
            tree = worktrees.enter(repo, NAME, boxed=True, start=['mine', 'main'])
            tree.joinpath('a.txt').write_text('a\n')
            made = worktrees.step(repo, tree, 'add a', boxed=True)
            undone = worktrees.undo(repo, tree, made['before'], made['after'], 'Revert: add a',
                                    boxed=True)  # fmt: skip
        self.assertEqual((made['before'], made['all']['before']), (mine, mine))
        self.assertIn('+a', made['files'][0]['patch'])
        self.assertEqual(undone['all']['files'], [])
        self.assertEqual(
            git(repo, 'log', '-1', '--format=%s', f'varic/{NAME}').strip(), 'Revert: add a'
        )


if __name__ == '__main__':
    unittest.main()
