"""Slice 3 (QM_SLICE_3_CATALOG.md): choosing a model off the catalog.

Four questions, one answer each, and they are here together because they are the
same decision seen from four sides: what a NEW project starts on
(`default_model` — Claude by default, a second provider only when it is the only
thing connected), what the picker's two panes read off the rows
(`providers`/`models_for_provider`/`pricing`/`reasoning_levels`), what a call site
that asks for a CAPABILITY rather than a vendor id gets back (`model_for`), and
which runtime is allowed to execute the result (`supported_by_runtime` — the D7
drill: cataloged rows route by dialect, uncataloged ids by vendor shape).

No network, no Django. Run: python3 -m unittest llm_core.catalog.tests.test_model_catalog_resolve
"""

import unittest

from llm_core.catalog import model_catalog_gen as gen


class DefaultModelTest(unittest.TestCase):
    """Claude by default; a second provider only becomes the default when it is the
    ONLY thing connected."""

    def test_both_connected_picks_claude(self):
        # Opus is pinned with `default: true` — adding Fable ABOVE it in the
        # list must not change what new projects start on.
        self.assertEqual(gen.default_model(['anthropic', 'openai']), 'claude-opus-4-8')
        # order of the caller's list must not matter
        self.assertEqual(gen.default_model(['openai', 'anthropic']), 'claude-opus-4-8')

    def test_only_openai_picks_gpt(self):
        self.assertEqual(gen.default_model(['openai']), 'gpt-5.6-sol')

    def test_only_anthropic_picks_claude(self):
        self.assertEqual(gen.default_model(['anthropic']), 'claude-opus-4-8')

    def test_nothing_connected_is_no_model_never_a_vendor(self):
        # No vendor is anyone's default (R577): nothing connected has selected nothing.
        self.assertIsNone(gen.default_model([]))
        self.assertIsNone(gen.default_model(None))

    def test_a_provider_with_no_catalog_rows_has_no_default(self):
        self.assertIsNone(gen.default_model(['someone-new']))
        self.assertIsNone(gen.default_model(['endpoint']))

    def test_every_default_is_selectable_and_routable(self):
        for connected in (['anthropic'], ['openai'], ['anthropic', 'openai']):
            mid = gen.default_model(connected)
            row = next(m for m in gen.MODEL_CATALOG if m['id'] == mid)
            self.assertTrue(row['selectable'], mid)
            self.assertTrue(gen.supported_by_runtime(mid, row['dialect']), mid)


class PickerDataTest(unittest.TestCase):
    """What the model picker's two panes read."""

    def test_providers_in_catalog_order(self):
        self.assertEqual(gen.providers(), ['anthropic', 'openai', 'google'])

    def test_models_for_provider(self):
        self.assertEqual(
            [m['id'] for m in gen.models_for_provider('anthropic')],
            ['claude-fable-5', 'claude-opus-4-8', 'claude-sonnet-4-6', 'claude-haiku-4-5-20251001'],
        )
        self.assertEqual(
            [m['id'] for m in gen.models_for_provider('openai')],
            ['gpt-5.6-sol', 'gpt-5.6-terra', 'gpt-5.6-luna'],
        )
        self.assertEqual(gen.models_for_provider('nope'), [])

    def test_openai_rows_are_priced_because_codex_reports_no_cost(self):
        # runtime_codex derives cost from these; without them every GPT run
        # would show no cost at all.
        for row in gen.models_for_provider('openai'):
            p = gen.pricing(row['id'])
            self.assertIsNotNone(p, row['id'])
            self.assertGreater(p['input'], 0)
            self.assertGreater(p['output'], 0)

    def test_claude_rows_are_unpriced_because_the_cli_reports_cost(self):
        for row in gen.models_for_provider('anthropic'):
            self.assertIsNone(gen.pricing(row['id']), row['id'])

    def test_reasoning_levels_drive_the_thinking_row(self):
        # FB-19: the boolean 'reasoning-effort' capability is gone — the picker
        # keys off the model's OWN ladder, present only where a runtime flag can
        # deliver it. Round 2: claude has a real --effort seam (per-model
        # ladders; sonnet-4-6 class lacks xhigh); the codex ladder is
        # live-proven 2026-08-10 against gpt-5.6 ('minimal' belongs to the older
        # 5.4/5.5 family — the API 400s it; 'none' and 'max' completed live);
        # haiku stays ladderless (the API rejects effort for it); gemini stays
        # ladderless until the pi adapter sends a thinking level.
        self.assertEqual(
            gen.reasoning_levels('gpt-5.6-sol'), ['none', 'low', 'medium', 'high', 'xhigh', 'max']
        )
        self.assertEqual(
            gen.reasoning_levels('claude-opus-4-8'), ['low', 'medium', 'high', 'xhigh', 'max']
        )
        self.assertEqual(
            gen.reasoning_levels('claude-sonnet-4-6'), ['low', 'medium', 'high', 'max']
        )
        self.assertEqual(gen.reasoning_levels('claude-haiku-4-5-20251001'), [])
        self.assertEqual(gen.reasoning_levels('gemini-3.1-pro-preview'), [])
        self.assertEqual(gen.reasoning_levels('unknown-model'), [])
        for m in gen.MODEL_CATALOG:
            self.assertNotIn('reasoning-effort', m['capabilities'])


