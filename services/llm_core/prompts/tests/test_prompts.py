"""F7: the chat system prompt must read .claude/system-architecture.md from the ACTIVE
PROJECT'S repo root (threaded as project_root), NOT the orchestrator's bundled runtime dir
— and absence must be expected (info-level), never a scary warning.

Run from services/:
    /tmp/orch-venv/bin/python -m unittest llm_core.prompts.tests.test_prompts -v
"""

import logging
import os
import tempfile
import unittest

from llm_core import prompts


class PromptsProjectRootTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        prompts.invalidate_file_tree_cache()

    def _write_arch(self, content: str) -> None:
        claude = os.path.join(self.tmp, '.claude')
        os.makedirs(claude, exist_ok=True)
        with open(os.path.join(claude, 'system-architecture.md'), 'w') as f:
            f.write(content)

    def test_reads_arch_from_project_root(self):
        # The file lives in the PROJECT repo (self.tmp), not the bundle. Threading
        # project_root must surface its contents in section 1 of the prompt.
        self._write_arch('# Acme System\n\nThe checkout uses Stripe.')
        out = prompts.assemble_system_prompt(project_root=self.tmp)
        self.assertIn('Acme System', out)
        self.assertIn('Stripe', out)

    def test_absent_arch_uses_placeholder_without_scary_warning(self):
        # A repo WITHOUT the convention doc (the common case) must degrade to the
        # placeholder at INFO level — never a logger.warning (the scary `!`).
        with self.assertLogs('varic.devtools.prompts', level='INFO') as cap:
            out = prompts.assemble_system_prompt(project_root=self.tmp)
        self.assertIn('[system-architecture.md not found', out)
        self.assertFalse(
            any(r.levelno >= logging.WARNING for r in cap.records),
            'absence of .claude/system-architecture.md must not warn',
        )

    def test_read_helper_resolves_against_passed_root(self):
        # _read_system_architecture honors the explicit root rather than the bundle.
        self._write_arch('ROOTED CONTENT')
        from pathlib import Path

        self.assertIn('ROOTED CONTENT', prompts._read_system_architecture(Path(self.tmp)))

    def test_none_root_does_not_leak_bundle_arch(self):
        # project_root=None (real project, repo unavailable) must NOT resolve .claude/
        # against the orchestrator runtime dir — it degrades to the placeholder.
        out = prompts.assemble_system_prompt(project_root=None)
        self.assertIn('[system-architecture.md not found', out)


