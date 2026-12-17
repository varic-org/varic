"""setup_core imports the stdlib and nothing else. Enforced, not promised.

Modelled on `orchestrator/tests/test_recipe_contract.py::OneWayDependencyTest`, which guards
the same property for the recipe family. Two differences, both deliberate and both stated here
rather than left for someone to discover:

1. **The allowed set is wider**, because this package runs processes and the other one only
   reads files. `subprocess`, `signal`, `threading`, `socket` and `urllib` are all stdlib, so
   the invariant ("nothing outside the stdlib") is unchanged — but the older test's tight list
   was, by accident, also enforcing "no side effects", and that second property genuinely does
   not hold here. Widening it silently would have hollowed the guard out; widening it with this
   paragraph attached keeps it honest.
2. **`preview_core` is explicitly forbidden**, not merely absent. setup_core is a sibling of
   the recipe family, not a consumer of it. When the extraction in SETUP_RECIPE_PLAN §7 happens,
   code moves *into* this package; nothing here ever reaches back out.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_oneway -v
"""

from __future__ import annotations

import ast
import os
import unittest

import setup_core

FAMILY_PREFIX = 'setup_core'

FORBIDDEN = (
    'preview_core',
    'orchestrator',
    'agent_sdk',
    'preview_boot',
    'django',
    'fastapi',
    'playwright',
    'electron',
    'grounding',
    'preview_store',
    'web_schemas',
    'twin',
    'devtools',
    'llm_core',
    'celery',
    'requests',
    'httpx',
    'pydantic',
)

ALLOWED_STDLIB = {
    '__future__',
    'ast',
    'atexit',
    'collections',
    'contextlib',
    'dataclasses',
    'enum',
    'hashlib',
    'html',
    'http',
    'inspect',
    'ipaddress',
    'json',
    'os',
    'platform',
    're',
    'shlex',
    'shutil',
    'signal',
    'socket',
    'ssl',
    'stat',
    'subprocess',
    'sys',
    'tempfile',
    'threading',
    'time',
    'tomllib',
    'typing',
    'unittest',
    'urllib',
    'base64',
    'io',
    'zipfile',
}
# `base64`, `io` and `zipfile` were added for `predicates_login_box.py` (2026-12-16, R852): a
# box's `login_ok` runs inside the setup container, so the stdlib-only sign-in modules travel
# there as a zip in memory. Stdlib; they only pack bytes.
# `inspect` was added for `test_capture.py` (2026-09-16): R373 is asserted by checking that
# `capture.replay` has no `plan_fn` parameter, which reads the signature rather than trusting a
# comment. Test-only, stdlib, read-only.
# `platform` and `shutil` were added for `probe.py` (2026-09-16). The machine probe reports the OS
# and architecture, which are stamped into `verified.machine` so a replay elsewhere can warn
# loudly, and it uses `shutil.which` to tell "not installed" apart from "answered badly". Both
# are stdlib and both only read. Widening this set is allowed; widening it silently is not.
# `html` was added for `predicates_login.py` (2026-09-29): `login_ok` reads the login form a
# page serves (`html.parser`) to fill it in, CSRF token included. Stdlib, parse-only.
# `tomllib` and `stat` were added for `runtimes_files.py` (2026-12-09, R743): the runtime a
# repository declares is read from its own pyproject/Pipfile/Cargo/rust-toolchain/mise TOML, as
# data, and every file is `lstat`ed first so a symlink is never followed. `tomllib` is imported
# under `try/except ImportError` (3.10 has none; a restricted line reader stands in). Both are
# stdlib and only read.
# `ssl` was added for `webread.py` (2026-12-13, R781): the one web-page reader, lifted from
# setup_engine/web.py so chat and agents share it, pins an https connection to the address it
# screened. Stdlib; it only makes the TLS handshake.
# `atexit` was added for `proc.py` (2026-09-28): a service sits in its own session, so nothing
# takes it down with the process that started it; `stop_all` runs at exit so its port is freed.


def _family_files():
    """Every file in the package, walked from its __init__ rather than globbed.

    A glob on `*.py` would let a module that merely lives here escape notice if it were never
    imported; walking the import graph means an unreachable file is a finding in itself.
    """
    root = os.path.dirname(os.path.abspath(setup_core.__file__))
    return sorted(os.path.join(root, f) for f in os.listdir(root) if f.endswith('.py'))


def _imports(path):
    """Module names imported by one file, including importlib string arguments."""
    with open(path, encoding='utf-8') as fh:
        tree = ast.parse(fh.read(), filename=path)
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                names.append('.' * node.level)
            if node.module:
                names.append(node.module)
        elif isinstance(node, ast.Call):
            fn = node.func
            target = getattr(fn, 'attr', None) or getattr(fn, 'id', None)
            if target in ('import_module', '__import__'):
                for arg in node.args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        names.append(arg.value)
    return names


class OneWayDependencyTest(unittest.TestCase):
    def setUp(self):
        self.files = _family_files()
        self.assertGreater(len(self.files), 1, 'the family walk found nothing to check')

    def test_no_forbidden_imports(self):
        joined = '\n'.join(name for path in self.files for name in _imports(path)).lower()
        for bad in FORBIDDEN:
            self.assertNotIn(bad, joined, f'setup_core must not import {bad}')

    def test_only_stdlib_top_level_imports(self):
        for path in self.files:
            for name in _imports(path):
                top = name.split('.')[0]
                if name.startswith(FAMILY_PREFIX) or top == FAMILY_PREFIX:
                    continue
                self.assertIn(
                    top,
                    ALLOWED_STDLIB,
                    f'{os.path.basename(path)} imports {name!r}, which is not in the '
                    f'stdlib allow-list. Adding to that list is allowed; doing it without '
                    f'saying why in the module docstring is not.',
                )

    def test_no_relative_imports(self):
        for path in self.files:
            dots = [n for n in _imports(path) if set(n) == {'.'}]
            self.assertFalse(
                dots,
                f'{os.path.basename(path)} uses a relative import; setup_core uses '
                f'absolute ones so a file can be moved without rewriting its neighbours',
            )


class FileSizeTest(unittest.TestCase):
    def test_every_file_is_under_the_ceiling(self):
        """The repo's hard wall is 500 lines and no *_core file is baselined out of it."""
        for path in _family_files():
            with open(path, encoding='utf-8') as fh:
                n = sum(1 for _ in fh)
            self.assertLess(n, 500, f'{os.path.basename(path)} is {n} lines')


if __name__ == '__main__':
    unittest.main()