class RoleResolutionTest(unittest.TestCase):
    """Roles exist so a call site asks for a CAPABILITY, never a vendor's model id.

    A Codex-only project ran Claude because preview.py and the rulebook scan held
    hardcoded 'claude-*' constants. Naming a role instead is what makes
    "Codex means Codex" enforceable rather than aspirational."""

    def test_openai_only_project_never_gets_an_anthropic_model(self):
        for role in ('classifier', 'fidelity', 'scan', 'worker', 'review'):
            m = gen.model_for(role, ['openai'])
            self.assertFalse(
                m.startswith('claude-'), f'role {role} handed {m} to an OpenAI-only project'
            )

    def test_anthropic_only_project_never_gets_a_gpt_model(self):
        for role in ('classifier', 'fidelity'):
            m = gen.model_for(role, ['anthropic'])
            self.assertTrue(m.startswith('claude-'), f'role {role} → {m}')

    def test_cheap_roles_do_not_burn_a_frontier_model(self):
        """A JSON classifier on the flagship is money set on fire, per provider."""
        self.assertEqual(
            gen.model_for('classifier', ['anthropic']), gen.auxiliary_model('anthropic')
        )
        self.assertEqual(gen.model_for('classifier', ['openai']), gen.auxiliary_model('openai'))
        self.assertNotEqual(
            gen.model_for('classifier', ['openai']), gen.model_for('fidelity', ['openai'])
        )

    # These two originally asserted `model_for('fidelity', …) == default_model(…)`.
    # That passed only because every non-cheap role resolved to the DEFAULT model —
    # i.e. Opus — which is a spend change against the literal it replaced
    # (PREVIEW_MODEL/EXTRACTION_MODEL are Sonnet). The assertion baked the defect in.
    # What these cases are actually about is WHICH VENDOR answers; the tier is a
    # separate axis and is asserted against the shipped literals in
    # orchestrator.tests.test_provider_pin.
    def test_both_connected_follows_the_existing_precedence(self):
        """One place decides Claude-wins-when-both — default_model, not a second rule."""
        self.assertEqual(
            gen.dialect_for(gen.model_for('fidelity', ['anthropic', 'openai'])),
            gen.dialect_for(gen.default_model(['anthropic', 'openai'])),
        )

    def test_nothing_connected_resolves_no_model(self):
        """No role is served by a vendor nobody connected (R577)."""
        for providers in ([], None, ['endpoint']):
            for role in ('classifier', 'fidelity', 'scan', 'setup'):
                self.assertIsNone(gen.model_for(role, providers), (role, providers))

    def test_every_resolved_model_is_routable(self):
        """A role must never resolve to something no runtime can execute."""
        for prov in (['anthropic'], ['openai'], ['anthropic', 'openai']):
            for role in ('classifier', 'fidelity'):
                m = gen.model_for(role, prov)
                self.assertTrue(
                    gen.supported_by_runtime(m, gen.dialect_for(m)),
                    f'{role}/{prov} → {m} is not routable',
                )


class SupportedByRuntimeTest(unittest.TestCase):
    def test_cataloged_row_routes_by_dialect_only(self):
        self.assertTrue(gen.supported_by_runtime('claude-opus-4-8', 'claude'))
        # One model → ONE runtime (revised D10): even though pi could technically
        # serve an anthropic model, the catalog row says claude.
        self.assertFalse(gen.supported_by_runtime('claude-opus-4-8', 'pi'))

    def test_uncataloged_vendor_shapes(self):
        self.assertTrue(gen.supported_by_runtime('claude-x-9', 'claude'))
        self.assertTrue(gen.supported_by_runtime('gpt-5.6-sol', 'codex'))
        self.assertTrue(gen.supported_by_runtime('o3-pro', 'codex'))
        self.assertFalse(gen.supported_by_runtime('deepseek/deepseek-chat', 'pi'))
        self.assertTrue(gen.supported_by_runtime('google/gemini-9-pro', 'pi'))
        self.assertFalse(gen.supported_by_runtime('gpt-5.6-sol', 'claude'))
        self.assertFalse(gen.supported_by_runtime('deepseek/deepseek-chat', 'codex'))

    def test_empty_and_unknown_runtime(self):
        self.assertFalse(gen.supported_by_runtime('', 'claude'))
        self.assertFalse(gen.supported_by_runtime('claude-opus-4-8', 'gemini'))

    def test_validation_rejects_a_removed_model(self):
        # A model absent from the catalog must fail harness validation, which keys its
        # ids off this list (the backend's copy is byte-compared by gen_model_catalog --check).
        self.assertNotIn('claude-opus-3-9', gen.MODEL_IDS)


if __name__ == '__main__':
    unittest.main()
