"""R743 §5: setup never gets past an error by writing code the project does not have.

The cloud run that started this wrote a stub `nis.py` and a `config/settings/varic.py`.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_untracked_guard -v
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from setup_engine import shell as setup_shell
from setup_engine import turns, untracked_guard
from setup_engine.home_harness import RecordingMachine, isolate_home
from setup_engine.tracked_guard import Originals, TrackedGuard

PROJECT = {
    'manage.py': 'import django\n',
    'config/settings/base.py': 'DEBUG = True\n',
    'config/settings/local.py.example': 'from .base import *\n',
    'pkg/__init__.py': '',
    'src/app.ts': 'export const a = 1\n',
    '.gitignore': 'src/generated/\n*.log\n',
    'web/.gitignore': '/out\n',
    'README.md': '# app\n',
}


def _git(root, *args):
    subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)


class _Repo(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.root = os.path.realpath(tempfile.mkdtemp(prefix='ug-'))
        self.addCleanup(shutil.rmtree, self.root, True)
        for rel, text in PROJECT.items():
            self.put(rel, text)
        _git(self.root, 'init', '-q')
        _git(self.root, 'add', '-A')
        _git(self.root, '-c', 'user.email=a@b', '-c', 'user.name=a', 'commit', '-qm', 'x')
        self.shell = setup_shell.SetupShell(machine=RecordingMachine(self.root))

    def put(self, rel, text, mode=None):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb' if isinstance(text, bytes) else 'w') as fh:
            fh.write(text)
        if mode is not None:
            os.chmod(path, mode)
        return path

    def scan(self):
        shell = self.shell
        placed = {shell.machine.display(p) for p in shell._written}
        with mock.patch.object(subprocess, 'run', side_effect=AssertionError('no git')), \
             mock.patch.object(subprocess, 'Popen', side_effect=AssertionError('no git')):  # fmt: skip
            return untracked_guard.scan(
                shell._originals.root, shell._originals, placed, shell._ignored
            )


class WriteFileTest(_Repo):
    def write(self, rel, content='x = 1\n'):
        return self.shell.call('write_file', {'path': rel, 'content': content})

    def test_a_stub_module_is_refused(self):
        text, is_error = self.write('nis.py', 'def f(): pass\n')
        self.assertTrue(is_error)
        self.assertIn('`nis.py` is a new code file the project does not have', text)
        self.assertIn('stop and name what is missing', text)
        self.assertFalse(os.path.exists(os.path.join(self.root, 'nis.py')))
        self.assertEqual(self.shell.log[-1], {'write': 'nis.py', 'refused': 'a new code file'})

    def test_a_substitute_settings_file_is_refused(self):
        self.assertTrue(self.write('config/settings/varic.py')[1])

    def test_a_file_the_project_ships_a_template_for_is_allowed(self):
        text, is_error = self.write('config/settings/local.py', 'from .base import *\n')
        self.assertFalse(is_error, text)
        self.assertEqual(self.scan(), [])

    def test_configuration_is_still_written(self):
        for rel in ('.env', 'docker-compose.override.yml', 'config/app.json'):
            with self.subTest(rel=rel):
                self.assertFalse(self.write(rel, 'A=1\n')[1])

    def test_refuse_write_directly(self):
        o = self.shell._originals
        no_git = mock.patch.object(subprocess, 'run', side_effect=AssertionError('no git'))
        self.enterContext(no_git)
        self.assertEqual(untracked_guard.refuse_write('manage.py', o.root, o), '')
        self.assertTrue(untracked_guard.refuse_write('bin/shim.sh', o.root, o))
        self.assertEqual(untracked_guard.refuse_write('notes.txt', o.root, o), '')


class ScanTest(_Repo):
    def test_stand_ins_a_command_made_are_hits(self):
        self.put('nis.py', '')
        self.put('config/settings/varic.py', 'from .base import *\nDATABASES = {}\n')
        self.put('bin/python3', '#!/bin/sh\nexec /usr/bin/python3 "$@"\n', 0o755)
        self.put('tool', 'echo hi\n', 0o755)
        self.assertEqual(self.scan(), ['bin/python3', 'config/settings/varic.py', 'nis.py', 'tool'])

    def test_what_installs_and_builds_fill_is_not(self):
        self.put('node_modules/x/index.js', 'module.exports = 1\n')
        self.put('.venv/lib/python3.9/site-packages/a.py', 'x = 1\n')
        self.put('build/out.js', 'x\n')
        self.put('pkg/__pycache__/x.py', 'x\n')
        self.put('target/debug/build.rs', 'fn main(){}\n')
        self.put('.varic-scratch/probe.py', 'print(1)\n')
        self.put('.pnp.cjs', 'x\n')
        self.assertEqual(self.scan(), [])

    def test_gitignored_output_is_not(self):
        self.put('src/generated/api.py', 'x = 1\n')
        self.put('web/out/bundle.js', 'x\n')
        self.put('debug.log', 'x\n')
        self.assertEqual(self.scan(), [])

    def test_a_gitignore_written_after_the_snapshot_does_not_hide_a_stub(self):
        self.put('.gitignore', 'nis.py\n')
        self.put('nis.py', 'x = 1\n')
        self.assertEqual(self.scan(), ['nis.py'])

    def test_a_copy_compiled_output_and_a_binary_are_not(self):
        shutil.copy(
            os.path.join(self.root, 'config/settings/base.py'),
            os.path.join(self.root, 'base_copy.py'),
        )
        self.put('src/app.js', 'exports.a = 1\n')
        self.put('app', b'\x7fELF\x00\x00binary', 0o755)
        self.assertEqual(self.scan(), [])

    def test_an_empty_copy_is_still_a_stub(self):
        shutil.copy(os.path.join(self.root, 'pkg/__init__.py'), os.path.join(self.root, 'nis.py'))
        self.assertEqual(self.scan(), ['nis.py'])

    def test_fix_round_framework_output_is_not(self):
        # F3, found on real repos: a venv under any name, collectstatic, Next export, binstubs.
        self.put('env/pyvenv.cfg', 'home = /usr/bin\n')
        self.put('env/bin/activate_this.py', 'x = 1\n')
        self.put('staticfiles/admin/js/core.js', 'x\n')
        self.put('web/.next/server/page.js', 'x\n')
        self.put('out/index.js', 'x\n')
        binstub = '#!/usr/bin/env ruby\n#\n# This file was generated by Bundler.\n'
        self.put('bin/rake', binstub, 0o755)
        self.put('api/api_gen.go', '// Code generated by stringer. DO NOT EDIT.\n\npackage api\n')
        self.assertEqual(self.scan(), [])

    def test_a_static_root_the_settings_name_is_not(self):
        self.put('config/settings/base.py', "STATIC_ROOT = BASE_DIR / 'collected'\n")
        _git(self.root, '-c', 'user.email=a@b', '-c', 'user.name=a', 'commit', '-qam', 'y')
        self.shell = setup_shell.SetupShell(machine=RecordingMachine(self.root))
        self.put('collected/app.js', 'x\n')
        self.assertEqual(self.scan(), [])

    def test_makemigrations_is_a_hit_only_where_migrations_are_committed(self):
        self.put('shop/migrations/0002_auto.py', 'x = 1\n')  # no committed migrations
        self.assertEqual(self.scan(), [])
        self.put('blog/migrations/0001_initial.py', 'x = 1\n')
        _git(self.root, 'add', '-A', 'blog')
        _git(self.root, '-c', 'user.email=a@b', '-c', 'user.name=a', 'commit', '-qm', 'y')
        self.shell = setup_shell.SetupShell(machine=RecordingMachine(self.root))
        self.put('blog/migrations/0002_auto.py', 'y = 2\n')
        self.assertEqual(self.scan(), ['blog/migrations/0002_auto.py'])

    def test_a_hand_written_stub_without_a_generator_header_is_still_a_hit(self):
        self.put('bin/rake', '#!/usr/bin/env ruby\nputs 1\n', 0o755)
        self.assertEqual(self.scan(), ['bin/rake'])

    def test_the_projects_own_files_are_not(self):
        self.put('config/settings/base.py', 'DEBUG = False\n')  # tracked: TrackedGuard's job
        self.assertEqual(self.scan(), [])


class SettleTest(_Repo):
    def conv(self, outcome):
        return SimpleNamespace(
            shell=self.shell, outcome=outcome, redactor=SimpleNamespace(event=lambda e: e)
        )

    def test_a_verified_run_with_a_stand_in_is_blocked_and_unsaved(self):
        self.put('nis.py', '')
        out = turns.stand_ins(
            self.conv({'verified': True, 'partial': False, 'blocked_by': ''}), {'verified': True}
        )
        self.assertFalse(out['verified'])
        self.assertFalse(out['partial'])
        self.assertEqual(out['stand_ins'], ['nis.py'])
        self.assertEqual(
            out['blocked_by'],
            'Setup wrote code the project does not have: `nis.py`. A run that works only because '
            'of a stand-in is not a working setup, so nothing is saved.',
        )
        self.assertTrue(os.path.exists(os.path.join(self.root, 'nis.py')))

    def test_a_clean_run_and_an_unfinished_one_are_left_alone(self):
        conv = self.conv(None)
        self.assertEqual(turns.stand_ins(conv, {'verified': True}), {'verified': True})
        self.put('nis.py', '')
        self.assertEqual(turns.stand_ins(conv, {'blocked_by': 'x'}), {'blocked_by': 'x'})
        self.assertIsNone(turns.stand_ins(conv, None))

    def test_many_hits_are_capped_in_the_sentence(self):
        names = [f'stub{i:02}.py' for i in range(12)]
        self.assertIn('and 2 more', untracked_guard.blocked(names))
        self.assertNotIn('stub11', untracked_guard.blocked(names))


class GitignoreMatcherTest(unittest.TestCase):
    def test_semantics(self):
        guard = SimpleNamespace(
            _snap={'.gitignore': 1, 'a/.gitignore': 1},
            _content=lambda rel: {
                '.gitignore': b'# c\n*.log\n/dist\nsecret/\n**/gen/**\n!keep.log\n',
                'a/.gitignore': b'local_*.py\n',
            }[rel],
        )
        ignored = untracked_guard.snapshot_ignores('/r', guard)
        for rel, want in (
            ('x.log', True),
            ('deep/x.log', True),
            ('keep.log', False),
            ('dist/a.js', True),
            ('sub/dist/a.js', False),
            ('secret/a.py', True),
            ('x/gen/y/z.py', True),
            ('a/local_x.py', True),
            ('b/local_x.py', False),
            ('nis.py', False),
        ):
            with self.subTest(rel=rel):
                self.assertIs(ignored(rel), want)
        self.assertTrue(ignored('secret', is_dir=True))

    def test_snapshot_reads_no_git(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        guard = TrackedGuard(root)  # not a repo: nothing tracked
        Originals(root, guard)
        with mock.patch.object(subprocess, 'run', side_effect=AssertionError('no git')):
            ignored = untracked_guard.snapshot_ignores(root, guard)
        self.assertFalse(ignored('x.py'))


if __name__ == '__main__':
    unittest.main()
