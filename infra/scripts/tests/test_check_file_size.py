"""The ratchet must bite in all four directions — and stay quiet on an improvement.

Run: python3 -m unittest discover -s infra/scripts -p 'test_check_*.py'

WHY THIS FILE EXISTS. A size gate has exactly one job and two ways to fail at it silently.
If it only rejects NEW files over the ceiling, the 145 grandfathered ones grow forever and
the baseline becomes the norm — which is precisely how the old prose rule in
CODEBASE_RULEBOOK.md drifted from "api.py is 4,318 lines" to 10,427 with nothing noticing.
If it only checks the baseline, a brand-new 2,000-line module sails through.

So both directions are pinned here, plus the two bookkeeping cases that keep the list
honest: a stale entry must fail (or deleted files leave the list lying), and a file that
shrinks must NOT fail (or the gate punishes the exact behaviour it exists to encourage).

Each test builds a throwaway git repo and points the checker at it, because the checker
reads `git ls-files` — index-based on purpose, so pre-commit sees staged files and CI sees
committed ones.
"""

import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import check_file_size as chk  # noqa: E402


class RatchetTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = self.tmp.name
        subprocess.run(['git', 'init', '-q', self.repo], check=True)
        # Point the module at the throwaway repo, and restore afterwards.
        self._root, self._baseline = chk.ROOT, chk.BASELINE
        chk.ROOT = self.repo
        chk.BASELINE = os.path.join(self.repo, 'baseline.txt')
        self.addCleanup(self._restore)

    def _restore(self):
        chk.ROOT, chk.BASELINE = self._root, self._baseline

    def _write(self, rel, lines):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write('x = 1\n' * lines)
        subprocess.run(['git', '-C', self.repo, 'add', rel], check=True)

    def _run(self, argv=()):
        """Returns (exit_code, stdout)."""
        import contextlib
        import io

        buf = io.StringIO()
        old = sys.argv
        sys.argv = ['check_file_size.py', *argv]
        try:
            with contextlib.redirect_stdout(buf):
                code = chk.main()
        finally:
            sys.argv = old
        return code, buf.getvalue()

    # ── the two directions that matter ────────────────────────────────────────

    def test_a_new_file_over_the_ceiling_fails(self):
        self._write('svc/big.py', chk.CEILING + 1)
        code, out = self._run()
        self.assertEqual(code, 1)
        self.assertIn('not baselined', out)
        self.assertIn('svc/big.py', out)

    def test_a_baselined_file_that_grows_fails(self):
        self._write('svc/big.py', chk.CEILING + 10)
        self._run(['--update'])
        self._write('svc/big.py', chk.CEILING + 11)  # one line bigger
        code, out = self._run()
        self.assertEqual(code, 1)
        self.assertIn('GREW', out)

    # ── and the two that keep the list honest ─────────────────────────────────

    def test_a_baselined_file_that_shrinks_passes(self):
        """The gate must never punish the improvement it exists to encourage."""
        self._write('svc/big.py', chk.CEILING + 50)
        self._run(['--update'])
        self._write('svc/big.py', chk.CEILING + 10)
        code, out = self._run()
        self.assertEqual(code, 0, out)
        self.assertIn('shrank', out)

    def test_a_stale_baseline_entry_fails(self):
        """A file that drops under the ceiling must leave the list, or it lies."""
        self._write('svc/big.py', chk.CEILING + 5)
        self._run(['--update'])
        self._write('svc/big.py', 10)
        code, out = self._run()
        self.assertEqual(code, 1)
        self.assertIn('no longer apply', out)

    def test_a_file_under_the_ceiling_is_ignored_entirely(self):
        self._write('svc/small.py', chk.CEILING - 1)
        code, out = self._run()
        self.assertEqual(code, 0, out)

    # ── scope ─────────────────────────────────────────────────────────────────

    def test_generated_and_vendored_paths_are_out_of_scope(self):
        """Same exclusions as ruff. A generated file is byte-compared to its generator,
        so 'split it' is not an available action."""
        for rel in (
            'services/llm_core/catalog/model_catalog_gen.py',
            'services/backend/devtools/migrations/0001_initial.py',
            'node_modules/pkg/index.js',
            'apps/desktop/build/py-runtime/lib/thing.py',
        ):
            self._write(rel, chk.CEILING + 100)
        code, out = self._run()
        self.assertEqual(code, 0, out)

    def test_typescript_is_in_scope_too(self):
        """ESLint has max-lines and ruff has no file-length rule; this script is the one
        place the ceiling lives, so it must actually cover the TS side."""
        self._write('apps/frontend/src/Big.tsx', chk.CEILING + 1)
        code, out = self._run()
        self.assertEqual(code, 1)
        self.assertIn('Big.tsx', out)


if __name__ == '__main__':
    unittest.main()
