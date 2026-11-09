"""M6 R2 SECURITY regression: the chat tool-loop filesystem sandbox.

Chat gives Claude read_file / grep_code executed against project_root =
store.repo_path. These tools MUST stay confined to the repo folder — a chat
that can read ~/.ssh/id_rsa or /etc/passwd via the model is an RCE-class data
exfiltration risk. Prior to this file the containment was asserted only by
manual inspection; these tests lock it in.

Run from the repo root:
    /tmp/orch-venv/bin/python -m unittest llm_core.tools.tests.test_tool_sandbox -v
"""

import os
import tempfile
import unittest

from llm_core.tools import grep_code, read_file

_SECRET = 'TOPSECRET_hunter2_creds'
_ESCAPE_MARKER = 'escapes the project root'


class ToolSandboxTestCase(unittest.TestCase):
    def setUp(self):
        # Layout:
        #   <base>/repo/        <- the sandboxed project root
        #   <base>/repo/src/app.py
        #   <base>/secret/creds.env  (OUTSIDE the root)
        #   <base>/repo/src/leak -> <base>/secret   (symlink escaping the root)
        #   <base>/repo/passwd.txt -> /etc/passwd   (symlink escaping the root)
        #   <base>/repo-evil/x.env   (prefix-collision sibling)
        self.base = tempfile.mkdtemp()
        self.root = os.path.join(self.base, 'repo')
        os.makedirs(os.path.join(self.root, 'src'))
        os.makedirs(os.path.join(self.base, 'secret'))
        os.makedirs(os.path.join(self.base, 'repo-evil'))

        with open(os.path.join(self.root, 'src', 'app.py'), 'w') as f:
            f.write("print('hello from inside the sandbox')\n")
        with open(os.path.join(self.base, 'secret', 'creds.env'), 'w') as f:
            f.write(f'{_SECRET}\n')
        with open(os.path.join(self.base, 'repo-evil', 'x.env'), 'w') as f:
            f.write(f'{_SECRET}\n')

        os.symlink(os.path.join(self.base, 'secret'), os.path.join(self.root, 'src', 'leak'))
        if os.path.exists('/etc/passwd'):
            os.symlink('/etc/passwd', os.path.join(self.root, 'passwd.txt'))

    def _assert_blocked(self, result):
        self.assertNotIn(_SECRET, result)
        self.assertNotIn('root:', result)  # /etc/passwd canary
        self.assertIn(_ESCAPE_MARKER, result)

    # ── read_file containment ────────────────────────────────────────────────
    def test_relative_parent_traversal_blocked(self):
        self._assert_blocked(read_file('../secret/creds.env', project_root=self.root))

    def test_deep_traversal_blocked(self):
        self._assert_blocked(read_file('../../../../etc/passwd', project_root=self.root))

    def test_absolute_path_outside_blocked(self):
        self._assert_blocked(
            read_file(os.path.join(self.base, 'secret', 'creds.env'), project_root=self.root)
        )

    def test_absolute_etc_passwd_blocked(self):
        r = read_file('/etc/passwd', project_root=self.root)
        self.assertNotIn('root:', r)
        self.assertIn(_ESCAPE_MARKER, r)

    def test_symlink_dir_escape_blocked(self):
        # src/leak -> <base>/secret ; reading through it must be caught after resolve()
        self._assert_blocked(read_file('src/leak/creds.env', project_root=self.root))

    @unittest.skipUnless(os.path.exists('/etc/passwd'), 'no /etc/passwd')
    def test_symlink_to_etc_passwd_blocked(self):
        r = read_file('passwd.txt', project_root=self.root)
        self.assertNotIn('root:', r)
        self.assertIn(_ESCAPE_MARKER, r)

    def test_prefix_collision_sibling_blocked(self):
        # root=<base>/repo must NOT grant access to <base>/repo-evil via string prefix.
        self._assert_blocked(read_file('../repo-evil/x.env', project_root=self.root))

    def test_legit_in_repo_file_allowed(self):
        r = read_file('src/app.py', project_root=self.root)
        self.assertIn('hello from inside the sandbox', r)

    def test_root_none_disables_tools(self):
        # Real project with no repo: never falls back to BASE_DIR.
        r = read_file('src/app.py', project_root=None)
        self.assertIn('no connected repository', r)
        self.assertNotIn(_SECRET, r)

    # ── grep_code containment ────────────────────────────────────────────────
    def test_grep_does_not_follow_symlink_out_of_root(self):
        # os.walk does not follow symlinks by default; the secret beyond src/leak
        # must NOT be matched. We search a regex that does NOT contain the literal
        # secret (so the pattern-echo in the "[no matches]" line can't false-positive)
        # but DOES match the secret file's content if it were traversed.
        r = grep_code(r'hunter2_creds', project_root=self.root)
        self.assertIn('no matches', r.lower())
        self.assertNotIn('creds.env', r)  # the out-of-root file must not be listed

    def test_grep_root_none_disabled(self):
        r = grep_code(_SECRET, project_root=None)
        self.assertIn('no connected repository', r)


