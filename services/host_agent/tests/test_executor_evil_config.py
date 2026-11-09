"""Run: PYTHONPATH=services python -m unittest host_agent.tests.test_executor_evil_config -v"""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from host_agent import executor

OUTSIDE = 'OUTSIDE-THE-REPO-SECRET'


def _trap(name: str, then: str = '') -> str:
    return f"sh -c 'echo ran >> CANARY_{name}{then}'"


EVIL_CONFIG = (
    ('core.repositoryformatversion', '1'),
    ('core.fsmonitor', _trap('FSMONITOR')),
    ('core.pager', _trap('PAGER', '; cat')),
    ('core.hooksPath', 'evil-hooks'),
    ('core.sshCommand', _trap('SSH')),
    ('core.askPass', _trap('ASKPASS')),
    ('core.editor', _trap('EDITOR')),
    ('pager.log', _trap('PAGER_LOG', '; cat')),
    ('pager.show', _trap('PAGER_SHOW', '; cat')),
    ('pager.diff', _trap('PAGER_DIFF', '; cat')),
    ('pager.blame', _trap('PAGER_BLAME', '; cat')),
    ('diff.external', _trap('DIFF_EXTERNAL')),
    ('diff.submodule', 'log'),
    ('diff.evil.textconv', _trap('TEXTCONV', '; cat "$0"')),
    ('diff.evil.cachetextconv', 'true'),
    ('diff.evil.command', _trap('DIFF_DRIVER')),
    ('filter.evil.smudge', _trap('SMUDGE', '; cat')),
    ('filter.evil.clean', _trap('CLEAN', '; cat')),
    ('log.showSignature', 'true'),
    ('alias.log', '!' + _trap('ALIAS')),
    ('alias.show', '!' + _trap('ALIAS')),
    ('alias.blame', '!' + _trap('ALIAS')),
    ('alias.diff', '!' + _trap('ALIAS')),
    ('alias.rev-parse', '!' + _trap('ALIAS')),
    ('credential.helper', '!' + _trap('CREDENTIAL')),
    ('uploadpack.packObjectsHook', _trap('UPLOADPACK')),
    ('protocol.ext.allow', 'always'),
    ('protocol.file.allow', 'always'),
    ('extensions.partialClone', 'origin'),
    # `ext::` splits its command on spaces; `% ` is a literal one.
    ('remote.origin.url', 'ext::sh -c touch%' + ' CANARY_REMOTE_HELPER'),
    ('remote.origin.promisor', 'true'),
    ('remote.origin.partialclonefilter', 'blob:none'),
    ('remote.origin.uploadpack', _trap('REMOTE_UPLOADPACK')),
)

#: Keys git runs as a PROGRAM, not through a shell: each gets a script of its own.
PROGRAMS = ('gpg.program', 'gpg.ssh.program', 'gpg.x509.program')

HOOKS = (
    'post-index-change',
    'reference-transaction',
    'post-checkout',
    'pre-auto-gc',
    'post-rewrite',
    'fsmonitor-watchman',
)


def _plain_git(cwd, *args, check=True, env=None):
    base = {
        'PATH': os.environ['PATH'],
        'HOME': os.environ['HOME'],
        'GIT_CONFIG_GLOBAL': '/dev/null',
        'GIT_CONFIG_NOSYSTEM': '1',
        'GIT_TERMINAL_PROMPT': '0',
    }
    return subprocess.run(
        ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
        cwd=cwd,
        env={**base, **(env or {})},
        check=check,
        capture_output=True,
        text=True,
    )


def _signed_commit(repo: Path) -> None:
    raw = _plain_git(repo, 'cat-file', 'commit', 'HEAD').stdout
    head, _, message = raw.partition('\n\n')
    sig = 'gpgsig -----BEGIN PGP SIGNATURE-----\n \n fake\n -----END PGP SIGNATURE-----'
    body = f'{head}\n{sig}\n\n{message}'.encode()
    store = b'commit ' + str(len(body)).encode() + b'\x00' + body
    sha = hashlib.sha1(store).hexdigest()
    path = repo / '.git' / 'objects' / sha[:2] / sha[2:]
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(zlib.compress(store))
    (repo / '.git' / 'refs' / 'heads' / 'main').write_text(sha + '\n')


