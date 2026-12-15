"""The folder an agent works in, and the other repos beside it."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from host_agent import agent_unit, config


class WorkdirTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(root.cleanup)
        self.root = root.name
        self.cfg = config.Config(url='https://v', token='t' * 8, name='b', workspace_root=root.name)
        self.cloned = []
        self.broken = set()
        mock.patch.object(agent_unit.units, 'checkout', self.checkout).start()
        self.addCleanup(mock.patch.stopall)

    def checkout(self, cfg, *, work, token, workspace, clone, mirror_scope):
        if work['github_repo'] in self.broken:
            raise RuntimeError('repository not found')
        self.cloned.append(work['github_repo'])
        os.makedirs(Path(workspace, '.git', 'info'))

    def spec(self, repos, project_id=1, token='ghs_x'):
        return {'agent_id': 3, 'project_id': project_id, 'github_repo': (repos or [''])[0],
                'github_repos': repos, 'github_token': token, 'agent': {}}  # fmt: skip

    def test_a_linked_repo_with_no_credential_fails_saying_how_to_fix_it(self):
        with self.assertRaisesRegex(RuntimeError, 'Connect GitHub'):
            agent_unit._workdir(self.cfg, self.spec(['o/r'], token=''))
        self.assertFalse(Path(self.root, '1', 'agents', '3').exists())

    def test_an_agent_with_no_project_still_gets_the_repo_it_was_given(self):
        scratch = Path(self.root, 'agents', '3', 'work')
        scratch.mkdir(parents=True)
        (scratch / 'notes.txt').write_text('keep')
        path = Path(agent_unit._workdir(self.cfg, self.spec(['o/r'], project_id=None)))
        self.assertEqual(self.cloned, ['o/r'])
        self.assertNotEqual(path, scratch)
        self.assertTrue((path / '.git').is_dir())
        self.assertEqual((scratch / 'notes.txt').read_text(), 'keep')

    def test_every_repo_the_agent_has_is_cloned_and_a_later_one_is_added_to_the_same_folder(self):
        spec = self.spec(['o/one', 'o/two'])
        base = agent_unit._workdir(self.cfg, spec)
        said = agent_unit._others(self.cfg, spec, base, True)
        self.assertEqual(self.cloned, ['o/one', 'o/two'])
        self.assertIn('/work/app/.repos/o__two', said)
        self.assertIn('/.repos/', Path(base, '.git', 'info', 'exclude').read_text())
        later = self.spec(['o/one', 'o/two', 'o/three'])
        self.assertEqual(agent_unit._workdir(self.cfg, later), base)
        said = agent_unit._others(self.cfg, later, base, True)
        self.assertEqual(self.cloned, ['o/one', 'o/two', 'o/three'])
        self.assertIn('o__two', said)
        self.assertIn('o__three', said)
        self.assertEqual(Path(base, '.git', 'info', 'exclude').read_text().count('/.repos/'), 1)

    def test_a_repo_that_cannot_be_cloned_is_named_and_does_not_stop_the_others(self):
        self.broken.add('o/two')
        spec = self.spec(['o/one', 'o/two', 'o/three'])
        base = agent_unit._workdir(self.cfg, spec)
        said = agent_unit._others(self.cfg, spec, base, False)
        self.assertIn('o/two (could not be cloned: repository not found)', said)
        self.assertIn(str(Path(base, '.repos', 'o__three')), said)
        self.assertFalse(Path(base, '.repos', 'o__two').exists())

    def test_one_repo_or_no_credential_adds_nothing(self):
        base = agent_unit._workdir(self.cfg, self.spec(['o/one']))
        self.assertEqual(agent_unit._others(self.cfg, self.spec(['o/one']), base, True), '')
        self.assertEqual(
            agent_unit._others(self.cfg, self.spec(['o/one', 'o/two'], token=''), base, True), ''
        )


@unittest.skipUnless(shutil.which('git'), 'git is not installed')
class RealGitTests(unittest.TestCase):
    """The same, with real clones: the extra repos stay out of the checkout's git status."""

    def test_extra_repos_are_real_clones_the_checkout_does_not_see(self):
        root = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(root.cleanup)
        origins = {}
        for name, text in (('o/one', 'first'), ('o/two', 'second')):
            origin = Path(root.name, 'origins', name.replace('/', '_'))
            origin.mkdir(parents=True)
            run = lambda *a, cwd=origin: subprocess.run(  # noqa: E731
                ['git', *a], cwd=cwd, check=True, capture_output=True
            )
            run('init', '-q', '-b', 'main')
            (origin / 'a.txt').write_text(text)
            run('add', '.')
            run('-c', 'user.email=a@b', '-c', 'user.name=a', 'commit', '-q', '-m', 'x')
            origins[name] = str(origin)
        cfg = config.Config(url='https://v', token='t' * 8, name='b', workspace_root=root.name)
        spec = {'agent_id': 3, 'project_id': 1, 'github_repo': 'o/one', 'default_branch': 'main',
                'github_repos': ['o/one', 'o/two'], 'github_token': 'ghs_x', 'agent': {}}  # fmt: skip
        with (
            mock.patch.object(agent_unit.units, '_remote', side_effect=origins.get),
            mock.patch.object(agent_unit.units.executor_git, 'SYNC_PROTOCOLS', ('file',)),
        ):
            base = Path(agent_unit._workdir(cfg, spec))
            said = agent_unit._others(cfg, spec, base, False)
            again = agent_unit._others(cfg, spec, base, False)
        self.assertEqual(said, again)
        self.assertEqual((base / 'a.txt').read_text(), 'first')
        self.assertEqual(Path(base, '.repos', 'o__two', 'a.txt').read_text(), 'second')
        status = subprocess.run(['git', 'status', '--short'], cwd=base, capture_output=True)
        self.assertEqual(status.stdout, b'')


