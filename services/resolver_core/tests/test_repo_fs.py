"""DETERMINISTIC TIER — the sandbox on `LocalRepoTools`. NO MODEL IS INVOLVED, by design.

The paths reaching these methods come from a MODEL, which the class docstring calls a real
boundary. So the tests that matter here are the negative ones: a path that tries to leave
the checkout must come back as repo content or not at all — never as host content.

Run: PYTHONPATH=services python -m unittest resolver_core.tests.test_repo_fs
"""

import os
import tempfile
import unittest

from resolver_core.repo_fs import MAX_FILE_BYTES, LocalRepoTools


def write(path: str, text: str) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(text)
    return path


class SandboxTests(unittest.TestCase):
    """An absolute path is read as its repo-relative twin, or not at all."""

    def setUp(self):
        self.host = tempfile.mkdtemp()
        self.root = tempfile.mkdtemp()
        self.addCleanup(_rmtree, self.host)
        self.addCleanup(_rmtree, self.root)
        # The host secret, and the twin of its absolute path INSIDE the checkout. The twin is
        # what makes the escape reachable: `_abs` strips the leading slash, so the isfile()
        # guard passes on the repo copy while a bare os.path.join would open the host one.
        self.secret = write(os.path.join(self.host, 'secret.txt'), 'HOST SECRET\n')
        self.twin = write(os.path.join(self.root, self.secret.lstrip('/')), 'repo twin\n')
        self.repo = LocalRepoTools(self.root)

    def test_an_absolute_host_path_reads_the_repo_twin_not_the_host_file(self):
        body = self.repo.read_file(self.secret)
        self.assertIn('repo twin', body)
        self.assertNotIn('HOST SECRET', body)

    def test_a_dotdot_escape_is_refused_outright(self):
        with self.assertRaises(ValueError):
            self.repo.read_file(os.path.join('..', os.path.basename(self.host), 'secret.txt'))

    def test_exists_answers_about_the_checkout_only(self):
        self.assertTrue(self.repo.exists(self.secret))  # the twin
        outside = write(os.path.join(self.host, 'only-host.txt'), 'x')
        self.assertFalse(self.repo.exists(outside))

    def test_list_dir_lists_the_repo_twin_directory(self):
        write(os.path.join(self.root, self.host.lstrip('/'), 'in-repo-only.txt'), 'x')
        names = self.repo.list_dir(self.host)
        self.assertIn('in-repo-only.txt', names)
        self.assertIn('secret.txt', names)


class ReadFileTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(_rmtree, self.root)
        write(os.path.join(self.root, 'src', 'a.txt'), 'one\ntwo\nthree\n')
        self.repo = LocalRepoTools(self.root)

    def test_a_leading_slash_still_names_a_repo_file(self):
        self.assertEqual(self.repo.read_file('/src/a.txt'), self.repo.read_file('src/a.txt'))

    def test_lines_are_numbered_and_ranged(self):
        self.assertEqual(self.repo.read_file('src/a.txt', start=2, end=2), '2\ttwo')

    def test_a_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            self.repo.read_file('src/nope.txt')


class GrepTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(_rmtree, self.root)
        write(os.path.join(self.root, 'src', 'a.tsx'), 'const Plan = 1\n')
        write(os.path.join(self.root, 'src', 'b.py'), "PLAN = 'Plan'\n")
        self.repo = LocalRepoTools(self.root)

    def test_grep_finds_hits_in_stable_path_order(self):
        hits = self.repo.grep('Plan')
        self.assertEqual([h.path for h in hits], ['src/a.tsx', 'src/b.py'])
        self.assertEqual(hits[0].line, 1)

    def test_grep_honours_the_glob(self):
        hits = self.repo.grep('Plan', glob=r'\.py$')
        self.assertEqual([h.path for h in hits], ['src/b.py'])


class UnreadableTests(unittest.TestCase):
    """A file that could not be READ is not a file that is EMPTY.

    The two point a model in opposite directions — "no content here, look elsewhere" versus
    "content I could not fetch, narrow the ask" — and a minified bundle or a generated file
    is exactly where a mark's code often lives. So the three cases must be tellable apart.
    """

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(_rmtree, self.root)
        write(os.path.join(self.root, 'src', 'empty.tsx'), '')
        write(os.path.join(self.root, 'src', 'huge.tsx'), 'x' * (MAX_FILE_BYTES + 1))
        write(os.path.join(self.root, 'notes.md'), 'y' * (MAX_FILE_BYTES + 1))
        self.repo = LocalRepoTools(self.root)

    def test_an_empty_file_still_reads_as_empty(self):
        self.assertEqual(self.repo.read_file('src/empty.tsx'), '')

    def test_a_file_over_the_cap_says_so_rather_than_reading_as_empty(self):
        body = self.repo.read_file('src/huge.tsx')
        self.assertNotEqual(body, '')
        self.assertIn('unreadable', body)
        self.assertIn(str(MAX_FILE_BYTES), body)

    @unittest.skipIf(getattr(os, 'geteuid', lambda: 1)() == 0, 'root can read a 0o000 file')
    def test_a_file_that_cannot_be_opened_says_so_rather_than_reading_as_empty(self):
        locked = write(os.path.join(self.root, 'src', 'locked.tsx'), 'secret\n')
        os.chmod(locked, 0o000)
        self.addCleanup(os.chmod, locked, 0o644)
        body = self.repo.read_file('src/locked.tsx')
        self.assertIn('unreadable', body)
        self.assertNotIn('secret', body)

    def test_unreadable_files_names_exactly_what_grep_could_not_see(self):
        self.assertEqual(self.repo.unreadable_files(), ['notes.md', 'src/huge.tsx'])
        self.assertEqual(self.repo.unreadable_files(glob=r'\.tsx$'), ['src/huge.tsx'])

    def test_the_byte_cap_still_holds_over_grep(self):
        self.assertEqual(self.repo.grep('x+', glob=r'\.tsx$'), [])


def _rmtree(path: str) -> None:
    import shutil

    shutil.rmtree(path, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
