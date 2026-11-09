"""Responsive profile — the HARD idiom-conformance gate (pure, no DB).

check_idiom_conformance() is negative, syntactic and confidence-gated: each method flagged
against its WRONG signature, the correct idiom clean, the no-op gates (out of scope, low
confidence, ticket override, removed lines, non-width @media), and F1's class-context
anchoring so a `.md:` comment, import, object key or ternary never fires.
"""

from django.test import SimpleTestCase

from .. import responsive_profile as rp


class IdiomConformanceGateTest(SimpleTestCase):
    """The HARD gate: negative + syntactic + confidence-gated. Exhaustive per-method wrong-signature
    coverage + the gating no-ops + only-added-lines + the ticket-method release valve."""

    def _profile(self, method, **over):
        base = dict(
            styling_stack='tailwind',
            responsive_mechanism='css-toggle',
            responsive_method=method,
            breakpoints='md=768px',
            confidence='HIGH',
            evidence='x',
            in_scope=True,
        )
        base.update(over)
        return base

    _MEDIA = '+@media (min-width: 768px) { .card { display: flex; } }'
    _TW = '+<div className="md:flex lg:w-1/2">'

    # ── each method vs its WRONG signature → violation ──
    def test_tailwind_flags_raw_media(self):
        v = rp.check_idiom_conformance(self._MEDIA, self._profile('tailwind-breakpoint-classes'))
        self.assertEqual(len(v), 1)
        self.assertIn('@media', v[0]['found'])

    def test_media_queries_flags_tailwind_class(self):
        v = rp.check_idiom_conformance(self._TW, self._profile('css-media-queries'))
        self.assertEqual(len(v), 1)
        self.assertIn('Tailwind', v[0]['found'])

    def test_theme_helper_flags_both(self):
        self.assertEqual(
            len(rp.check_idiom_conformance(self._MEDIA, self._profile('theme-media-helper'))), 1
        )
        self.assertEqual(
            len(rp.check_idiom_conformance(self._TW, self._profile('theme-media-helper'))), 1
        )

    def test_responsive_props_flags_both(self):
        self.assertEqual(
            len(rp.check_idiom_conformance(self._MEDIA, self._profile('responsive-props'))), 1
        )
        self.assertEqual(
            len(rp.check_idiom_conformance(self._TW, self._profile('responsive-props'))), 1
        )

    # ── the CORRECT idiom → no violation ──
    def test_tailwind_class_in_tailwind_repo_is_clean(self):
        self.assertEqual(
            rp.check_idiom_conformance(self._TW, self._profile('tailwind-breakpoint-classes')), []
        )

    def test_media_query_in_css_modules_repo_is_clean(self):
        self.assertEqual(
            rp.check_idiom_conformance(self._MEDIA, self._profile('css-media-queries')), []
        )

    # ── gating no-ops ──
    def test_out_of_scope_never_fires(self):
        self.assertEqual(
            rp.check_idiom_conformance(
                self._MEDIA, self._profile('tailwind-breakpoint-classes', in_scope=False)
            ),
            [],
        )

    def test_low_and_medium_confidence_never_fire(self):
        for conf in ('LOW', 'MEDIUM'):
            self.assertEqual(
                rp.check_idiom_conformance(
                    self._MEDIA, self._profile('tailwind-breakpoint-classes', confidence=conf)
                ),
                [],
                conf,
            )

    def test_explicit_ticket_method_overrides(self):
        self.assertEqual(
            rp.check_idiom_conformance(
                self._MEDIA, self._profile('tailwind-breakpoint-classes'), 'media queries'
            ),
            [],
        )

    def test_no_responsive_code_in_diff_no_op(self):
        self.assertEqual(
            rp.check_idiom_conformance(
                '+const x = 1\n+function foo() {}', self._profile('tailwind-breakpoint-classes')
            ),
            [],
        )

    def test_non_dict_profile_no_op(self):
        self.assertEqual(rp.check_idiom_conformance(self._MEDIA, None), [])

    # ── only ADDED lines fire ──
    def test_removed_line_with_wrong_signature_does_not_fire(self):
        removed = '-@media (min-width: 768px) { .x {} }\n unchanged @media (min-width: 900px)'
        self.assertEqual(
            rp.check_idiom_conformance(removed, self._profile('tailwind-breakpoint-classes')), []
        )

    def test_diff_header_plusplusplus_not_treated_as_added(self):
        self.assertEqual(
            rp.check_idiom_conformance('+++ b/styles.css', self._profile('css-media-queries')), []
        )

    # ── conservative: non-width @media does not fire in a tailwind repo ──
    def test_non_width_media_query_not_flagged(self):
        for mq in (
            '+@media print { .x {} }',
            '+@media (prefers-color-scheme: dark) {}',
            '+@media (hover: hover) {}',
        ):
            self.assertEqual(
                rp.check_idiom_conformance(mq, self._profile('tailwind-breakpoint-classes')), [], mq
            )

    def test_format_violation_is_actionable(self):
        v = rp.check_idiom_conformance(self._MEDIA, self._profile('tailwind-breakpoint-classes'))[0]
        s = rp.format_conformance_violation(v)
        self.assertIn('Wrong responsive idiom', s)
        self.assertIn('Rewrite', s)


