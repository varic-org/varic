"""WHERE THE WALK MAY GO — `path` scoping, containment, and the prune.

  • `path` SCOPES THE WALK AND REFUSES TO LEAVE THE PROJECT ROOT, as a string. A refusal the
    model can read beats a traversal it cannot see.

  • CONTAINMENT TURNS ON REALPATH PREFIXES, so a symlink out of the tree is refused the same
    way `../` is, on either platform (see the platform caveat in `test_grep_honesty.py`).

  • `build`/`dist` ARE PRUNED ONLY AT THE REPO ROOT, so `packages/build-tools/` stays
    searchable — the FB-1 failure class, live at any depth until this landed.

Run:
    PYTHONPATH=services python -m unittest llm_core.tools.tests.test_grep_honesty_scope -v
"""

import os
import tempfile
import unittest
from pathlib import Path

from llm_core.tools import grep_code, read_file
from llm_core.tools.tests.grep_harness import (
    _NEEDLE,
    _write,
    set_up_module,
    tear_down_module,
)

setUpModule = set_up_module
tearDownModule = tear_down_module


class GrepScopeTestCase(unittest.TestCase):
    """`path` — the move Claude Code made and varic's model could not express."""

    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.root = Path(self.base) / 'repo'
        _write(
            self.root / 'frontend' / 'js' / 'ProjectDefaultsSummary.tsx',
            f'const label = "{_NEEDLE}"\n',
        )
        _write(self.root / 'backend' / 'views.py', 'def index(): pass\n')
        _write(Path(self.base) / 'outside' / 'secret.txt', f'{_NEEDLE}\n')

    def test_scoped_search_finds_the_string_the_report_said_was_absent(self):
        out = grep_code(_NEEDLE, project_root=str(self.root), path='frontend')
        self.assertIn('ProjectDefaultsSummary.tsx', out)
        self.assertNotIn('[no matches]', out)

    def test_result_paths_stay_relative_to_the_project_root_not_the_scope(self):
        out = grep_code(_NEEDLE, project_root=str(self.root), path='frontend/js')
        self.assertIn('frontend/js/ProjectDefaultsSummary.tsx', out)

    def test_a_scope_that_excludes_the_match_says_so_as_a_scope(self):
        out = grep_code(_NEEDLE, project_root=str(self.root), path='backend')
        self.assertTrue(out.startswith('[no matches]'), out)
        self.assertIn("'backend/'", out)
        self.assertNotIn('not found in the codebase', out)

    def test_relative_escape_is_refused_as_a_message_not_an_exception(self):
        out = grep_code(_NEEDLE, project_root=str(self.root), path='../outside')
        self.assertIn('escapes the project root', out)
        self.assertNotIn('secret.txt', out)

    def test_absolute_path_outside_the_root_is_refused(self):
        out = grep_code(_NEEDLE, project_root=str(self.root), path=str(Path(self.base) / 'outside'))
        self.assertIn('escapes the project root', out)
        self.assertNotIn('secret.txt', out)

    def test_symlinked_scope_cannot_walk_out_of_the_root(self):
        os.symlink(str(Path(self.base) / 'outside'), str(self.root / 'link'))
        out = grep_code(_NEEDLE, project_root=str(self.root), path='link')
        self.assertIn('escapes the project root', out)
        self.assertNotIn('secret.txt', out)

    def test_a_missing_scope_is_an_error_about_the_path_not_about_the_pattern(self):
        out = grep_code(_NEEDLE, project_root=str(self.root), path='nope')
        self.assertTrue(out.startswith('[error]'), out)
        self.assertIn('not evidence about the pattern', out)

    def test_a_file_passed_as_scope_says_so(self):
        out = grep_code(
            _NEEDLE, project_root=str(self.root), path='frontend/js/ProjectDefaultsSummary.tsx'
        )
        self.assertTrue(out.startswith('[error]'), out)
        self.assertIn('must be a directory', out)

    def test_omitting_path_still_searches_everything(self):
        self.assertIn('ProjectDefaultsSummary.tsx', grep_code(_NEEDLE, project_root=str(self.root)))

    def test_dot_and_empty_mean_the_whole_project(self):
        for spelling in ('.', './', '', '   '):
            with self.subTest(path=spelling):
                out = grep_code(_NEEDLE, project_root=str(self.root), path=spelling)
                self.assertIn('ProjectDefaultsSummary.tsx', out)