class FileTreeInclusionTestCase(unittest.TestCase):
    """The file tree must show source in ANY language (denylist, not whitelist)
    and hide binary/media/noise.

    Regression for the incident where a React repo's src/ rendered as an empty
    folder because the tree's extension whitelist lacked .jsx/.css — the model
    then reported 'there is no code here.'"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        prompts.invalidate_file_tree_cache()

    def _write(self, rel, data='content\n'):
        p = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(p) or self.tmp, exist_ok=True)
        mode = 'wb' if isinstance(data, (bytes, bytearray)) else 'w'
        with open(p, mode) as f:
            f.write(data)

    def test_shows_source_in_any_language(self):
        for rel in (
            'src/App.jsx',
            'src/index.css',
            'src/main.mjs',
            'cmd/main.go',
            'lib/user.rb',
            'Api.java',
            'Cargo.toml',
            'Makefile',
            'Procfile',
            '.gitignore',
            'icon.svg',
        ):
            self._write(rel)
        tree = prompts.build_file_tree(project_root=self.tmp)
        for name in (
            'App.jsx',
            'index.css',
            'main.mjs',
            'main.go',
            'user.rb',
            'Api.java',
            'Cargo.toml',
            'Makefile',
            'Procfile',
            '.gitignore',
            'icon.svg',
        ):
            self.assertIn(name, tree, f'{name} should appear in the tree')

    def test_hides_binary_and_noise(self):
        self._write('keep.py', 'print(1)\n')
        self._write('logo.png', b'\x89PNG\r\n\x1a\n\x00\x00')
        self._write('font.woff2', b'wOF2\x00\x00')
        self._write('.DS_Store', b'\x00\x00\x00')
        tree = prompts.build_file_tree(project_root=self.tmp)
        self.assertIn('keep.py', tree)
        for name in ('logo.png', 'font.woff2', '.DS_Store'):
            self.assertNotIn(name, tree, f'{name} must not appear in the tree')

    def test_suppresses_dirs_with_no_shown_files(self):
        # assets/ holds only images → suppressed; src/ holds source → shown.
        self._write('assets/logo.png', b'\x89PNG\x00')
        self._write('assets/hero.jpg', b'\xff\xd8\xff\x00')
        self._write('src/App.jsx')
        os.makedirs(os.path.join(self.tmp, 'empty'), exist_ok=True)
        tree = prompts.build_file_tree(project_root=self.tmp)
        self.assertIn('src/', tree)
        self.assertIn('App.jsx', tree)
        self.assertNotIn('assets/', tree)
        self.assertNotIn('empty/', tree)


class TreeDotDirectoryTestCase(unittest.TestCase):
    """FB-1: the tree prunes dot-directories BY NAME, never by the leading dot.

    A tree handed to a model as "the project" that silently omits .github/ is the
    same class of lie as the extension whitelist above — worse once the rulebook
    scan consumes it, because the auditor then has written evidence that the CI
    config does not exist."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        prompts.invalidate_file_tree_cache()

    def _write(self, rel, data='content\n'):
        p = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(p) or self.tmp, exist_ok=True)
        with open(p, 'w') as f:
            f.write(data)

    def test_tree_shows_ci_and_hook_dirs(self):
        self._write('.github/workflows/ci.yml')
        self._write('.husky/pre-commit')
        self._write('.circleci/config.yml')
        tree = prompts.build_file_tree(project_root=self.tmp)
        for name in ('.github/', 'ci.yml', '.husky/', 'pre-commit', '.circleci/'):
            self.assertIn(name, tree, f'{name} should appear in the tree')

    def test_tree_hides_git_and_caches(self):
        self._write('src/app.py')
        self._write('.git/config')
        self._write('.mypy_cache/x.py')
        self._write('.idea/x.py')
        self._write('node_modules/pkg/index.js')
        tree = prompts.build_file_tree(project_root=self.tmp)
        self.assertIn('app.py', tree)
        for name in ('.git/', '.mypy_cache/', '.idea/', 'node_modules/'):
            self.assertNotIn(name, tree, f'{name} must not appear in the tree')

    def test_tree_hides_worktrees(self):
        self._write('worktrees/copy/app.py')
        self._write('src/real.py')
        tree = prompts.build_file_tree(project_root=self.tmp)
        self.assertIn('real.py', tree)
        self.assertNotIn('worktrees/', tree)


class TreeRootLabelTestCase(unittest.TestCase):
    """The tree's root line is `./`, never the repo folder's name. A tree headed `todo/`
    read to the model as "every path starts with todo/", so a rulebook scan spent six of
    its twelve calls on `read_file('todo/package.json')` for a repo whose package.json is
    at the root — each one an error, each one off the cap."""

    def setUp(self):
        self.tmp = os.path.join(tempfile.mkdtemp(), 'todo')
        os.makedirs(os.path.join(self.tmp, 'src'))
        for rel in ('package.json', 'src/main.tsx'):
            with open(os.path.join(self.tmp, rel), 'w') as f:
                f.write('x\n')
        prompts.invalidate_file_tree_cache()

    def test_root_line_is_dot_not_the_folder_name(self):
        tree = prompts.build_file_tree(project_root=self.tmp)
        self.assertEqual(tree.splitlines()[0], './')
        self.assertNotIn('todo/', tree)

    def test_every_path_in_the_tree_reads(self):
        from llm_core.tools.read import read_file_outcome

        tree = prompts.build_file_tree(project_root=self.tmp)
        self.assertIn('    package.json', tree)
        self.assertEqual(read_file_outcome('./package.json', project_root=self.tmp)[1], 'ok')


if __name__ == '__main__':
    unittest.main()