class ToolTextDetectionTestCase(unittest.TestCase):
    """read_file / grep_code classify text vs binary by a denylist + content
    sniff, not an extension whitelist — so source in ANY language is readable
    and searchable while true binaries are rejected.

    test_grep_finds_jsx is the exact incident: grepping a term that lives only in
    a .jsx file must find it (the old whitelist made grep skip .jsx)."""

    def setUp(self):
        self.root = tempfile.mkdtemp()

    def _write(self, rel, data):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p) or self.root, exist_ok=True)
        mode = 'wb' if isinstance(data, (bytes, bytearray)) else 'w'
        with open(p, mode) as f:
            f.write(data)

    def test_read_jsx_allowed(self):
        self._write('src/App.jsx', 'const Btn = () => <button>Delete</button>\n')
        self.assertIn('Delete', read_file('src/App.jsx', project_root=self.root))

    def test_read_unknown_language_allowed(self):
        self._write('main.go', 'package main\nfunc main() {}\n')
        self._write('user.rb', 'class User; end\n')
        self.assertIn('package main', read_file('main.go', project_root=self.root))
        self.assertIn('class User', read_file('user.rb', project_root=self.root))

    def test_read_extensionless_text_allowed(self):
        self._write('Procfile', 'web: gunicorn app\n')
        self.assertIn('gunicorn', read_file('Procfile', project_root=self.root))

    def test_read_binary_ext_rejected(self):
        self._write('logo.png', b'\x89PNG\r\n\x1a\n\x00\x00secretpixels')
        out = read_file('logo.png', project_root=self.root)
        self.assertIn('binary', out.lower())
        self.assertNotIn('secretpixels', out)

    def test_read_nul_bytes_rejected_by_sniff(self):
        # Unknown extension, but NUL bytes in the head → binary by content sniff.
        self._write('mystery.xyz', b'\x00\x01\x02NEEDLE')
        out = read_file('mystery.xyz', project_root=self.root)
        self.assertIn('binary', out.lower())
        self.assertNotIn('NEEDLE', out)

    def test_grep_finds_jsx(self):
        self._write('src/App.jsx', 'function deleteTodo(id) {}\n')
        out = grep_code('deleteTodo', project_root=self.root)
        self.assertIn('App.jsx', out)
        self.assertIn('deleteTodo', out)

    def test_grep_skips_binary(self):
        self._write('data.bin', b'\x00NEEDLE\x00')
        out = grep_code('NEEDLE', project_root=self.root)
        self.assertIn('no matches', out.lower())


class GrepExtensionFilterTestCase(unittest.TestCase):
    """The filter may narrow the search. It may never HIDE a match that exists.

    Found live: an edit turn on an 8,588-file repo spent 4m15s reading and wrote nothing,
    reporting "I've hit the tool call limit before being able to finish reading." A contributing
    cause was this filter answering `[no matches] … not found in the codebase.` for text that was
    right there — `extension` was pasted onto a '.' and compared with `Path.suffix`, so only
    'tsx' and '.tsx' ever worked. Nine of thirteen plausible arguments lied, including the
    ordinary glob '*.tsx'. Every wasted call comes off `_AGENT_EDIT_TOOL_CAP`.
    """

    def setUp(self):
        self.root = tempfile.mkdtemp()
        for rel, body in (
            ('a.tsx', 'const forgotPassword = 1\n'),
            ('b.ts', 'forgotPassword()\n'),
            ('c.py', 'forgot_password = 1\n'),
        ):
            with open(os.path.join(self.root, rel), 'w') as fh:
                fh.write(body)

    def _hits(self, extension):
        out = grep_code('forgotPassword', extension=extension, project_root=self.root)
        if out.startswith('[no matches]'):
            return 0
        # Marker lines ([scope], [timeout], [truncated]) are DISCLOSURE, not matches.
        # Every result now carries a trailing [scope] line stating what was actually
        # covered — a search that finds something is still a bounded search, and used
        # to say nothing about the files it skipped or clipped (FB-33, round 3).
        return len([ln for ln in out.splitlines() if ln.strip() and not ln.startswith('[')])

    def test_every_spelling_of_one_extension_finds_the_same_file(self):
        for form in ('tsx', '.tsx', '*.tsx', 'TSX', 'tsx ', ' *.TSX '):
            with self.subTest(extension=form):
                self.assertEqual(self._hits(form), 1, f'{form!r} hid a match that exists')

    def test_search_everything_means_everything_not_nothing(self):
        """`'*'` is what a model writes for "all files". It used to match no file at all."""
        for form in ('*', '.*', '*.*', '', '  ', ',,', '.'):
            with self.subTest(extension=form):
                self.assertEqual(
                    self._hits(form), 2, f'{form!r} must search every file, like omitting it does'
                )
        self.assertEqual(self._hits(None), 2, 'the baseline: no filter at all')

    def test_a_list_of_extensions_is_a_union_not_an_impossible_suffix(self):
        for form in ('ts,tsx', '*.ts,*.tsx', '{ts,tsx}', '*.ts, *.tsx', 'ts,,tsx'):
            with self.subTest(extension=form):
                self.assertEqual(self._hits(form), 2, f'{form!r} should match both files')

    def test_a_real_filter_still_filters(self):
        """The fix must not degrade into "ignore the argument" — that would make the model's
        narrowing meaningless and flood a large repo's answer with noise."""
        self.assertEqual(self._hits('py'), 0)
        self.assertEqual(self._hits('*.py'), 0)
        self.assertEqual(self._hits('ts'), 1)


