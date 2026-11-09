"""The background seam's gate: nothing in the backend enqueues a task except `core.background`.

The desktop profile has no broker and no worker. A `.delay(` there does not fail where it
is written: it blocks on a Redis that is not running, or raises deep inside kombu, on a
path nobody exercised. So every enqueue goes through `background.submit`, which picks
celery or the in-process pool from one setting, and this test keeps the count of direct
calls at zero.

AST-based, like `devtools/tests/test_no_direct_vendor_clients.py`: a comment or docstring
saying `.delay(` must not fail; a call spelled `task.delay(...)`, `mod.task.delay(...)` or
`task.apply_async(...)` must.

Production code is every `.py` under `services/backend` except a `tests/` package, a
`test_*.py` or `tests.py` module, `migrations/`, and `core/background.py` itself. Harness,
fixture and seed modules that sit beside the source are production code here.

    infra/scripts/backend_tests.sh core.tests.test_no_direct_enqueue
"""

import ast
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parent.parent.parent
_SEAM = Path('core/background.py')
_ENQUEUE = {'delay', 'apply_async'}


def _enqueue_sites(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in _ENQUEUE:
                yield node.lineno, node.func.attr


def _sites(path):
    return list(_enqueue_sites(ast.parse(path.read_text(encoding='utf-8'))))


class NoDirectEnqueue(unittest.TestCase):
    def test_production_code_enqueues_only_through_the_seam(self):
        offenders = []
        scanned = 0
        for path in sorted(_BACKEND.rglob('*.py')):
            rel = path.relative_to(_BACKEND)
            if any(p in ('__pycache__', 'migrations', 'tests') for p in rel.parts):
                continue
            if rel.name.startswith('test_') or rel.name == 'tests.py' or rel == _SEAM:
                continue
            scanned += 1
            for lineno, attr in _sites(path):
                offenders.append(f'{rel}:{lineno} calls .{attr}( directly')
        self.assertGreater(scanned, 300, 'the walk found almost nothing: wrong root?')
        self.assertEqual(
            offenders,
            [],
            'enqueue through core.background.submit(task, *args) — the desktop profile has '
            'no broker for a direct call to reach:\n' + '\n'.join(offenders),
        )

    def test_the_detector_sees_the_one_real_call(self):
        self.assertEqual([attr for _, attr in _sites(_BACKEND / _SEAM)], ['delay'])


if __name__ == '__main__':
    unittest.main()
