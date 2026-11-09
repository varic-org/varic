import ast
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent
FORBIDDEN = ('django', 'opentelemetry')


class AgentsCorePurity(unittest.TestCase):
    def test_no_module_imports_django_or_opentelemetry(self):
        sources = [p for p in PKG.rglob('*.py') if 'tests' not in p.relative_to(PKG).parts]
        self.assertIn(PKG / 'turn.py', sources)
        found = []
        for path in sources:
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                names = (
                    [a.name for a in node.names]
                    if isinstance(node, ast.Import)
                    else [node.module or '']
                    if isinstance(node, ast.ImportFrom) and node.level == 0
                    else []
                )
                found += [f'{path.name}: {n}' for n in names if n.split('.')[0] in FORBIDDEN]
        self.assertEqual(found, [])


if __name__ == '__main__':
    unittest.main()
