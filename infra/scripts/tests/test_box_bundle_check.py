"""box_bundle_check.py resolves every import a bundled package can reach for -- the lazy ones
inside functions included, third-party distributions included -- against the interpreter it
runs on. The runner's venv had `requests` alone while llm_core reaches for httpx inside a
function, and the check stayed green (2026-11-30): it only resolved the repo's own names.

    python3 -m unittest discover -s infra/scripts/tests -p test_box_bundle_check.py
"""

import importlib.util
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    'box_bundle_check', os.path.join(HERE, '..', 'box_bundle_check.py')
)
bundle_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundle_check)


class Check(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = tmp.name
        sys.path.insert(0, self.src)
        self.addCleanup(sys.path.remove, self.src)
        # Every test plants its own `pkg`: the previous test's import must not answer for it.
        for name in [m for m in sys.modules if m == 'pkg' or m.startswith('pkg.')]:
            del sys.modules[name]
        importlib.invalidate_caches()

    def package(self, name, **modules):
        d = os.path.join(self.src, name)
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, '__init__.py'), 'w').close()
        for mod, body in modules.items():
            with open(os.path.join(d, f'{mod}.py'), 'w') as fh:
                fh.write(body)

    def check(self, *packages):
        return bundle_check.check(list(packages), set(packages) | {'sibling'}, lambda p: self.src)

    def test_a_lazy_third_party_import_that_is_not_installed_fails_by_name(self):
        self.package(
            'pkg', wire='def complete():\n    import definitely_not_installed_dist\n    return 1\n'
        )
        failures = self.check('pkg')
        self.assertEqual(len(failures), 1, failures)
        self.assertIn(
            'pkg.wire:2 imports definitely_not_installed_dist, not installed (third-party)',
            failures[0],
        )

    def test_stdlib_and_installed_third_party_imports_pass(self):
        self.package(
            'pkg',
            ok='import json\nimport unittest\n\ndef f():\n    import os.path\n    from collections import abc\n    return json, unittest, os, abc\n',
        )
        self.assertEqual(self.check('pkg'), [])

    def test_a_lazy_repo_package_import_still_fails_when_missing(self):
        self.package('pkg', uses='def f():\n    from sibling.leaf import thing\n    return thing\n')
        failures = self.check('pkg')
        self.assertEqual(len(failures), 1, failures)
        self.assertIn('imports sibling.leaf, not installed (repo package)', failures[0])

    def test_a_host_hook_line_is_the_declared_exception(self):
        self.package(
            'pkg', hook='def f():\n    import orchestrator_only  # HOST HOOK\n    return 1\n'
        )
        self.assertEqual(self.check('pkg'), [])

    def test_a_top_level_import_that_fails_is_reported_as_an_import_failure(self):
        self.package('pkg', broken='import definitely_not_installed_dist\n')
        failures = self.check('pkg')
        self.assertTrue(any(f.startswith('import pkg.broken: ') for f in failures), failures)


if __name__ == '__main__':
    unittest.main()
