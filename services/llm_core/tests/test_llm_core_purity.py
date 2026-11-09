"""llm_core is a plane-agnostic library, and this test is what makes that a property.

Extracted from services/orchestrator/llm/ (docs/private/ONE_MODEL_LAYER_PLAN.md P1) so that the
local orchestrator, the cloud backend and the runner can share one model layer. The whole
point dies quietly if someone imports a host back in — the package would still work under
the orchestrator and break only when cloud imports it, which is exactly the
green-where-tests-run failure this branch keeps finding. So:

- No module-level import of the orchestrator, any web framework, or Django, anywhere.
- No function-level (lazy) import of a host either. There were three HOST HOOKS into the
  orchestrator; the code they called now lives in `refscope/`. A new one fails here and
  forces the injected-reader-seam design conversation instead of a quiet coupling.

This is an AST check on OUR source, not a `sys.modules` scan: `llm_core/sources/` imports
the `mcp` SDK's client side lazily, and that pulls `starlette` and `uvicorn` into
`sys.modules` transitively — expected, and not what this gate defends. The property it
defends is that our code names no host.
"""

import ast
import unittest
from pathlib import Path

_PKG = Path(__file__).resolve().parent.parent
_FORBIDDEN_TOPLEVEL = ('orchestrator', 'fastapi', 'starlette', 'django', 'ninja', 'uvicorn')

# No host hooks: the three that reached into the orchestrator for ref-scoped reads moved
# into `refscope/` with the code they called. Frozen empty — see the docstring.
_HOST_HOOKS = frozenset()


def _imports(tree):
    """Yield (node, module_root, depth) for every import in the tree.

    depth 0 = module level; anything deeper is inside a function/class body.
    """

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


class LLMCorePurity(unittest.TestCase):
    def _sources(self):
        for path in sorted(_PKG.rglob('*.py')):
            if path.name.startswith('test_'):
                continue
            yield path.relative_to(_PKG).as_posix(), path.read_text(encoding='utf-8')

    def test_no_module_level_host_or_framework_import(self):
        offenders = []
        for rel, src in self._sources():
            for node, root, depth in _imports(ast.parse(src)):
                if depth == 0 and root in _FORBIDDEN_TOPLEVEL:
                    offenders.append(f'{rel}:{node.lineno} imports {root} at module level')
        self.assertEqual(
            offenders,
            [],
            'llm_core must import cleanly on every plane; move the import behind a '
            'documented HOST HOOK or invert the dependency:\n' + '\n'.join(offenders),
        )

    def test_lazy_host_imports_are_exactly_the_documented_hooks(self):
        found = set()
        unmarked = []
        for rel, src in self._sources():
            lines = src.splitlines()
            for node, root, depth in _imports(ast.parse(src)):
                if depth > 0 and root == 'orchestrator':
                    found.add((rel, root))
                    span = '\n'.join(lines[node.lineno - 1 : (node.end_lineno or node.lineno)])
                    if 'HOST HOOK' not in span:
                        unmarked.append(f'{rel}:{node.lineno}')
        self.assertEqual(unmarked, [], 'host imports must carry the HOST HOOK marker')
        self.assertEqual(
            found,
            set(_HOST_HOOKS),
            'the host-hook set changed — that is a design decision '
            '(docs/private/ONE_MODEL_LAYER_PLAN.md §2), not a convenience; update the plan first',
        )

    def test_catalog_sibling_is_present(self):
        # One of the three generated trees; byte-lockstep is gen_model_catalog.py --check's job,
        # existence is ours — a deleted sibling would resurrect the parent reach-back.
        self.assertTrue((_PKG / 'catalog' / 'model_catalog_gen.py').exists())


if __name__ == '__main__':
    unittest.main()