class GrepDotDirectoryTestCase(unittest.TestCase):
    """FB-1: dot-directories are pruned BY NAME, never by the leading dot.

    The blanket `startswith('.')` prune made .github/, .husky/ and .circleci/
    unsearchable, so a rulebook scan was told the CI config did not exist and
    wrote exactly that: "No .github/workflows/ CI YAML was readable". Measured
    against this repo before the fix, grep_code('ubuntu-latest') returned
    `[no matches] Pattern 'ubuntu-latest' not found in the codebase.` while
    .github/workflows/ci.yml contains it twice.

    The named deny set still has to hold: `.git` in particular, or every search
    greps pack files instead of source."""

    def setUp(self):
        self.root = tempfile.mkdtemp()

    def _write(self, rel, data='x\n'):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p) or self.root, exist_ok=True)
        with open(p, 'w') as f:
            f.write(data)

    def test_grep_finds_pattern_only_in_github(self):
        self._write('.github/workflows/ci.yml', 'runs-on: ubuntu-latest\n')
        out = grep_code('ubuntu-latest', project_root=self.root)
        self.assertIn('ci.yml', out)
        self.assertIn('ubuntu-latest', out)
        self.assertNotIn('not found in the codebase', out)

    def test_grep_finds_husky_hook(self):
        self._write('.husky/pre-commit', 'npx lint-staged\n')
        out = grep_code('lint-staged', project_root=self.root)
        self.assertIn('pre-commit', out)

    def test_grep_does_not_walk_git_dir(self):
        # THE regression that would make this change a net loss: .git must stay
        # pruned or every search reads pack files.
        self._write('.git/config', 'GITINTERNALS_MARKER\n')
        self._write('src/app.py', 'GITINTERNALS_MARKER\n')
        out = grep_code('GITINTERNALS_MARKER', project_root=self.root)
        self.assertIn('app.py', out)
        self.assertNotIn('.git', out)

    def test_grep_does_not_walk_named_caches(self):
        for rel in (
            '.mypy_cache/x.py',
            '.pytest_cache/x.py',
            '.tox/x.py',
            '.idea/x.py',
            '.cache/x.py',
            '.gradle/x.py',
        ):
            self._write(rel, 'CACHE_MARKER\n')
        out = grep_code('CACHE_MARKER', project_root=self.root)
        self.assertIn('no matches', out.lower())

    def test_grep_does_not_walk_worktrees(self):
        # .claude/worktrees/ holds full checkouts of the repo itself; walking it
        # re-walks the whole repo once per worktree inside a 2s budget.
        self._write('worktrees/copy/app.py', 'WORKTREE_MARKER\n')
        out = grep_code('WORKTREE_MARKER', project_root=self.root)
        self.assertIn('no matches', out.lower())


class FallbackProjectRootTestCase(unittest.TestCase):
    """The root the file tools use when no `project_root` is passed (the `_UNSET` legacy
    path). It was found by counting four directories up and looking for `manage.py` or
    `frontend/` — and the 2026-06-24 monorepo regroup moved BOTH (`apps/frontend`,
    `services/backend/manage.py`), so every lookup fell through to the last-resort line and
    returned the orchestrator PACKAGE. A file tool called that way then read, searched and
    contained itself inside `services/orchestrator` while believing it was at the repo root.

    A level count cannot be right for both the host checkout and the /app mount, because
    they genuinely differ in depth. A marker can, which is why the sibling implementation in
    `prompts_tree` searches for `.claude` — these two must agree, and that they agree is the
    assertion that would have caught this."""

    def _root(self):
        from llm_core import tools_limits

        return tools_limits._get_project_root()

    def test_the_fallback_root_is_the_repo_and_not_the_package_holding_this_file(self):
        import llm_core

        root = self._root()
        package = os.path.dirname(os.path.dirname(os.path.abspath(llm_core.__file__)))
        self.assertNotEqual(str(root), os.path.dirname(llm_core.__file__))
        self.assertNotEqual(str(root), package)
        self.assertTrue(
            any(os.path.exists(os.path.join(root, m)) for m in ('.claude', '.git')),
            f'{root} carries no repo-root marker — the search fell through',
        )

    def test_both_implementations_of_the_repo_root_agree(self):
        from llm_core import prompts_tree

        self.assertEqual(str(self._root()), str(prompts_tree._get_project_root()))


if __name__ == '__main__':
    unittest.main()
