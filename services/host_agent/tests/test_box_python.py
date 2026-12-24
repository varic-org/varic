"""Every package a worker box installs runs on its distro's Python 3.10.

The packages are the ones `services/host_agent/pyproject.toml` ships. A 3.11-only spelling in
any of them stops the box agent from starting, or fails a run on the box, while every test on
the newer interpreter here still passes.
"""

import ast
import re
import unittest
from pathlib import Path

SERVICES = Path(__file__).resolve().parents[2]
PYPROJECT = SERVICES / 'host_agent' / 'pyproject.toml'

#: Module attributes that do not exist on 3.10.
ATTRS = {('datetime', 'UTC'), ('asyncio', 'timeout'), ('asyncio', 'TaskGroup')}
#: Names imported from a module that does not have them on 3.10.
FROM = {'datetime': {'UTC'}, 'typing': {'Self', 'Never', 'LiteralString', 'assert_never'}}
MODULES = {'tomllib'}
GROUPS = {'ExceptionGroup', 'BaseExceptionGroup'}


def packages() -> list[str]:
    found = re.search(r'^include = \[(.*?)\]', PYPROJECT.read_text(), re.M)
    return [p.strip(' "*') for p in found.group(1).split(',')]


def _falls_back(node) -> bool:
    """A `try` whose `except ImportError` covers an interpreter without the module."""
    if not isinstance(node, ast.Try):
        return False
    caught = [h.type for h in node.handlers if h.type is not None]
    return any(
        isinstance(c, ast.Name) and c.id in ('ImportError', 'ModuleNotFoundError') for c in caught
    )


def problems(path: Path) -> list[str]:
    source = path.read_text()
    tree = ast.parse(source, feature_version=(3, 10))
    found, backported = [], False
    guarded = {id(n) for t in ast.walk(tree) if _falls_back(t) for b in t.body for n in ast.walk(b)}
    for node in ast.walk(tree):
        if id(node) in guarded:
            continue
        if isinstance(node, ast.ImportFrom):
            if node.module == 'exceptiongroup':
                backported = True
            for alias in node.names:
                if alias.name in FROM.get(node.module or '', ()):
                    found.append(f'{node.lineno}: from {node.module} import {alias.name}')
        elif isinstance(node, ast.Import):
            found += [f'{node.lineno}: import {a.name}' for a in node.names if a.name in MODULES]
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if (node.value.id, node.attr) in ATTRS:
                found.append(f'{node.lineno}: {node.value.id}.{node.attr}')
    if not backported:
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        found += [f'{name} without the exceptiongroup backport' for name in sorted(names & GROUPS)]
    return found


class BoxPython(unittest.TestCase):
    def test_the_shipped_packages_are_read(self):
        self.assertIn('agents_core', packages())
        self.assertIn('host_agent', packages())

    def test_no_shipped_module_needs_python_3_11(self):
        bad = {}
        for package in packages():
            for path in sorted((SERVICES / package).rglob('*.py')):
                if 'tests' in path.relative_to(SERVICES).parts:
                    continue
                with self.subTest(path=str(path.relative_to(SERVICES))):
                    try:
                        found = problems(path)
                    except SyntaxError as exc:
                        found = [f'{exc.lineno}: syntax 3.10 cannot parse']
                    if found:
                        bad[str(path.relative_to(SERVICES))] = found
        self.assertEqual(bad, {})


if __name__ == '__main__':
    unittest.main()
