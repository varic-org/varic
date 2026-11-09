"""P2's exit gate: the cloud plane constructs no vendor HTTP client directly.

Twelve inline `anthropic.Anthropic(...)` constructions across nine files are what let
the 2026-09-04 audit's wrong-vendor-spend family exist: every constructor is a place a
credential can be spent, and a constructor everyone builds inline is a seam nobody can
gate. They all route through `llm_core.providers.vendor_http` now (docs/private/ONE_MODEL_LAYER_PLAN.md
P2), and this test is what keeps the count at zero — the same move
`check_no_vendor_hosts.py` is proposed to make for hostnames in ON_PREM_PLAN §5.

AST-based, not regex: a comment or docstring mentioning the class must not fail, and a
call spelled `anthropic.Anthropic(...)`, `_anthropic.AsyncAnthropic(...)` or a bare
`Anthropic(...)` must, however it was imported. Tests are exempt — patching the class
at its source (`patch('anthropic.Anthropic', ...)`) is exactly how the suite pins the
seam without spending anything.
"""

import ast
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parent.parent.parent
_CLIENT_NAMES = {'Anthropic', 'AsyncAnthropic', 'AnthropicBedrock', 'AnthropicVertex'}


def _construction_sites(tree):
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = None
        if isinstance(func, ast.Attribute):
            name = func.attr
        elif isinstance(func, ast.Name):
            name = func.id
        if name in _CLIENT_NAMES:
            yield node.lineno, name


class NoDirectVendorClients(unittest.TestCase):
    def test_cloud_production_code_builds_no_vendor_client(self):
        offenders = []
        for path in sorted(_BACKEND.rglob('*.py')):
            rel = path.relative_to(_BACKEND)
            parts = rel.parts
            if any(p in ('__pycache__', 'migrations', 'preview_core') for p in parts):
                continue
            if rel.name.startswith('test_') or rel.name == 'tests.py':
                continue
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for lineno, name in _construction_sites(tree):
                offenders.append(f'{rel}:{lineno} constructs {name} directly')
        self.assertEqual(
            offenders,
            [],
            'a vendor client must be built through llm_core.providers.vendor_http — the one seam '
            'the provider gates can hold:\n' + '\n'.join(offenders),
        )


if __name__ == '__main__':
    unittest.main()
