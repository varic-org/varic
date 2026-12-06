"""The provider seam, pinned.

A capability is only pluggable when three roles exist: a DEFINITION (base.py), a PROVIDER
(one module per vendor), and a CONSUMER that reaches it through the definition
(vendor_complete.complete / vendor_tools.tool_round). This file asserts the shape so the
fourth vendor is a folder and a registry row rather than a fourth branch in a dispatch
table — and so nobody can quietly reintroduce the branch.

It is deliberately hermetic: no key, no network, no model. What it checks is structure.
"""

import ast
import pathlib
import unittest

from .. import registry, vendor_complete, vendor_tools

_HERE = pathlib.Path(__file__).resolve().parent.parent
_VENDOR_MODULES = {'anthropic', 'openai', 'google', 'endpoint', 'openrouter'}


class RegistryIsTheOnlyMap(unittest.TestCase):
    def test_every_registered_vendor_has_a_module_named_after_it(self):
        for name in registry.REGISTRY:
            self.assertTrue(
                (_HERE / f'{name}.py').exists(),
                f'{name} is registered but has no {name}.py — a provider is a module, '
                'not a lambda in the registry',
            )

    def test_every_vendor_module_is_registered(self):
        # The inverse direction matters more: an unregistered module is dead code that
        # reads like a supported vendor.
        for path in _HERE.glob('*.py'):
            if path.stem in _VENDOR_MODULES:
                self.assertIn(path.stem, registry.REGISTRY, f'{path.stem}.py is not registered')

    def test_the_registry_covers_exactly_the_declared_providers(self):
        self.assertEqual(set(registry.REGISTRY), set(registry.PROVIDERS))

    def test_each_row_carries_both_entry_points_and_capabilities(self):
        for name, row in registry.REGISTRY.items():
            self.assertTrue(callable(row.complete), f'{name}: complete is not callable')
            self.assertTrue(callable(row.tool_round), f'{name}: tool_round is not callable')
            self.assertIsInstance(row.capabilities, frozenset, f'{name}: capabilities')
            self.assertIn('tools', row.capabilities, f'{name} must declare the tools capability')

    def test_an_unknown_capability_is_false_and_not_an_error(self):
        # Open vocabulary: a surface may ask about a capability no provider has heard of
        # yet, and must get False rather than a KeyError.
        self.assertFalse(registry.REGISTRY['openai'].can('teleportation'))


class NobodyBranchesOnAVendorName(unittest.TestCase):
    """The rule that makes the registry worth having.

    Vendor names may appear in their OWN module, in the registry, and in base.py's URL
    table. A comparison against one anywhere else is the dispatch table growing back.
    """

    def test_no_module_compares_against_a_vendor_name(self):
        allowed = _VENDOR_MODULES | {'registry', 'base'}
        offenders = []
        for path in sorted(_HERE.glob('*.py')):
            if path.stem in allowed or path.stem.startswith('test_'):
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                if not isinstance(node, ast.Compare):
                    continue
                for side in (node.left, *node.comparators):
                    if isinstance(side, ast.Constant) and side.value in _VENDOR_MODULES:
                        offenders.append(f'{path.name}:{node.lineno} compares to {side.value!r}')
        self.assertEqual(
            offenders,
            [],
            'resolve through registry.REGISTRY instead of naming a vendor:\n'
            + '\n'.join(offenders),
        )


class ConsumersReachVendorsOnlyThroughTheRegistry(unittest.TestCase):
    def test_the_entry_points_import_no_vendor_module(self):
        for mod in (vendor_complete, vendor_tools):
            src = pathlib.Path(mod.__file__).read_text(encoding='utf-8')
            for node in ast.walk(ast.parse(src)):
                if isinstance(node, ast.ImportFrom) and node.module in _VENDOR_MODULES:
                    self.fail(
                        f'{pathlib.Path(mod.__file__).name} imports {node.module} directly; '
                        'the point of the registry is that it does not have to'
                    )

    def test_refusal_names_the_vendor_it_refused(self):
        with self.assertRaises(vendor_complete.VendorRefused) as caught:
            vendor_complete.complete('nosuchvendor', 'm', 'k', 'hello')
        self.assertEqual(caught.exception.provider, 'nosuchvendor')
        self.assertIn('nosuchvendor', str(caught.exception))

    def test_a_known_vendor_without_a_credential_still_refuses_by_name(self):
        with self.assertRaises(vendor_complete.VendorRefused) as caught:
            vendor_complete.complete('openai', 'm', '', 'hello')
        self.assertEqual(caught.exception.provider, 'openai')


if __name__ == '__main__':
    unittest.main()
