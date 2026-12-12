"""The build gate on a Python repo: with no package.json it RUNS the repo's own tests.

Real execution against throwaway repos — the gate is the one thing that runs the code, so
these tests run it too. HOME is pointed at the temp dir for every run.

    python3 -m unittest runner.tests.test_python_test_gate -v
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from runner import main

gates = main._gates_mod

PASSING = 'import unittest\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertEqual(1, 1)\n'
FAILING = 'import unittest\n\nclass T(unittest.TestCase):\n    def test_bad(self):\n        self.assertEqual(1, 2)\n'


class PythonTestGateTests(unittest.TestCase):
    def _repo(self, files):
        tmp = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, tmp, True)
        for name, body in files.items():
            with open(os.path.join(tmp, name), 'w') as f:
                f.write(body)
        env = patch.dict(os.environ, {'HOME': tmp})
        env.start()
        self.addCleanup(env.stop)
        return tmp

    def test_passing_tests_pass(self):
        tmp = self._repo({'app.py': 'X = 1\n', 'test_app.py': PASSING})
        fails, note = main._build_gate(tmp)
        self.assertEqual(fails, [])
        self.assertTrue(note.startswith('passed ('), note)

    def test_failing_tests_fail_like_a_broken_build(self):
        tmp = self._repo({'app.py': 'X = 1\n', 'test_app.py': FAILING})
        fails, note = main._build_gate(tmp)
        self.assertEqual(note, 'failed')
        self.assertEqual(len(fails), 1)
        self.assertTrue(fails[0].startswith('test gate failed:'), fails[0])
        self.assertIn('test_bad', fails[0])

    def test_unittest_fallback_without_pytest(self):
        tmp = self._repo({'requirements.txt': '', 'test_app.py': FAILING})
        with patch.object(gates, '_has_pytest', return_value=False):
            fails, note = main._build_gate(tmp)
        self.assertEqual(note, 'failed')
        self.assertIn('test_bad', fails[0])
        tmp = self._repo({'requirements.txt': '', 'test_app.py': PASSING})
        with patch.object(gates, '_has_pytest', return_value=False):
            self.assertEqual(main._build_gate(tmp), ([], 'passed (python3 -m unittest discover)'))

    def test_pytest_style_tests_without_pytest_are_not_called_missing(self):
        """`unittest discover` collects nothing from plain `def test_*` functions, and said
        "no tests found" about a repo whose `test_calc.py` sat at its root."""
        tmp = self._repo({'calc.py': 'X = 1\n', 'test_calc.py': 'def test_add():\n    assert 1\n'})
        with patch.object(gates, '_has_pytest', return_value=False):
            self.assertEqual(
                main._build_gate(tmp), ([], 'skipped(tests need pytest, which is not installed)')
            )

    def test_leaves_no_cache_in_the_worktree(self):
        # The worktree is committed; a __pycache__ or .pytest_cache must never ride along.
        tmp = self._repo({'app.py': 'X = 1\n', 'test_app.py': 'import app\n' + PASSING})
        main._build_gate(tmp)
        self.assertEqual(sorted(os.listdir(tmp)), ['app.py', 'test_app.py'])

    def test_python_project_without_tests_skips(self):
        tmp = self._repo({'pyproject.toml': '[project]\nname = "x"\n'})
        self.assertEqual(main._build_gate(tmp), ([], 'skipped(no tests found)'))

    def test_nothing_detectable_skips_with_reason(self):
        tmp = self._repo({'README.md': 'hi\n'})
        self.assertEqual(main._build_gate(tmp), ([], 'skipped(no package.json or python project)'))

    def test_timeout_is_honest_skip(self):
        tmp = self._repo({'test_app.py': PASSING})
        with (
            patch.object(gates, '_has_pytest', return_value=True),
            patch.object(
                main.subprocess, 'run', side_effect=main.subprocess.TimeoutExpired('py', 420)
            ),
        ):
            self.assertEqual(main._build_gate(tmp), ([], 'skipped(tests timed out)'))

    def test_a_test_run_the_kernel_killed_is_an_honest_skip(self):
        # An OOM kill is a SIGKILL: the runner survives it now (OOMPolicy=continue), and a
        # fail here would run fix attempts and then delete the ticket's committed branch.
        killed = 'import os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n'
        # Forcing pytest "on" where python3 has none only tests the image (CI's has none).
        real = gates._has_pytest(shutil.which('python3') or 'python3')
        for has_pytest in {real, False}:
            tmp = self._repo({'test_app.py': killed + PASSING})
            with patch.object(gates, '_has_pytest', return_value=has_pytest):
                self.assertEqual(
                    main._build_gate(tmp), ([], 'skipped(tests ran out of memory)'), has_pytest
                )

    def test_missing_third_party_dep_is_a_skip_not_a_fail(self):
        # The gate installs nothing, so a ticket's new dep is unjudgeable here — not broken.
        imp = 'import not_installed_pkg_xyz\n' + PASSING
        # Forcing pytest "on" where python3 has none only tests the image (CI's has none).
        real = gates._has_pytest(shutil.which('python3') or 'python3')
        for has_pytest in {real, False}:
            tmp = self._repo({'requirements.txt': '', 'test_app.py': imp})
            with patch.object(gates, '_has_pytest', return_value=has_pytest):
                self.assertEqual(main._build_gate(tmp), ([], 'skipped(deps unavailable)'))

    def test_missing_own_module_still_fails(self):
        # `app/` exists, so `app.gone` missing is the ticket breaking its own code.
        tmp = self._repo({'test_app.py': 'import app.gone\n' + PASSING})
        os.mkdir(os.path.join(tmp, 'app'))
        self.assertEqual(main._build_gate(tmp)[1], 'failed')

    def test_deps_file_changed_vs_base_is_unanswerable(self):
        tmp = self._repo({'requirements.txt': '', 'test_app.py': PASSING})
        git = ['git', '-C', tmp, '-c', 'user.email=t@t', '-c', 'user.name=t']
        subprocess.run(['git', 'init', '-q', tmp], check=True)
        subprocess.run(git + ['add', '-A'], check=True)
        subprocess.run(git + ['commit', '-qm', 'base'], check=True)
        base = subprocess.run(
            git + ['rev-parse', 'HEAD'], capture_output=True, text=True, check=True
        ).stdout.strip()
        with open(os.path.join(tmp, 'requirements.txt'), 'w') as f:
            f.write('requests\n')
        with open(os.path.join(tmp, 'test_app.py'), 'w') as f:
            f.write(FAILING)
        fails, note = main._build_gate_baselined(tmp, base)
        self.assertEqual(fails, [])
        self.assertIn('deps changed', note)

    def test_tooling_only_package_json_falls_through_to_python(self):
        tmp = self._repo({'test_app.py': FAILING})
        with open(os.path.join(tmp, 'package.json'), 'w') as f:
            json.dump({'scripts': {'prepare': 'husky'}}, f)
        fails, note = main._build_gate(tmp)
        self.assertEqual(note, 'failed')
        self.assertIn('test_bad', fails[0])


if __name__ == '__main__':
    unittest.main()