class RefreshTests(unittest.TestCase):
    """A reused checkout sees what was pushed since its last turn (live 2026-12-15: an agent on
    last week's branch could not find the file it was asked about)."""

    def setUp(self):
        root = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        mock.patch.object(agent_unit.units.executor_git, 'SYNC_PROTOCOLS', ('file',)).start()
        self.addCleanup(mock.patch.stopall)
        self.origin, self.seed, self.work = (self.root / n for n in ('origin.git', 'seed', 'work'))
        self.git(None, 'init', '--quiet', '--bare', '-b', 'main', str(self.origin))
        self.git(None, 'clone', '--quiet', str(self.origin), str(self.seed))
        self.commit(self.seed, 'a.py')
        self.git(self.seed, 'push', '--quiet', 'origin', 'HEAD:main')
        self.git(None, 'clone', '--quiet', str(self.origin), str(self.work))

    def git(self, cwd, *args):
        env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't',
               'GIT_COMMITTER_EMAIL': 't@t', 'GIT_ALLOW_PROTOCOL': 'file'}  # fmt: skip
        return subprocess.run(
            ['git', *args], cwd=cwd, env=env, check=True, capture_output=True, text=True
        ).stdout

    def commit(self, repo, name):
        Path(repo, name).write_text(name)
        self.git(repo, 'add', name)
        self.git(repo, 'commit', '--quiet', '-m', name)

    def pushed_later(self):
        self.commit(self.seed, 'b.py')
        self.git(self.seed, 'push', '--quiet', 'origin', 'HEAD:main')

    def test_a_clean_checkout_on_an_old_branch_moves_to_the_default_branch_tip(self):
        self.git(self.work, 'checkout', '--quiet', '-b', 'fix/old')
        self.commit(self.work, 'old.py')
        self.git(self.work, 'push', '--quiet', 'origin', 'fix/old')
        Path(self.work, '.venv').mkdir()
        Path(self.work, '.venv', 'x').write_text('made by the agent')
        self.pushed_later()
        agent_unit._refresh(str(self.work), '', 'main')
        self.assertTrue(Path(self.work, 'b.py').exists())
        self.assertFalse(Path(self.work, 'old.py').exists())
        self.assertTrue(Path(self.work, '.venv', 'x').exists())

    def test_work_not_yet_pushed_stays_where_it_is(self):
        self.commit(self.work, 'mine.py')
        self.pushed_later()
        agent_unit._refresh(str(self.work), '', 'main')
        self.assertTrue(Path(self.work, 'mine.py').exists())
        Path(self.work, 'a.py').write_text('edited')
        agent_unit._refresh(str(self.work), '', 'main')
        self.assertEqual(Path(self.work, 'a.py').read_text(), 'edited')
        self.assertIn('origin/main', self.git(self.work, 'branch', '-r'))

    def test_a_fetch_that_fails_leaves_the_tree_and_still_runs_the_turn(self):
        shutil.rmtree(self.origin)
        self.assertEqual(agent_unit._refresh(str(self.work), '', 'main'), str(self.work))
        self.assertTrue(Path(self.work, 'a.py').exists())
