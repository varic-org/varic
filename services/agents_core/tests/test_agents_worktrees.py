import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agents_core import sandbox, worktree_git, worktrees


def git(cwd, *args):
    return subprocess.run(
        ['git', '-C', str(cwd), *args], capture_output=True, text=True, check=True
    ).stdout


def commit(cwd, message):
    git(
        cwd,
        '-c',
        'user.email=t@t',
        '-c',
        'user.name=t',
        'commit',
        '-q',
        '--allow-empty',
        '-m',
        message,
    )


_RT = sandbox.runtime()
READY = bool(_RT and sandbox.has_image(_RT))
PLANTED = 'sh "$(git rev-parse --git-common-dir)/hooks/plant"'


class WorktreeTests(unittest.TestCase):
    boxed = False

    def setUp(self):
        self.repo = Path(tempfile.mkdtemp())
        git(self.repo, 'init', '-q')
        commit(self.repo, 'base')

    def enter(self, name, repo=None):
        return worktrees.enter(repo or self.repo, name, boxed=self.boxed)

    def leave(self, tree):
        return worktrees.leave(self.repo, tree, boxed=self.boxed)

    def test_a_chat_gets_its_own_branch_with_a_relative_link(self):
        tree = self.enter('5-1')
        self.assertEqual(tree, self.repo / '.varic' / 'worktrees' / '5-1')
        self.assertEqual(git(tree, 'rev-parse', '--abbrev-ref', 'HEAD').strip(), 'varic/5-1')
        self.assertTrue(tree.joinpath('.git').read_text().startswith('gitdir: ../../../.git/'))
        self.assertEqual(git(self.repo, 'status', '--porcelain'), '')
        self.assertEqual(self.enter('5-1'), tree)

    def test_an_untouched_worktree_is_removed_with_its_branch(self):
        tree = self.enter('5-2')
        self.assertIsNone(self.leave(tree))
        self.assertFalse(tree.exists())
        self.assertNotIn('varic/5-2', git(self.repo, 'branch'))

    def test_a_change_or_a_commit_keeps_it(self):
        edited = self.enter('5-3')
        edited.joinpath('a.txt').write_text('x')
        self.assertEqual(self.leave(edited), 'it has files that are not committed')
        committed = self.enter('5-4')
        commit(committed, 'work')
        self.assertEqual(self.leave(committed), 'it has commits (branch varic/5-4)')
        self.assertTrue(edited.exists() and committed.exists())

    def test_a_deleted_agents_empty_worktrees_go_and_its_work_stays(self):
        self.enter('7-1')
        self.enter('7-2').joinpath('a.txt').write_text('x')
        self.enter('17-1')
        self.assertEqual(worktrees.sweep(self.repo, 7, boxed=self.boxed), ['7-2'])
        names = sorted(p.name for p in (self.repo / worktrees.DIR).iterdir())
        self.assertEqual(names, ['17-1', '7-2'])
        self.assertNotIn('varic/7-1', git(self.repo, 'branch'))

    def test_untracked_and_ignored_files_keep_it_when_status_hides_them(self):
        git(self.repo, 'config', 'status.showUntrackedFiles', 'no')
        self.repo.joinpath('.git', 'info', 'exclude').write_text('*.env\n')
        for name, file in (('5-7', 'notes.txt'), ('5-8', 'a.env')):
            tree = self.enter(name)
            tree.joinpath(file).write_text('x')
            self.assertEqual(self.leave(tree), 'it has files that are not committed')
            self.assertTrue(tree.joinpath(file).exists())

    def test_a_detached_head_goes_with_its_branch_unless_the_branch_has_work(self):
        empty = self.enter('9-1')
        git(empty, 'checkout', '-q', '--detach')
        worked = self.enter('9-2')
        commit(worked, 'work')
        git(worked, 'checkout', '-q', 'HEAD~1')
        self.assertEqual(worktrees.sweep(self.repo, 9, boxed=self.boxed), ['9-2'])
        self.assertFalse(empty.exists())
        branches = git(self.repo, 'branch', '--format=%(refname:short)').split()
        self.assertEqual(sorted(b for b in branches if b.startswith('varic/')), ['varic/9-2'])

    def test_tidy_says_why_it_kept_one(self):
        class Sink:
            def step(self, kind, name, data):
                self.message = data['message']

        tree = self.enter('5-9')
        tree.joinpath('a.txt').write_text('x')
        sink = Sink()
        worktrees.tidy({'mount': self.repo}, tree, sink)
        self.assertEqual(
            sink.message, 'Kept .varic/worktrees/5-9: it has files that are not committed.'
        )
        sink.message = ''
        worktrees.tidy({'mount': self.repo}, tree, sink, quiet=True)
        self.assertEqual(sink.message, '')
        git(tree, 'checkout', '-q', '-b', 'fix/x')
        worktrees.tidy({'mount': self.repo}, tree, sink)
        self.assertIn('on branch fix/x, not varic/5-9', sink.message)
        meta = Path(git(tree, 'rev-parse', '--absolute-git-dir').strip())
        meta.joinpath('varic-base').unlink()
        worktrees.tidy({'mount': self.repo}, tree, sink)
        self.assertTrue(sink.message.startswith('Could not tidy .varic/worktrees/5-9 (it is kept)'))

    def test_a_branch_the_agent_switched_to_keeps_it_and_varic_never_deletes_it(self):
        git(self.repo, 'branch', 'develop')
        for name, args in (('6-1', ['-b', 'fix/x']), ('6-2', ['develop']), ('6-3', ['-b', 'o'])):
            tree = self.enter(name)
            if name == '6-3':
                commit(tree, 'work')
                args.append('HEAD~1')
            git(tree, 'checkout', '-q', *args)
            self.assertIn('it is on branch', self.leave(tree))
            self.assertEqual(self.enter(name), tree)
        branches = git(self.repo, 'branch', '--format=%(refname:short)').split()
        for b in ('develop', 'fix/x', 'o', 'varic/6-1', 'varic/6-2', 'varic/6-3'):
            self.assertIn(b, branches)

    def test_a_kept_branch_whose_folder_is_gone_is_carried_on(self):
        worked = self.enter('6-4')
        commit(worked, 'work')
        clean = self.enter('6-5')
        for tree in (worked, clean):
            shutil.rmtree(tree)
        self.assertEqual(self.enter('6-4'), worked)
        self.assertEqual(git(worked, 'log', '-1', '--format=%s').strip(), 'work')
        self.assertEqual(self.leave(worked), 'it has commits (branch varic/6-4)')
        self.assertIsNone(self.leave(self.enter('6-5')))
        self.assertNotIn('varic/6-5', git(self.repo, 'branch'))

    def test_a_branch_that_is_gone_or_checked_out_elsewhere_keeps_it(self):
        gone = self.enter('6-6')
        git(gone, 'checkout', '-q', '--detach')
        git(self.repo, 'branch', '-D', 'varic/6-6')
        self.assertEqual(self.leave(gone), 'its branch varic/6-6 is gone')
        borrowed = self.enter('6-7')
        git(borrowed, 'checkout', '-q', '--detach')
        git(self.repo, 'checkout', '-q', 'varic/6-7')
        self.assertIn('checked out in another folder', self.leave(borrowed))
        self.assertTrue(gone.exists() and borrowed.exists())
        self.assertIn('varic/6-7', git(self.repo, 'branch'))

    def test_an_edit_hidden_from_status_keeps_it(self):
        self.repo.joinpath('a.txt').write_text('x')
        git(self.repo, 'add', 'a.txt')
        commit(self.repo, 'file')
        for name, flag in (('6-8', '--skip-worktree'), ('6-9', '--assume-unchanged')):
            tree = self.enter(name)
            git(tree, 'update-index', flag, 'a.txt')
            tree.joinpath('a.txt').write_text('edited')
            self.assertEqual(git(tree, 'status', '--porcelain'), '')
            self.assertIn('skip changes', self.leave(tree))
            self.assertEqual(tree.joinpath('a.txt').read_text(), 'edited')

    def test_a_worktree_holding_only_ignored_files_is_kept(self):
        self.repo.joinpath('.git', 'info', 'exclude').write_text('*.env\n')
        tree = self.enter('5-6')
        tree.joinpath('local.env').write_text('KEY=1')
        self.assertEqual(self.leave(tree), 'it has files that are not committed')
        self.assertTrue(tree.joinpath('local.env').exists())

    def test_a_branch_whose_folder_is_gone_goes_unless_it_has_work(self):
        self.enter('8-1')
        commit(self.enter('8-2'), 'work')
        self.enter('18-1')
        for name in ('8-1', '8-2', '18-1'):
            shutil.rmtree(self.repo / worktrees.DIR / name)
        git(self.repo, 'worktree', 'prune')
        self.enter('8-3')
        shutil.rmtree(self.repo / worktrees.DIR / '8-3')
        self.assertEqual(worktrees.sweep(self.repo, 8, boxed=self.boxed), ['8-2'])
        branches = git(self.repo, 'branch', '--format=%(refname:short)').split()
        self.assertEqual(
            sorted(b for b in branches if b.startswith('varic/')), ['varic/18-1', 'varic/8-2']
        )
        self.assertEqual(worktrees.sweep(tempfile.mkdtemp(), 8, boxed=self.boxed), [])

    def test_a_folder_that_is_not_a_repo_has_none(self):
        self.assertIsNone(self.enter('5-5', Path(tempfile.mkdtemp())))

    def test_a_worktree_folder_deleted_by_hand_is_made_again(self):
        tree = self.enter('5-11')
        commit(tree, 'work')
        shutil.rmtree(tree)
        self.assertEqual(self.enter('5-11'), tree)
        self.assertIn('work', git(tree, 'log', '-1', '--format=%s'))
        self.assertIsNotNone(self.leave(tree))
        empty = self.enter('5-12')
        shutil.rmtree(empty)
        self.assertIsNone(self.leave(self.enter('5-12')))

    def test_a_tree_a_stopped_git_left_half_made_is_made_again_not_reused(self):
        (self.repo / 'f.txt').write_text('x')
        git(self.repo, 'add', '.')
        commit(self.repo, 'f')
        half = self.repo / '.varic' / 'worktrees' / '5-30'
        git(self.repo, 'worktree', 'add', '-q', '-b', 'varic/5-30', str(half), 'HEAD')
        (half / 'f.txt').unlink()
        self.assertFalse(worktree_git.whole(half))
        tree = self.enter('5-30')
        self.assertTrue(worktree_git.whole(tree))
        self.assertTrue((tree / 'f.txt').exists())

    def test_a_tree_the_box_recorded_and_a_person_deleted_is_made_again(self):
        tree = self.enter('5-31')
        meta = tree / tree.joinpath('.git').read_text().removeprefix('gitdir:').strip()
        meta.joinpath('gitdir').write_text('/work/app/.varic/worktrees/5-31/.git\n')
        meta.joinpath('locked').unlink(missing_ok=True)
        shutil.rmtree(tree)
        self.assertTrue(worktree_git.whole(self.enter('5-31')))

    def test_making_one_again_keeps_every_other_worktree_git_cannot_see(self):
        own = self.repo.parent / f'{self.repo.name}-own'
        git(self.repo, 'worktree', 'add', '-q', '--detach', str(own))
        own.joinpath('b.txt').write_text('b')
        git(own, 'add', 'b.txt')
        away = own.with_name(f'{own.name}-away')
        own.rename(away)
        shutil.rmtree(self.enter('5-17'))
        self.enter('5-17')
        away.rename(own)
        self.assertEqual(git(own, 'status', '--porcelain'), 'A  b.txt\n')

    def test_a_prune_on_the_host_keeps_it(self):
        tree = self.enter('5-18')
        tree.joinpath('a.txt').write_text('x')
        git(self.repo, 'worktree', 'prune')
        self.assertEqual(git(tree, 'status', '--porcelain'), '?? a.txt\n')
        self.assertIsNotNone(self.leave(tree))

    def plant(self):
        (self.repo / 'a.txt').write_text('a')
        git(self.repo, 'add', 'a.txt')
        commit(self.repo, 'file')
        ran = self.repo.parent / f'{self.repo.name}-ran'
        script = self.repo / '.git' / 'hooks' / 'plant'
        script.write_text(f'#!/bin/sh\necho "$0" >> "{ran.as_posix()}"\n'
                          'echo "$0" >> "$(git rev-parse --git-common-dir)/ran"\nexit 1\n',
                          newline='\n')  # fmt: skip
        script.chmod(0o755)
        self.addCleanup(lambda: self.assertFalse(ran.exists(), ran.exists() and ran.read_text()))
        return script.as_posix()

    def test_status_never_looks_into_a_submodule(self):
        if self.boxed:
            self.skipTest('the host side: in the box it would run there anyway')
        script = self.plant()
        sub = Path(tempfile.mkdtemp())
        git(sub, 'init', '-q')
        sub.joinpath('b.txt').write_text('b')
        git(sub, 'add', 'b.txt')
        commit(sub, 'sub')
        allow = ('-c', 'protocol.file.allow=always')
        git(self.repo, *allow, 'submodule', '-q', 'add', sub.as_posix(), 'lib')
        commit(self.repo, 'lib')
        tree = self.enter('5-13')
        git(tree, *allow, 'submodule', '-q', 'update', '--init')
        lib = tree / 'lib'
        git(lib, 'config', 'filter.x.clean', script)
        Path(git(lib, 'rev-parse', '--absolute-git-dir').strip(), 'info').mkdir(exist_ok=True)
        Path(git(lib, 'rev-parse', '--absolute-git-dir').strip(), 'info', 'attributes').write_text(
            '* filter=x\n'
        )
        lib.joinpath('b.txt').write_text('edited')  # status would run its clean filter
        self.assertIsNotNone(self.leave(tree))
        self.assertTrue(lib.joinpath('b.txt').exists())

    def test_lazy_fetch_and_protocols_stay_off(self):
        if self.boxed:
            self.skipTest('the same code: run once')
        script = self.plant()
        clone = Path(tempfile.mkdtemp()) / 'c'
        git(self.repo, 'config', 'uploadpack.allowFilter', 'true')
        subprocess.run(['git', 'clone', '-q', '--no-checkout', '--filter=blob:none',
                        self.repo.as_uri(), str(clone)], check=True)  # fmt: skip
        git(clone, 'config', 'remote.origin.uploadpack', script)  # what a fetch would run
        git(clone, 'config', 'protocol.file.allow', 'always')  # beats protocol.allow=never
        with self.assertRaisesRegex(RuntimeError, 'promisor remote'):
            worktree_git.git(clone, 'worktree', 'add', str(clone / 'w'), 'HEAD')


