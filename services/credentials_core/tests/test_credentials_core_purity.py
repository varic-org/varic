"""credentials_core is plane-agnostic, and this test is what makes that a property.

Run from services/:
    python -m unittest credentials_core.tests.test_credentials_core_purity -v

The package exists so the cloud backend, the local orchestrator and the runner cannot
disagree about which credential acts. That dies quietly the moment someone imports a host
back in: the package would still work under whichever plane the author was standing on and
break only under the other — the green-where-tests-run failure this repo keeps finding.

Stricter than `llm_core`'s twin on purpose: llm_core carries three documented HOST HOOKs,
this package carries ZERO. Precedence resolution needs a store, and a store is an argument,
not an import. A lazy host import here would be someone reaching for a Django model from
inside `resolve()`, which is exactly the coupling the Protocol exists to prevent — so lazy
imports fail too, and force the design conversation rather than a quiet dependency.

Discovery is `rglob`, not a hand-written list: a stale glob matches nothing and passes over
an empty haystack, so the sibling test below asserts the haystack is not empty.
"""

import ast
import unittest
from pathlib import Path

_PKG = Path(__file__).resolve().parent.parent
_FORBIDDEN = ('orchestrator', 'fastapi', 'starlette', 'django', 'ninja', 'uvicorn')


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
        if path.name.startswith('test_'):
            continue
        yield path.relative_to(_PKG).as_posix(), path.read_text(encoding='utf-8')


class CredentialsCorePurity(unittest.TestCase):
    def test_the_scan_actually_sees_the_package(self):
        # The haystack check. Every assertion below is vacuously true over an empty
        # generator, and a rename or a moved package is precisely how that happens.
        found = {rel for rel, _ in sources()}
        self.assertTrue({'spec.py', 'registry.py', 'resolve.py'} <= found, found)

    def test_no_module_level_host_or_framework_import(self):
        offenders = []
        for rel, src in sources():
            for node, root, depth in _imports(ast.parse(src)):
                if depth == 0 and root in _FORBIDDEN:
                    offenders.append(f'{rel}:{node.lineno} imports {root} at module level')
        self.assertEqual(
            offenders,
            [],
            'credentials_core must import cleanly on every plane; the host belongs behind '
            'the CredentialStore protocol, not behind an import:\n' + '\n'.join(offenders),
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
            'this package has no host hooks by design — pass a store instead:\n'
            + '\n'.join(offenders),
        )


if __name__ == '__main__':
    unittest.main()
