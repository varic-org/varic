"""Responsive profile — the CODE-OWNED map and the in_scope boundary (pure, no DB).

Each styling stack maps to a method plus a default/ceiling confidence, and the LLM never
gets to name the method — it is derived here. compute_in_scope() is the decline boundary:
only a reliable css-toggle at HIGH confidence with real breakpoint values is in scope.
"""

from django.test import SimpleTestCase

from .. import responsive_profile as rp


class StaticStackMapTest(SimpleTestCase):
    """The code-owned map: each stack → its method + default/ceiling confidence + mechanism.
    The LLM never emits the method — it's derived here."""

    def test_every_stack_maps_to_method_and_confidence(self):
        expected = {
            'tailwind': ('tailwind-breakpoint-classes', 'HIGH'),
            'shadcn': ('tailwind-breakpoint-classes', 'HIGH'),
            'css-modules': ('css-media-queries', 'MEDIUM'),
            'css-in-js': ('theme-media-helper', 'MEDIUM'),
            'component-lib': ('responsive-props', 'MEDIUM'),
            'vanilla': ('css-media-queries', 'MEDIUM'),
            'bespoke-ds': ('unknown', 'LOW'),
        }
        for stack, (method, default_conf) in expected.items():
            entry = rp.STACK_MAP[stack]
            self.assertEqual(entry['responsive_method'], method, stack)
            self.assertEqual(entry['default_confidence'], default_conf, stack)
            self.assertIn(entry['ceiling_confidence'], rp.CONFIDENCE_ORDER, stack)

    def test_normalize_stack_aliases(self):
        self.assertEqual(rp.normalize_stack('Tailwind CSS'), 'tailwind')
        self.assertEqual(rp.normalize_stack('shadcn/ui'), 'shadcn')
        self.assertEqual(rp.normalize_stack('styled-components'), 'css-in-js')
        self.assertEqual(rp.normalize_stack('Chakra UI'), 'component-lib')
        self.assertEqual(rp.normalize_stack('CSS Modules'), 'css-modules')
        self.assertEqual(rp.normalize_stack('plain CSS'), 'vanilla')
        # Unknown / in-house → the safe out-of-scope bucket, never a reliable guess.
        self.assertEqual(rp.normalize_stack('our homegrown <Responsive> wrapper'), 'bespoke-ds')
        self.assertEqual(rp.normalize_stack(''), 'bespoke-ds')

    def test_confidence_ceiling_floors_over_claim(self):
        # bespoke ceiling LOW floors an LLM 'HIGH'; a reliable stack's LOW read still lowers it.
        self.assertEqual(rp.resolve_confidence('bespoke-ds', 'HIGH'), 'LOW')
        self.assertEqual(rp.resolve_confidence('tailwind', 'LOW'), 'LOW')
        self.assertEqual(rp.resolve_confidence('tailwind', 'HIGH'), 'HIGH')
        self.assertEqual(rp.resolve_confidence('component-lib', 'HIGH'), 'MEDIUM')  # ceiling MEDIUM

    def test_missing_or_garbage_confidence_floors_to_low(self):
        # F1 fail-safe: an UNDETECTED confidence must NOT be promoted by the stack default → LOW.
        self.assertEqual(rp.resolve_confidence('css-modules', None), 'LOW')
        self.assertEqual(rp.resolve_confidence('tailwind', ''), 'LOW')
        self.assertEqual(rp.resolve_confidence('tailwind', 'pretty sure'), 'LOW')


class InScopeBoundaryTest(SimpleTestCase):
    """The DECLINE boundary: AFFIRMATIVE css-toggle mechanism ∧ reliable stack ∧ non-LOW confidence
    (∧ parsed breakpoints for @media stacks). It FAILS SAFE — the only safety net (no gate yet)."""

    def test_reliable_css_toggle_high_is_in_scope(self):
        self.assertTrue(rp.compute_in_scope('tailwind', 'css-toggle', 'HIGH'))
        # css-modules needs explicit breakpoints (raw @media) → in-scope only WITH them.
        self.assertTrue(rp.compute_in_scope('css-modules', 'css-toggle', 'MEDIUM', 'sm=640px'))

    def test_component_swap_declines(self):
        self.assertFalse(rp.compute_in_scope('tailwind', 'component-swap', 'HIGH'))

    def test_rn_platform_declines(self):
        self.assertFalse(rp.compute_in_scope('css-in-js', 'rn-platform', 'HIGH', 'sm=640px'))

    def test_container_query_declines_in_v1(self):
        self.assertFalse(rp.compute_in_scope('css-modules', 'container-query', 'HIGH', 'sm=640px'))

    def test_low_confidence_declines(self):
        self.assertFalse(rp.compute_in_scope('tailwind', 'css-toggle', 'LOW'))

    def test_bespoke_stack_declines(self):
        self.assertFalse(rp.compute_in_scope('bespoke-ds', 'css-toggle', 'MEDIUM'))

    def test_none_mechanism_fails_safe(self):
        # F1: an UNDETECTED mechanism (None) must NEVER be treated as css-toggle.
        self.assertFalse(rp.compute_in_scope('tailwind', None, 'HIGH'))

    def test_media_stack_without_breakpoints_declines(self):
        # F1/Attack-3: raw @media / theme-helper needs real breakpoint values or it switches wrong.
        for stack in ('css-modules', 'css-in-js', 'vanilla'):
            self.assertFalse(rp.compute_in_scope(stack, 'css-toggle', 'HIGH'), stack)  # no bp
            self.assertFalse(
                rp.compute_in_scope(stack, 'css-toggle', 'HIGH', 'unknown'), stack
            )  # 'unknown'
            self.assertTrue(
                rp.compute_in_scope(stack, 'css-toggle', 'HIGH', 'md=768px'), stack
            )  # with bp
