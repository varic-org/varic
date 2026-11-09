"""Multi-repo M4 wiring tests: the prompt's file-tree builder.

The chat file tools no longer read a clone on Varic -- the code lives only on the project's
box (`box_code`, `test_chat_box_tools`). What is left here is `build_file_tree`:

- build_file_tree caches per-root (no cross-project leak).
- project_root=None yields "unavailable", never BASE_DIR contents.
- a str root works as well as a Path.

Run:
    cd backend && DJANGO_SETTINGS_MODULE=config.settings \
        ../.venv/bin/python -m unittest devtools.tests.test_multirepo_chat -v
"""

import os
import tempfile
import unittest
from pathlib import Path

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from devtools import prompts


class NoneFallbackTests(unittest.TestCase):
    """Explicit None must NOT read BASE_DIR — it reports unavailable."""

    def test_build_file_tree_none_is_unavailable(self):
        out = prompts.build_file_tree(None)
        self.assertEqual(out, prompts._NO_REPO_TREE)


class StringRootExecutionTests(unittest.TestCase):
    """B1: build_file_tree must accept a str root (not just Path). Pre-fix it did
    `root.name` → AttributeError. These exercise the REAL code, no mocks."""

    def setUp(self):
        prompts.invalidate_file_tree_cache()
        self.addCleanup(prompts.invalidate_file_tree_cache)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(self.dir, ignore_errors=True))
        (Path(self.dir) / 'hello.py').write_text("print('hi')\nneedle = 1\n")

    def test_build_file_tree_with_str_root(self):
        out = prompts.build_file_tree(str(self.dir))
        self.assertIn('hello.py', out)
        self.assertEqual(out, prompts.build_file_tree(Path(self.dir)))

    def test_build_file_tree_with_path_root(self):
        out = prompts.build_file_tree(Path(self.dir))
        self.assertIn('hello.py', out)


class TreeCachePerRootTests(unittest.TestCase):
    def setUp(self):
        prompts.invalidate_file_tree_cache()
        self.addCleanup(prompts.invalidate_file_tree_cache)

    def _make_root(self, marker):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(d, ignore_errors=True))
        (Path(d) / f'{marker}.py').write_text('x = 1\n')
        return Path(d)

    def test_two_roots_two_cache_entries_no_leak(self):
        root_a = self._make_root('alpha')
        root_b = self._make_root('beta')

        tree_a = prompts.build_file_tree(root_a)
        tree_b = prompts.build_file_tree(root_b)

        self.assertIn('alpha.py', tree_a)
        self.assertIn('beta.py', tree_b)
        # No cross-project leak.
        self.assertNotIn('beta.py', tree_a)
        self.assertNotIn('alpha.py', tree_b)

        # Two distinct cache entries keyed by root path.
        self.assertIn(str(root_a), prompts._tree_cache)
        self.assertIn(str(root_b), prompts._tree_cache)
        self.assertEqual(len(prompts._tree_cache), 2)

    def test_cached_entry_for_a_not_returned_for_b(self):
        root_a = self._make_root('alpha')
        first_a = prompts.build_file_tree(root_a)  # populates cache for A

        root_b = self._make_root('beta')
        out_b = prompts.build_file_tree(root_b)

        self.assertEqual(first_a, prompts.build_file_tree(root_a))  # A still cached
        self.assertNotEqual(out_b, first_a)
        self.assertIn('beta.py', out_b)


if __name__ == '__main__':
    unittest.main()