class ContainmentTestCase(unittest.TestCase):
    """F1: `os.walk` does not follow directory symlinks, but it DOES list symlinked FILES.

    PRE-EXISTING, not introduced by the FB-33 work — `git show HEAD` has the same
    unchecked `open()` — but R135 now promises containment and the root-only prune
    widens the walk, so it is fixed here. Git stores symlinks, so `notes.txt ->
    ../../other-repo/.env` is a committable file in a customer repo; on the cloud plane,
    where many tenants' clones live on one box, this reads across the boundary.

    read_file has always refused the same path. The two tools must agree.
    """

    # The canary is NOT the search pattern. First time round it was, and the
    # assertion failed on the tool's own echo of what it had been asked to look for —
    # a test that would have called a perfectly contained search a leak.
    PATTERN = 'AWS_SECRET_ACCESS_KEY'
    CANARY = 'CANARY_LEAK_9f2c'

    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.root = Path(self.base) / 'repo'
        _write(self.root / 'src' / 'app.py', 'print("inside")\n')
        _write(Path(self.base) / 'outside' / 'secret.env', f'{self.PATTERN}={self.CANARY}\n')
        os.symlink(str(Path(self.base) / 'outside' / 'secret.env'), str(self.root / 'notes.txt'))
        os.symlink(str(Path(self.base) / 'outside'), str(self.root / 'src' / 'leakdir'))

    def _both(self):
        return (('orchestrator', grep_code),)

    def test_a_symlinked_file_is_never_read_on_either_plane(self):
        for label, fn in self._both():
            with self.subTest(plane=label):
                out = fn(self.PATTERN, project_root=str(self.root))
                self.assertNotIn(self.CANARY, out, f'{label} read outside the project root')
                self.assertNotIn('notes.txt:', out)

    def test_the_skip_is_disclosed_not_silent(self):  # noqa: D102
        # R135 forbids concealing a known gap. "I did not search that" is a fact the
        # answer depends on.
        out = grep_code('nothing-matches-this', project_root=str(self.root))
        self.assertIn('symlink(s) pointing outside the project were skipped', out)

    def test_read_file_and_grep_agree_about_the_same_path(self):
        self.assertIn(
            'escapes the project root',
            read_file('../outside/secret.env', project_root=str(self.root)),
        )
        self.assertNotIn(self.CANARY, grep_code(self.PATTERN, project_root=str(self.root)))

    def test_a_symlinked_directory_is_not_walked(self):
        out = grep_code(self.PATTERN, project_root=str(self.root))
        self.assertNotIn('leakdir', out)
        self.assertNotIn(self.CANARY, out)

    def test_ordinary_files_are_still_searched(self):
        self.assertIn('src/app.py', grep_code('inside', project_root=str(self.root)))


class TopLevelPruneTestCase(unittest.TestCase):
    """FB-33 cause 7 / the FB-1 failure class: `build` and `dist` pruned at any depth."""

    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.root = Path(self.base) / 'repo'
        _write(self.root / 'build' / 'bundle.js', f'// {_NEEDLE}\n')  # generated
        _write(self.root / 'dist' / 'bundle.js', f'// {_NEEDLE}\n')  # generated
        _write(
            self.root / 'packages' / 'build-tools' / 'run.ts', f'const x = "{_NEEDLE}"\n'
        )  # SOURCE
        _write(
            self.root / 'packages' / 'ui' / 'build' / 'helper.ts', f'const y = "{_NEEDLE}"\n'
        )  # SOURCE
        _write(
            self.root / 'apps' / 'web' / 'dist' / 'hand-written.ts', f'const z = "{_NEEDLE}"\n'
        )  # SOURCE

    def test_repo_root_build_and_dist_are_still_pruned(self):
        out = grep_code(_NEEDLE, project_root=str(self.root))
        self.assertNotIn('build/bundle.js', out)
        self.assertNotIn('dist/bundle.js', out)

    def test_a_directory_merely_named_build_at_depth_is_searchable(self):
        out = grep_code(_NEEDLE, project_root=str(self.root))
        self.assertIn('packages/build-tools/run.ts', out)
        self.assertIn('packages/ui/build/helper.ts', out)
        self.assertIn('apps/web/dist/hand-written.ts', out)

    def test_node_modules_and_git_are_untouched_by_this(self):
        _write(self.root / 'node_modules' / 'dep' / 'index.js', f'// {_NEEDLE}\n')
        _write(self.root / 'src' / 'a' / '.git' / 'config', f'{_NEEDLE}\n')
        out = grep_code(_NEEDLE, project_root=str(self.root))
        self.assertNotIn('node_modules', out)
        self.assertNotIn('.git/config', out)


if __name__ == '__main__':
    unittest.main()
