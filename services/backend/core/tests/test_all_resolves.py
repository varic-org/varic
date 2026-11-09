"""Every name a backend module lists in `__all__` is a name that module has.

`from devtools.models import *` raised `AttributeError` for months: the preview removal
deleted two models and left their names in the list, and nothing imports with a star, so
nothing noticed. Every module under `services/backend` that declares `__all__` is imported
here and each listed name looked up on it.

    infra/scripts/backend_tests.sh core.tests.test_all_resolves
"""

import ast
import importlib
from pathlib import Path

from django.test import SimpleTestCase, tag

_BACKEND = Path(__file__).resolve().parent.parent.parent


def _declaring_modules():
    for path in sorted(_BACKEND.rglob('*.py')):
        rel = path.relative_to(_BACKEND)
        if {'migrations', 'node_modules'} & set(rel.parts):
            continue
        tree = ast.parse(path.read_text(encoding='utf-8'))
        if any(
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == '__all__' for t in node.targets)
            for node in tree.body
        ):
            parts = rel.with_suffix('').parts
            yield '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)


@tag('desktop')
class EveryExportedNameExists(SimpleTestCase):
    def test_each_name_in_all_is_on_its_module(self):
        modules = list(_declaring_modules())
        self.assertIn('devtools.models', modules)
        stale = {}
        for name in modules:
            module = importlib.import_module(name)
            missing = [n for n in module.__all__ if not hasattr(module, n)]
            if missing:
                stale[name] = missing
        self.assertEqual(stale, {})

    def test_the_models_package_survives_a_star_import(self):
        namespace = {}
        exec('from devtools.models import *', namespace)  # noqa: S102
        self.assertIn('DevToolsTicket', namespace)
