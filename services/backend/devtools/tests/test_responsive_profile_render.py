"""Responsive profile — render_responsive_rule(): what the rulebook export actually says.

The in-scope conformance rule (method + breakpoints + the ticket-precedence note), the
no-breakpoints wording, the out-of-scope decline, and the empty render for no profile.
"""

from django.test import SimpleTestCase

from .. import responsive_profile as rp


class RenderResponsiveRuleTest(SimpleTestCase):
    def _profile(self, **over):
        base = dict(
            styling_stack='tailwind',
            responsive_mechanism='css-toggle',
            responsive_method='tailwind-breakpoint-classes',
            breakpoints='sm=640px, md=768px',
            confidence='HIGH',
            evidence='tailwind.config.js',
            in_scope=True,
        )
        base.update(over)
        return base

    def test_in_scope_renders_conformance_with_method_and_breakpoints(self):
        r = rp.render_responsive_rule(self._profile())
        self.assertIn('responsive-conformance', r)
        self.assertIn('tailwind-breakpoint-classes', r)  # the code-owned method
        self.assertIn('768px', r)  # config breakpoints
        self.assertIn('ticket', r.lower())  # precedence note

    def test_in_scope_without_breakpoints_reads_cleanly(self):
        # F4: no double "breakpoints" when the value is absent/unknown.
        for bp in ('', 'unknown'):
            r = rp.render_responsive_rule(self._profile(breakpoints=bp))
            self.assertIn('using the breakpoints defined in the repo config', r)
            self.assertNotIn('breakpoints **', r)  # no "breakpoints **the breakpoints…**"

    def test_out_of_scope_renders_decline(self):
        r = rp.render_responsive_rule(
            self._profile(responsive_mechanism='component-swap', in_scope=False, confidence='LOW')
        )
        self.assertIn('responsive-decline', r)
        self.assertIn('Do NOT', r)
        self.assertNotIn('responsive-conformance', r)

    def test_none_profile_renders_nothing(self):
        self.assertEqual(rp.render_responsive_rule(None), '')
        self.assertEqual(rp.render_responsive_rule({}), '')