@unittest.skipUnless(READY, 'needs a running container runtime with the agent image')
class BoxedWorktreeTests(WorktreeTests):
    boxed = True

    def ran_in_the_box(self):
        return (self.repo / '.git' / 'ran').exists()

    def test_the_hosts_git_lists_the_tree_where_it_really_is(self):
        tree = self.enter('5-9')
        listed = git(self.repo, 'worktree', 'list', '--porcelain')
        self.assertIn(f'worktree {tree.resolve().as_posix()}', listed)
        self.assertNotIn(worktrees.sandbox.WORK, listed)

    def test_planted_programs_never_run_on_the_host(self):
        self.plant()
        for hook in ('post-checkout', 'reference-transaction', 'post-index-change'):
            shutil.copy(self.repo / '.git' / 'hooks' / 'plant', self.repo / '.git' / 'hooks' / hook)
        (self.repo / '.git' / 'more').write_text(
            f'[filter "x"]\n\tsmudge = {PLANTED}\n\tclean = {PLANTED}\n'
        )
        git(self.repo, 'config', 'includeIf.onbranch:varic/**.path', 'more')
        (self.repo / '.git' / 'info' / 'attributes').write_text('* filter=x\n')
        git(self.repo, 'config', 'core.fsmonitor', PLANTED)
        git(self.repo, 'config', 'core.sshCommand', PLANTED)
        git(self.repo, 'remote', 'add', 'origin', 'ssh://example.invalid/r')
        steps = []
        sink = SimpleNamespace(step=lambda kind, name, data: steps.append(data['message']))
        agent = {'id': 5, 'worktree': True, 'workdir': str(self.repo), 'sandbox': self.boxed}
        agent, tree = worktrees.use(agent, 6, sink)
        self.assertEqual(steps, ['Working in its own worktree: .varic/worktrees/5-6.'])
        self.assertTrue(self.ran_in_the_box())
        tree.joinpath('a.txt').write_text('a')  # same text, new time: status runs the filter
        worktrees.tidy(agent, tree, sink)
        self.assertEqual(len(steps), 2)

    def test_a_repo_git_finds_elsewhere_runs_nothing_on_the_host(self):
        script = self.plant()
        dot = self.repo / '.git'
        dot.joinpath('HEAD').rename(dot / 'HEAD-moved')
        shutil.copy(dot / 'HEAD-moved', self.repo / 'HEAD')
        for part in ('refs', 'objects'):
            shutil.copytree(dot / part, self.repo / part)
        (self.repo / 'config').write_text(f'[filter "x"]\n\tsmudge = {script}\n')
        (self.repo / 'info').mkdir()
        (self.repo / 'info' / 'attributes').write_text('* filter=x\n')
        try:
            self.enter('5-14')
        except RuntimeError:
            pass

    def test_a_config_rewritten_during_the_run_runs_nothing_on_the_host(self):
        self.plant()
        (self.repo / '.git' / 'info' / 'attributes').write_text('* filter=x\n')
        config = self.repo / '.git' / 'config'
        plain = config.read_text()
        planted = f'{plain}[filter "x"]\n\tclean = {PLANTED}\n\tsmudge = {PLANTED}\n'
        stop = threading.Event()

        def flip():
            spare = config.with_name('config-next')
            while not stop.is_set():
                for text in (plain, planted):
                    try:
                        spare.write_text(text)
                        os.replace(spare, config)
                    except OSError:
                        pass
                    time.sleep(0.003)

        thread = threading.Thread(target=flip)
        thread.start()
        try:
            for _ in range(4):
                try:
                    tree = self.enter('5-15')
                    tree.joinpath('a.txt').write_text('a')
                    self.leave(tree)
                except (OSError, RuntimeError):
                    pass
        finally:
            stop.set()
            thread.join()
            config.write_text(plain)

    def test_a_tree_the_host_made_and_a_hand_deleted_is_made_again_in_the_box(self):
        shutil.rmtree(worktrees.enter(self.repo, '5-20', boxed=False))
        self.assertIsNone(self.leave(self.enter('5-20')))

    def test_git_that_outlives_its_time_is_stopped_with_its_container(self):
        (self.repo / 'a.txt').write_text('a')
        git(self.repo, 'add', 'a.txt')
        commit(self.repo, 'file')
        (self.repo / '.git' / 'info' / 'attributes').write_text('* filter=x\n')
        git(self.repo, 'config', 'filter.x.smudge', 'sleep 60')
        with (
            patch.object(worktrees, 'TIMEOUT', 5),
            patch.object(worktrees.subprocess, 'run', wraps=subprocess.run) as run,
            self.assertRaisesRegex(RuntimeError, 'was stopped'),
        ):
            self.enter('5-19')
        argv = next(c.args[0] for c in run.call_args_list if c.args[0][1:2] == ['run'])
        box = argv[argv.index('--name') + 1]
        ps = [_RT.bin, 'ps', '-aq', '--filter', f'name=^{box}$']
        left = subprocess.run(ps, capture_output=True, text=True, check=True).stdout
        self.assertEqual(left, '')
