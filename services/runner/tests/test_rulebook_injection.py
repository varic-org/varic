import os
import subprocess
import tempfile
import unittest

from runner import main


def _git(cwd, *args):
    return subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True, check=True)


class TestRulebookNeverCommitted(unittest.TestCase):
    """Credibility-critical invariant: the runner-injected CODEBASE_RULEBOOK.md can NEVER
    land in the customer's repo/PR. _protect_worktree writes it to .git/info/exclude so
    git add -A on every orchestrator path skips it."""

    def test_pattern_registered(self):
        self.assertIn('CODEBASE_RULEBOOK.md', main._RUNNER_INJECTED_PATTERNS)

    def test_rulebook_not_staged_after_add_all(self):
        with tempfile.TemporaryDirectory() as d:
            _git(d, 'init')
            _git(d, 'config', 'user.email', 't@t.t')
            _git(d, 'config', 'user.name', 't')
            # a real customer file the run legitimately produces
            with open(os.path.join(d, 'feature.py'), 'w') as f:
                f.write('x = 1\n')

            main._protect_worktree(d)

            # runner injects the rulebook AFTER protection (mirrors _run_cell)
            with open(os.path.join(d, 'CODEBASE_RULEBOOK.md'), 'w') as f:
                f.write('# Codebase Rulebook\n\n## tests\n')

            _git(d, 'add', '-A')
            staged = _git(d, 'diff', '--cached', '--name-only').stdout.split()

            self.assertIn('feature.py', staged)
            self.assertNotIn('CODEBASE_RULEBOOK.md', staged)

            # and it is fully invisible to status (not even untracked-listed)
            porcelain = _git(d, 'status', '--porcelain').stdout
            self.assertNotIn('CODEBASE_RULEBOOK.md', porcelain)


if __name__ == '__main__':
    unittest.main()