class TicketMethodDetectorTest(SimpleTestCase):
    def test_detects_explicit_method_requests(self):
        self.assertTrue(rp.ticket_requests_responsive_method('Use CSS media queries for this'))
        self.assertTrue(
            rp.ticket_requests_responsive_method('do it with Tailwind breakpoint classes')
        )
        self.assertTrue(rp.ticket_requests_responsive_method('use responsive props'))
        self.assertTrue(rp.ticket_requests_responsive_method('add a @media block'))

    def test_none_when_no_method_mentioned(self):
        self.assertIsNone(
            rp.ticket_requests_responsive_method('Make the header sticky and add a logo')
        )
        self.assertIsNone(rp.ticket_requests_responsive_method(''))


class IdiomGateClassContextTest(SimpleTestCase):
    """bughunter F1: the Tailwind-class signature must anchor to a genuine class context — never
    fire on a `.md:` comment/import, an object key, a ternary, or bare prose. F3: modern range
    @media syntax is caught. Uses a css-modules HIGH profile (method css-media-queries → a Tailwind
    class is the WRONG idiom)."""

    def _css_modules(self):
        return dict(
            styling_stack='css-modules',
            responsive_mechanism='css-toggle',
            responsive_method='css-media-queries',
            breakpoints='md=768px',
            confidence='HIGH',
            evidence='x',
            in_scope=True,
        )

    def _tailwind(self):
        return dict(
            self._css_modules(),
            styling_stack='tailwind',
            responsive_method='tailwind-breakpoint-classes',
        )

    def _fires(self, diff, profile):
        return len(rp.check_idiom_conformance(diff, profile)) > 0

    # ── F1 confirmed false positives → NO violation ──
    def test_md_anchor_in_comment_does_not_fire(self):
        self.assertFalse(self._fires('+// see docs/architecture.md:overview', self._css_modules()))

    def test_md_in_import_string_does_not_fire(self):
        self.assertFalse(self._fires('+import x from "a.md:section"', self._css_modules()))

    def test_object_key_does_not_fire(self):
        self.assertFalse(self._fires('+const o={md:auto}', self._css_modules()))
        self.assertFalse(self._fires('+const o = { md: auto }', self._css_modules()))

    def test_ternary_does_not_fire(self):
        self.assertFalse(self._fires('+const x = cond ? sm : md', self._css_modules()))

    def test_bare_prose_breakpoint_does_not_fire(self):
        self.assertFalse(
            self._fires('+// use md:flex here for the breakpoint', self._css_modules())
        )

    # ── real class contexts → violation (in a css-modules repo, a Tailwind class is wrong) ──
    def test_classname_attribute_fires(self):
        self.assertTrue(self._fires('+<div className="md:grid-cols-2">', self._css_modules()))

    def test_class_attribute_multi_utility_fires(self):
        self.assertTrue(self._fires('+<div class="sm:hidden md:block">', self._css_modules()))

    def test_cn_helper_fires(self):
        self.assertTrue(self._fires('+  className={cn("md:flex", x)}', self._css_modules()))

    def test_clsx_helper_fires(self):
        self.assertTrue(self._fires("+  const c = clsx('lg:gap-4')", self._css_modules()))

    def test_classlist_fires(self):
        self.assertTrue(self._fires('+  el.classList.add("md:flex")', self._css_modules()))

    # ── F3 modern range @media syntax caught (a Tailwind repo getting raw @media is wrong) ──
    def test_range_media_syntax_fires_in_tailwind_repo(self):
        self.assertTrue(
            self._fires('+@media (width >= 600px) { .x { display: flex } }', self._tailwind())
        )

    def test_classic_media_still_fires(self):
        self.assertTrue(self._fires('+@media (min-width: 768px) {}', self._tailwind()))

    def test_non_width_media_still_conservative(self):
        for mq in (
            '+@media print {}',
            '+@media (prefers-color-scheme: dark) {}',
            '+@media (hover: hover) {}',
        ):
            self.assertFalse(self._fires(mq, self._tailwind()), mq)
