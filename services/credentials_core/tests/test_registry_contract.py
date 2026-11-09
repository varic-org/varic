"""The registry seam, pinned.

Run from services/:
    python -m unittest credentials_core.tests.test_registry_contract -v

Hermetic: no store, no key, no network. What it checks is shape — that adding a credential
stays a registry row, and that the dispatch table cannot grow back somewhere else. Same
gate `llm_core/providers/tests/test_registry_contract.py` runs over vendor names, for the same
reason: the first thing that happens to an id map is that a call site starts branching on
the id, and by then the map is decoration.

The gate reads the forbidden literals OUT of the registry, so this file names none either —
a new row is covered the moment it is added.
"""

import ast
import pathlib
import unittest

from .. import registry

_HERE = pathlib.Path(__file__).resolve().parent.parent
_REGISTRY_MODULE = 'registry.py'
_IDS = registry.INTEGRATIONS | {kind for _, kind in registry.REGISTRY}


class TheRegistryIsTheOnlyMap(unittest.TestCase):
    def test_every_row_is_keyed_by_its_own_integration_and_kind(self):
        for key, row in registry.REGISTRY.items():
            self.assertEqual(key, (row.integration, row.kind))

    def test_each_row_carries_a_secret_key_capabilities_and_a_label(self):
        for key, row in registry.REGISTRY.items():
            self.assertTrue(row.secret_key, f'{key}: no secret_config key')
            self.assertIsInstance(row.capabilities, frozenset, f'{key}: capabilities')
            self.assertTrue(row.capabilities, f'{key}: declare what it is good for')
            self.assertTrue(row.label, f'{key}: a human has to read this')

    def test_an_unknown_capability_is_false_and_not_an_error(self):
        # Open vocabulary: a surface may ask about a capability no row has heard of yet and
        # must get False rather than a KeyError.
        row = registry.row_for(registry.GITHUB, registry.GITHUB_PAT)
        self.assertFalse(row.can('teleportation'))
        self.assertTrue(row.can('git-push'))

    def test_the_deliberately_absent_integrations_stay_absent(self):
        # openai/google/codex live in provider_keys and are NOT rows here (see the module
        # docstring). If someone adds one, that is a decision — make them read this line.
        #
        # `endpoint` passed that test in the other direction: it is a TARGET plus an optional
        # token rather than a pasted vendor key, and `provider_keys` `str()`-coerces its
        # values, so the pair it stores cannot live there at all.
        self.assertEqual(
            registry.INTEGRATIONS, {registry.GITHUB, registry.ANTHROPIC, registry.ENDPOINT}
        )

    def test_only_github_has_a_shared_identity(self):
        # The set `resolve` scopes the identity choice with. Anthropic joining it would mean
        # somebody had built a shared Claude account — a decision, so make them read this
        # line. Its absence is what keeps a GitHub byline setting from nulling a model
        # credential, which is how that defect reached production.
        self.assertEqual(registry.SHARED_IDENTITY_INTEGRATIONS, {registry.GITHUB})

    def test_the_two_planes_are_named_here_and_are_different(self):
        # `CLOUD` exists so a host that KNOWS its plane can say so instead of forwarding
        # `execution_mode`, which answers where a project RUNS and not where its credential
        # is HELD. Conflating them is what made the cloud readers refuse a local-mode
        # project's own stored key.
        self.assertNotEqual(registry.LOCAL, registry.CLOUD)
        self.assertEqual(
            registry.kind_for(registry.ANTHROPIC, registry.CLOUD), registry.ANTHROPIC_API_KEY
        )

    def test_row_for_an_unknown_pair_is_none_not_an_error(self):
        self.assertIsNone(registry.row_for(registry.GITHUB, registry.ANTHROPIC_API_KEY))


class TheKindIsDerived(unittest.TestCase):
    """`runner_host.py` already derives auth_mode from execution_mode and calls it locked.
    Same derivation, same reason: a stored kind needs a migration on both planes and can be
    wrong; a derived one costs nothing and cannot."""

    def test_github_is_one_kind_on_both_planes(self):
        self.assertEqual(registry.kind_for(registry.GITHUB, registry.LOCAL), registry.GITHUB_PAT)
        self.assertEqual(registry.kind_for(registry.GITHUB, 'cloud'), registry.GITHUB_PAT)

    def test_anthropic_is_a_subscription_locally_and_an_api_key_on_cloud(self):
        self.assertEqual(
            registry.kind_for(registry.ANTHROPIC, registry.LOCAL),
            registry.ANTHROPIC_SUBSCRIPTION,
        )
        self.assertEqual(registry.kind_for(registry.ANTHROPIC, 'cloud'), registry.ANTHROPIC_API_KEY)

    def test_an_unrecognised_plane_gets_the_metered_path(self):
        # Not the subscription: no server holds one, so guessing that way is a credential
        # that resolves to nothing at spawn time instead of a refusal at resolution time.
        self.assertEqual(
            registry.kind_for(registry.ANTHROPIC, 'whatever-comes-next'),
            registry.ANTHROPIC_API_KEY,
        )

    def test_your_server_is_a_DIFFERENT_kind_on_each_plane(self):
        # Not cosmetic: the plane decides which addresses are legitimate. `localhost:11434`
        # is the normal case for a project on the user's laptop and an SSRF request for one
        # on varic's servers, and the guard rides the kind so no call site can skip it.
        self.assertEqual(
            registry.kind_for(registry.ENDPOINT, registry.LOCAL),
            registry.ENDPOINT_SERVER_LOCAL,
        )
        self.assertEqual(
            registry.kind_for(registry.ENDPOINT, registry.CLOUD),
            registry.ENDPOINT_SERVER_CLOUD,
        )

    def test_a_capability_lookup_finds_every_row_that_declares_it(self):
        # `validate` asks which kinds may be checked with no secret at all. Reading that out
        # of the rows is what keeps the answer right when a row is added.
        self.assertEqual(
            registry.kinds_with(registry.KEYLESS),
            {registry.ENDPOINT_SERVER_LOCAL, registry.ENDPOINT_SERVER_CLOUD},
        )
        self.assertEqual(registry.kinds_with('teleportation'), frozenset())

    def test_an_unknown_integration_is_none_not_an_error(self):
        self.assertIsNone(registry.kind_for('slack', registry.LOCAL))


class NobodyNamesAnIntegration(unittest.TestCase):
    """The rule that makes the registry worth having.

    An id may appear in `registry.py` and nowhere else in this package. A literal anywhere
    else — a comparison, a dict key, an argument — is the dispatch table growing back.
    """

    def test_no_module_outside_the_registry_uses_an_id_literal(self):
        offenders = []
        for path in sorted(_HERE.rglob('*.py')):
            if path.name == _REGISTRY_MODULE:
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                if isinstance(node, ast.Constant) and node.value in _IDS:
                    offenders.append(f'{path.name}:{node.lineno} names {node.value!r}')
        self.assertEqual(
            offenders,
            [],
            'import the name from registry.py instead of spelling it:\n' + '\n'.join(offenders),
        )

    def test_the_scan_saw_the_modules_it_claims_to_have_scanned(self):
        # A stale glob matches nothing and the assertion above passes over an empty haystack
        # — this repo's most expensive documented test failure.
        seen = {p.name for p in _HERE.rglob('*.py')}
        self.assertIn('resolve.py', seen)
        self.assertIn(_REGISTRY_MODULE, seen)


if __name__ == '__main__':
    unittest.main()