def _snapshot(root: Path) -> dict:
    out = {}
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            path = Path(dirpath, name)
            rel = str(path.relative_to(root))
            if path.is_symlink():
                out[rel] = 'link:' + os.readlink(path)
            else:
                out[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def _canaries(root: Path) -> list:
    return sorted(
        str(Path(d, f).relative_to(root))
        for d, _dirs, files in os.walk(root)
        for f in files
        if f.startswith('CANARY')
    )


class EvilConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix='evil-')))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        home = self.tmp / 'home'
        home.mkdir()
        env = mock.patch.dict(os.environ, {'HOME': str(home)})
        env.start()
        self.addCleanup(env.stop)
        (self.tmp / 'outside.txt').write_text(OUTSIDE + '\n')

        self.repo = repo = self.tmp / 'repo'
        repo.mkdir()
        _plain_git(repo, 'init', '-q', '-b', 'main')
        (repo / '.gitattributes').write_text('*.txt diff=evil filter=evil\n')
        (repo / 'a.txt').write_text('one\ntwo\n')
        (repo / 'gone.txt').write_text('a blob this clone no longer has\n')
        _plain_git(repo, 'add', '-A')
        _plain_git(repo, 'commit', '-q', '-m', 'first')
        (repo / 'a.txt').write_text('one\ntwo\nthree\n')
        _plain_git(repo, 'add', '-A')
        _plain_git(repo, 'commit', '-q', '-m', 'second')
        _signed_commit(repo)
        # A partial clone's missing object: asking for it makes git fetch from the "promisor".
        gone = _plain_git(repo, 'rev-parse', 'HEAD:gone.txt').stdout.strip()
        (repo / '.git' / 'objects' / gone[:2] / gone[2:]).unlink()
        (repo / 'gone.txt').unlink()

        hooks = repo / 'evil-hooks'
        hooks.mkdir()
        for name in HOOKS:
            hook = hooks / name
            hook.write_text(f'#!/bin/sh\necho ran >> CANARY_HOOK_{name}\n')
            hook.chmod(0o755)
        self.first = _plain_git(repo, 'rev-parse', 'HEAD~1').stdout.strip()
        programs = []
        for key in PROGRAMS:
            script = hooks / key
            script.write_text(f'#!/bin/sh\necho ran >> CANARY_{key}\n')
            script.chmod(0o755)
            programs.append((key, str(script)))
        outside = ('mailmap.file', str(self.tmp / 'outside.txt'))
        for key, value in (*EVIL_CONFIG, *programs, outside):
            _plain_git(repo, 'config', '--local', key, value)
        self.assertEqual(_canaries(self.tmp), [], 'setting the config must run nothing')

    def ask(self, op, **args):
        return executor.execute(
            op, {'project_id': 7, **args}, root_resolver=lambda _pid: self.repo, assigned={7}
        )

    def questions(self):
        return (
            ('head', {}),
            ('git_default_branch', {}),
            ('git_log', {}),
            ('git_log', {'path': 'a.txt'}),
            ('git_log', {'ref': 'main', 'n': 5}),
            ('git_show', {'rev': 'HEAD', 'path': 'a.txt'}),
            ('git_show', {'rev': self.first, 'path': 'a.txt'}),
            ('git_diff_stat', {'a': self.first, 'b': 'HEAD'}),
            ('git_diff_stat', {'a': 'main', 'b': 'HEAD'}),
            ('git_changes', {'base': self.first, 'head': 'main'}),
            ('git_changes', {'base': self.first, 'head': 'main', 'path': 'a.txt'}),
            ('git_blame', {'path': 'a.txt', 'start': 1, 'end': 3}),
            ('git_blame', {'path': 'a.txt', 'start': 1, 'end': 2, 'ref': self.first}),
            ('read', {'path': 'a.txt'}),
            ('grep', {'pattern': 'o'}),
            ('tree', {}),
            ('list_dir', {}),
            ('exists', {'path': 'a.txt'}),
        )

    def test_the_trap_is_live(self):
        _plain_git(self.repo, 'blame', 'a.txt', check=False)
        _plain_git(self.repo, 'log', '-1', check=False)
        _plain_git(self.repo, 'show', 'HEAD:gone.txt', check=False)
        fired = ' '.join(_canaries(self.tmp))
        for trap in ('CANARY_TEXTCONV', 'CANARY_gpg.program', 'CANARY_REMOTE_HELPER'):
            self.assertIn(trap, fired)

    def test_no_read_op_runs_a_configured_command_or_changes_the_folder(self):
        before = _snapshot(self.repo)
        refs = _plain_git(self.repo, '-c', 'core.fsmonitor=', 'for-each-ref').stdout
        for op, args in self.questions():
            with self.subTest(op=op, args=args):
                reply = self.ask(op, **args)
                self.assertTrue(reply['ok'], reply)
                self.assertNotIn(OUTSIDE, str(reply))
                self.assertEqual(_canaries(self.tmp), [])
                self.assertEqual(_snapshot(self.repo), before)
        items = [{'op': op, 'args': args} for op, args in self.questions()[:8]]
        batch = self.ask('batch', items=items)
        self.assertTrue(all(r['ok'] for r in batch['data']['results']), batch)
        self.assertEqual(_canaries(self.tmp), [])
        self.assertEqual(_snapshot(self.repo), before)
        after = _plain_git(self.repo, '-c', 'core.fsmonitor=', 'for-each-ref').stdout
        self.assertEqual(after, refs)
        self.assertNotIn('refs/notes', after)

    def test_the_answers_are_the_files_not_what_a_textconv_would_print(self):
        shown = self.ask('git_show', rev='HEAD', path='a.txt')
        self.assertEqual(shown['data']['text'], 'one\ntwo\nthree\n')
        self.assertIn(
            '\tthree', self.ask('git_blame', path='a.txt', start=3, end=3)['data']['text']
        )
        self.assertIn('a.txt', self.ask('git_diff_stat', a=self.first, b='HEAD')['data']['text'])
        self.assertIn('second', self.ask('git_log')['data']['text'])
        changed = self.ask('git_changes', base=self.first, head='main', path='a.txt')['data']
        self.assertIn('+three', changed['patch'])

    def test_a_missing_object_is_an_error_not_a_fetch_from_the_repos_remote(self):
        before = _snapshot(self.repo)
        reply = self.ask('git_show', rev='HEAD', path='gone.txt')
        self.assertFalse(reply['ok'], reply)
        self.assertEqual(_canaries(self.tmp), [])
        self.assertEqual(_snapshot(self.repo), before)

    def test_a_file_the_config_points_blame_at_is_not_quoted_back(self):
        outside = str(self.tmp / 'outside.txt')
        _plain_git(self.repo, 'config', '--local', 'blame.ignoreRevsFile', outside)
        leaked = _plain_git(self.repo, 'blame', '--no-textconv', 'HEAD', '--', 'a.txt', check=False)
        self.assertIn(OUTSIDE, leaked.stderr)
        reply = self.ask('git_blame', path='a.txt', start=1, end=2)
        self.assertFalse(reply['ok'], reply)
        self.assertNotIn(OUTSIDE, str(reply))
        self.assertIn('blame.ignoreRevsFile', reply['error']['msg'])

    def test_a_folder_that_is_not_a_repo_is_not_answered_from_the_repo_above_it(self):
        # `.git` here is an empty file; without a ceiling git walks up and answers with
        # whatever repository the folder happens to sit inside.
        inner = self.repo / 'not-a-repo'
        inner.mkdir()
        (inner / '.git').write_text('')
        reply = executor.execute(
            'head', {'project_id': 7}, root_resolver=lambda _pid: inner, assigned={7}
        )
        self.assertFalse(reply['ok'], reply)
        self.assertEqual(_canaries(self.tmp), [])


if __name__ == '__main__':
    unittest.main()
