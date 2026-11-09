"""`integrations` is plane-agnostic, and this test is what makes that a property.

Run from services/:
    python -m unittest integrations.tests.test_integrations_purity -v

The package exists so the cloud backend and the local orchestrator run a database node —
and read the connector catalog — through ONE package. That dies quietly the moment someone
imports a host back in: the package would still work under whichever plane the author was
standing on and break only under the other — the green-where-tests-run failure this repo
keeps finding.

Same contract as `credentials_core`'s twin: ZERO host hooks. A connection is resolved by a
closure the plane hands in, and the failure the plane wants raised is a callable it hands
in — neither is an import. Lazy host imports fail too.

One rule of its own: every DRIVER is lazy. An engine's driver (`Engine.driver`, read from
the registry so the rule covers an engine added tomorrow) may be imported only inside a
function, so the package loads on a machine without it and refuses with a sentence instead
of an ImportError at import time (the desktop runtime is the machine that matters).

Discovery is `rglob`, not a hand-written list: a stale glob matches nothing and passes over
an empty haystack, so the first test asserts the haystack is not empty.
"""

import ast
import unittest
from pathlib import Path

from integrations.database import engine_for, engine_ids

_PKG = Path(__file__).resolve().parent.parent
_FORBIDDEN = ('orchestrator', 'fastapi', 'starlette', 'django', 'ninja', 'uvicorn')


def _drivers():
    return {engine_for(i).driver for i in engine_ids()}


def _imports(tree):
    """Yield (node, module_root, depth) for every import. depth 0 = module level."""

    def walk(node, depth):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Import):
                for alias in child.names:
                    yield child, alias.name.split('.')[0], depth
            elif isinstance(child, ast.ImportFrom):
                if child.level == 0 and child.module:
                    yield child, child.module.split('.')[0], depth
            else:
                bump = isinstance(
                    child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
                )
                yield from walk(child, depth + (1 if bump else 0))

    yield from walk(tree, 0)


def sources():
    """Every non-test module in the package, as (relative path, source)."""
    for path in sorted(_PKG.rglob('*.py')):
        if path.name.startswith('test_') or path.name.startswith('_'):
            continue
        yield path.relative_to(_PKG).as_posix(), path.read_text(encoding='utf-8')


class IntegrationsPurity(unittest.TestCase):
    def test_the_scan_actually_sees_the_package(self):
        # The haystack check. Every assertion below is vacuously true over an empty
        # generator, and a rename or a moved package is precisely how that happens.
        found = {rel for rel, _ in sources()}
        expected = {
            'catalog.py',
            'discover.py',
            'database/live.py',
            'database/nodes.py',
            'database/errors.py',
            'database/postgres.py',
            'database/mysql.py',
            'mcp/sentry.py',
        }
        self.assertTrue(expected <= found, found)
        self.assertTrue(_drivers(), 'no engine registered — the driver rule would check nothing')

    def test_no_module_level_host_or_framework_import(self):
        offenders = []
        for rel, src in sources():
            for node, root, depth in _imports(ast.parse(src)):
                if depth == 0 and root in _FORBIDDEN:
                    offenders.append(f'{rel}:{node.lineno} imports {root} at module level')
        self.assertEqual(
            offenders,
            [],
            'integrations must import cleanly on every plane; the host belongs behind the '
            'resolver closure, not behind an import:\n' + '\n'.join(offenders),
        )

    def test_no_lazy_host_import_either(self):
        offenders = []
        for rel, src in sources():
            for node, root, depth in _imports(ast.parse(src)):
                if depth > 0 and root in _FORBIDDEN:
                    offenders.append(f'{rel}:{node.lineno} imports {root} inside a function')
        self.assertEqual(
            offenders,
            [],
            'this package has no host hooks by design — pass a resolver instead:\n'
            + '\n'.join(offenders),
        )

    def test_no_engine_driver_is_imported_at_module_level(self):
        drivers = _drivers()
        offenders = []
        for rel, src in sources():
            for node, root, depth in _imports(ast.parse(src)):
                if depth == 0 and root in drivers:
                    offenders.append(f'{rel}:{node.lineno} imports {root} at module level')
        self.assertEqual(
            offenders,
            [],
            'the package must load without the driver and refuse with a sentence at use:\n'
            + '\n'.join(offenders),
        )


if __name__ == '__main__':
    unittest.main()
