"""The backend imports `host_agent` in one module, inside a function, and nowhere else.

The hosted image does not ship `host_agent` (`Dockerfile.prod` never copies it): it is the
agent a customer's box runs. The desktop profile calls its executor in-process, from
`devtools/box_transport/inproc.py`. A second import anywhere else — or that one hoisted to
module level, where merely importing the package pulls it in — is green on a laptop and on
every test lane (both have the source tree) and an ImportError at boot on the server.

AST-based, like `test_no_direct_enqueue.py`: the words `host_agent` in a comment, a docstring
or a `patch('host_agent....')` string must not fail; an `import host_agent...` or a
`from host_agent... import ...` statement must.

Production code is every `.py` under `services/backend` except a `tests/` package, a
`test_*.py` or `tests.py` module and `migrations/`.

    infra/scripts/backend_tests.sh core.tests.test_host_agent_single_import
"""

import ast
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parent.parent.parent
_SEAM = Path('devtools/box_transport/inproc.py')


def _is_host_agent(name) -> bool:
    return (name or '').split('.')[0] == 'host_agent'


def _imports(tree):
    """`(lineno, inside_a_function)` for every import of `host_agent` in `tree`."""
    local = {
        id(node)
        for fn in ast.walk(tree)
        if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef)
        for node in ast.walk(fn)
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            hit = any(_is_host_agent(alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            hit = node.level == 0 and _is_host_agent(node.module)
        else:
            continue
        if hit:
            yield node.lineno, id(node) in local


def _sites(path):
    return list(_imports(ast.parse(path.read_text(encoding='utf-8'))))


class HostAgentIsImportedInOnePlace(unittest.TestCase):
    def test_no_other_production_module_imports_host_agent(self):
        offenders = []
        scanned = 0
        for path in sorted(_BACKEND.rglob('*.py')):
            rel = path.relative_to(_BACKEND)
            if any(p in ('__pycache__', 'migrations', 'tests') for p in rel.parts):
                continue
            if rel.name.startswith('test_') or rel.name == 'tests.py' or rel == _SEAM:
                continue
            scanned += 1
            offenders += [f'{rel}:{lineno} imports host_agent' for lineno, _ in _sites(path)]
        self.assertGreater(scanned, 300, 'the walk found almost nothing: wrong root?')
        self.assertEqual(
            offenders,
            [],
            'the hosted image has no host_agent — reach it through devtools.box_rpc, which '
            f'imports it only in {_SEAM}:\n' + '\n'.join(offenders),
        )

    def test_the_one_import_is_inside_a_function(self):
        sites = _sites(_BACKEND / _SEAM)
        self.assertEqual(len(sites), 1, f'{_SEAM} imports host_agent {len(sites)} times')
        self.assertTrue(sites[0][1], f'{_SEAM} imports host_agent at module level')


if __name__ == '__main__':
    unittest.main()
