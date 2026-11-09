"""The backend imports the Claude CLI harness in one module, inside functions, and nowhere
else -- and importing the backend does not load it.

`llm_core.harnesses` drives the `claude` CLI through `claude_agent_sdk`. The hosted image
installs `requirements.txt`, which has no such package (`requirements-desktop.txt` adds it
for the app's own backend), so an import at module level anywhere is green on every test
lane that happens to have the SDK and an ImportError at boot on the server. The one caller
is `devtools/subscription_llm.py`: chat and ticket extraction on a Claude subscription, for
a project on this computer.

AST-based, like `test_host_agent_single_import.py`: the words in a comment or a docstring
must not fail; an import statement must. `llm_core`'s lazy aliases (`llm_core.agent_sdk`,
`from llm_core import sdk_auth`) are the same package by another name and count.

    infra/scripts/backend_tests.sh core.tests.test_harness_single_import
"""

import ast
import os
import subprocess
import sys
import unittest
from pathlib import Path

from django.test import tag

_BACKEND = Path(__file__).resolve().parent.parent.parent
_SEAM = Path('devtools/subscription_llm.py')
_ALIASES = {'agent_sdk', 'sdk_auth', 'sdk_result', 'sdk_select'}


def _is_harness(module, names=()) -> bool:
    parts = (module or '').split('.')
    if parts[0] == 'claude_agent_sdk':
        return True
    if parts[0] != 'llm_core':
        return False
    if len(parts) > 1:
        return parts[1] == 'harnesses' or parts[1] in _ALIASES
    return any(n == 'harnesses' or n in _ALIASES for n in names)


def _imports(tree):
    """`(lineno, inside_a_function)` for every import of the harness in `tree`."""
    local = {
        id(node)
        for fn in ast.walk(tree)
        if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef)
        for node in ast.walk(fn)
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            hit = any(_is_harness(alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            hit = node.level == 0 and _is_harness(node.module, [a.name for a in node.names])
        else:
            continue
        if hit:
            yield node.lineno, id(node) in local


def _sites(path):
    return list(_imports(ast.parse(path.read_text(encoding='utf-8'))))


@tag('desktop')
class TheHarnessIsImportedInOnePlace(unittest.TestCase):
    def test_no_other_production_module_imports_the_harness(self):
        offenders, scanned = [], 0
        for path in sorted(_BACKEND.rglob('*.py')):
            rel = path.relative_to(_BACKEND)
            if any(p in ('__pycache__', 'migrations', 'tests') for p in rel.parts):
                continue
            if rel.name.startswith('test_') or rel.name == 'tests.py' or rel == _SEAM:
                continue
            scanned += 1
            offenders += [f'{rel}:{lineno}' for lineno, _ in _sites(path)]
        self.assertGreater(scanned, 300, 'the walk found almost nothing: wrong root?')
        self.assertEqual(
            offenders,
            [],
            'the hosted image has no claude_agent_sdk -- reach the CLI through '
            f'{_SEAM}:\n' + '\n'.join(offenders),
        )

    def test_every_import_in_the_one_module_is_inside_a_function(self):
        sites = _sites(_BACKEND / _SEAM)
        self.assertTrue(sites, f'{_SEAM} no longer imports the harness: is this gate stale?')
        hoisted = [lineno for lineno, inside in sites if not inside]
        self.assertEqual(hoisted, [], f'{_SEAM} imports the harness at module level')

    def test_importing_the_backend_loads_neither_the_harness_nor_the_sdk(self):
        # A fresh interpreter on THIS lane's settings: the suite's own process may have
        # run a subscription turn already. On the Postgres lane these are hosted settings.
        probe = (
            'import sys, django; django.setup(); import devtools.api, agentbuilder.api_workflow; '
            'import config.urls; '
            "bad = sorted(m for m in sys.modules if m == 'claude_agent_sdk' "
            "or m.startswith(('claude_agent_sdk.', 'llm_core.harnesses'))); "
            'print(bad); sys.exit(1 if bad else 0)'
        )
        ran = subprocess.run(
            [sys.executable, '-c', probe],
            cwd=_BACKEND,
            env=os.environ.copy(),
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(ran.returncode, 0, ran.stdout[-600:] + ran.stderr[-600:])


if __name__ == '__main__':
    unittest.main()
