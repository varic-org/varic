"""Run: PYTHONPATH=services python -m unittest host_agent.tests.test_executor_dotgit -v"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from host_agent import executor
from llm_core import tools

TOKEN = 'ghp_FAKEnotARealToken0000'


def _git(cwd, *args):
    env = {
        'PATH': os.environ['PATH'],
        'HOME': os.environ['HOME'],
        'GIT_CONFIG_GLOBAL': '/dev/null',
        'GIT_CONFIG_NOSYSTEM': '1',
    }
    subprocess.run(
        ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
        cwd=cwd,
        env=env,
        check=True,
        capture_output=True,
    )


class TheNameTest(unittest.TestCase):
    def test_every_spelling_a_disk_opens_dot_git_by(self):
        for name in (
            '.git',
            '.GIT',
            '.Git',
            '.gIt',
            '.g‌it',  # HFS+ ignores zero-width non-joiner
            '.git‍',
            '﻿.git',
            '.‮git',
            '.git.',
            '.git ',
            '.git . .',
            'git~1',
            'GIT~1',
            '.git::$INDEX_ALLOCATION',
            '.GIT:stream',
        ):
            self.assertTrue(tools.is_dotgit(name), repr(name))

    def test_names_that_only_start_like_it_are_ordinary_files(self):
        for name in (
            '.gitignore',
            '.gitattributes',
            '.gitmodules',
            '.github',
            '.git2',
            '.gitx',
            'git',
            'agit',
            'x.git',
            'git~2',
            '',
        ):
            self.assertFalse(tools.is_dotgit(name), repr(name))


class DotGitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix='dotgit-')))
        home = cls.tmp / 'home'
        home.mkdir()
        cls.env = mock.patch.dict(os.environ, {'HOME': str(home)})
        cls.env.start()
        cls.repo = repo = cls.tmp / 'repo'
        (repo / 'src').mkdir(parents=True)
        (repo / 'src' / 'app.py').write_text('def hello():\n    return "hi"\n')
        _git(repo, 'init', '-q', '-b', 'main')
        _git(
            repo,
            'remote',
            'add',
            'origin',
            f'https://x-access-token:{TOKEN}@example.invalid/a/b.git',
        )
        _git(repo, 'add', '-A')
        _git(repo, 'commit', '-q', '-m', 'first')
        os.symlink('.git', repo / 'gitlink')
        os.symlink('.git/config', repo / 'cfg.txt')
        nested = repo / 'vendor' / 'lib'
        nested.mkdir(parents=True)
        (nested / 'lib.py').write_text('LIB = 1\n')
        _git(nested, 'init', '-q', '-b', 'main')
        _git(nested, 'remote', 'add', 'origin', f'https://x:{TOKEN}@example.invalid/n.git')
        cls.worktree = cls.tmp / 'wt'
        _git(repo, 'worktree', 'add', '-q', str(cls.worktree), '-b', 'wt-branch')

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def ask(self, op, root=None, **args):
        root = root or self.repo
        return executor.execute(
            op, {'project_id': 7, **args}, root_resolver=lambda _pid: root, assigned={7}
        )

    SPELLINGS = (
        '.git',
        '.GIT',
        '.Git',
        './.GIT',
        'src/../.GIT',
        '.g‌it',
        '.git.',
        '.git ',
        'GIT~1',
        '.git::$INDEX_ALLOCATION',
        'gitlink',
        'vendor/lib/.git',
        'vendor/lib/.GIT',
    )

    def test_no_op_reaches_it_under_any_spelling(self):
        for spelling in self.SPELLINGS:
            for tail in ('', '/config', '/HEAD', '/logs/HEAD'):
                path = spelling + tail
                for op, extra in (
                    ('read', {}),
                    ('exists', {}),
                    ('list_dir', {}),
                    ('tree', {}),
                    ('grep', {'pattern': 'url|ref:|repositoryformatversion'}),
                    ('git_log', {}),
                    ('git_show', {'rev': 'HEAD'}),
                    ('git_blame', {'start': 1, 'end': 2}),
                ):
                    with self.subTest(op=op, path=path):
                        reply = self.ask(op, path=path, **extra)
                        self.assertFalse(reply['ok'], reply)
                        self.assertEqual(reply['error']['code'], 'jail', reply)
                        self.assertNotIn(TOKEN, str(reply))

    def test_a_link_to_a_file_inside_it_is_refused(self):
        for op in ('read', 'exists'):
            reply = self.ask(op, path='cfg.txt')
            self.assertEqual(reply.get('error', {}).get('code'), 'jail', reply)

    def _listed(self, root):
        return str(self.ask('tree', root)) + str(self.ask('list_dir', root))

    def _search_finds_nothing(self, root, pattern):
        for engine in ('auto', 'python'):
            with mock.patch.dict(os.environ, {'VARIC_GREP_ENGINE': engine}):
                reply = self.ask('grep', root, pattern=pattern)
            self.assertTrue(reply['ok'], reply)
            self.assertTrue(reply['data']['text'].startswith('[no matches]'), (engine, reply))

    def test_listing_and_search_never_show_it_or_what_is_in_it(self):
        seen = self._listed(self.repo)
        self.assertIn('app.py', seen)
        self.assertIn('lib.py', seen)
        self.assertNotIn('.git', seen)
        self._search_finds_nothing(self.repo, 'repositoryformatversion|ghp_FAKE')
        found = self.ask('grep', pattern='def hello')['data']['text']
        self.assertIn('src/app.py:1:', found)
        entries = self.ask('list_dir')['data']['entries']
        self.assertEqual([e for e in entries if tools.is_dotgit(e.rstrip('/'))], [])
        nested = self.ask('list_dir', path='vendor/lib')['data']['entries']
        self.assertEqual(nested, ['lib.py'])

    def test_a_worktrees_pointer_file_is_not_listed_searched_or_read(self):
        self.assertTrue((self.worktree / '.git').is_file())
        seen = self._listed(self.worktree)
        self.assertIn('app.py', seen)
        self.assertNotIn('.git', seen)
        self._search_finds_nothing(self.worktree, '^gitdir:')
        self.assertEqual(self.ask('list_dir', self.worktree)['data']['entries'], ['src/'])
        for op in ('read', 'exists'):
            reply = self.ask(op, self.worktree, path='.git')
            self.assertEqual(reply.get('error', {}).get('code'), 'jail', reply)
        self.assertTrue(self.ask('head', self.worktree)['ok'])


if __name__ == '__main__':
    unittest.main()
