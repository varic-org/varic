"""Responsive profile — READING the scan output (pure, no DB).

parse_scan_output()/profile_from_scan(): label extraction, the strict `Responsive-`/`Styling-`
prefixes, scoping to the `responsive` rule block so a stray line elsewhere cannot hijack
detection, and F1's fail-safe — an INCOMPLETE detection must DECLINE rather than backfill.
"""

from django.test import SimpleTestCase

from .. import responsive_profile as rp


class IncompleteDetectionFailsSafeTest(SimpleTestCase):
    """F1 (HIGH): the profile built from an INCOMPLETE scan must DECLINE — it's the only safety net.
    Covers every partial-detection path bughunter flagged. All must yield in_scope=False."""

    _EVID = 'Evidence: tailwind.config.js; src/App.tsx:12\n'

    def _profile(self, body):
        return rp.profile_from_scan('### responsive\n' + body + self._EVID)

    def test_missing_mechanism_declines(self):
        p = self._profile('Styling-stack: tailwind\nConfidence: HIGH\n')
        self.assertFalse(p['in_scope'])
        self.assertEqual(p['responsive_mechanism'], 'unknown')  # never backfilled to css-toggle

    def test_bare_mechanism_label_without_prefix_declines(self):
        # N1: a bare `Mechanism:` (no `Responsive-` prefix) is NOT parsed (strict prefix restored) →
        # mechanism missed → 'unknown' → declines. Same SAFE outcome, no contamination surface (the
        # affirmative-None fail-safe already covers a missed label, so the loose regex was dropped).
        p = self._profile('Styling-stack: tailwind\nMechanism: component-swap\nConfidence: HIGH\n')
        self.assertEqual(p['responsive_mechanism'], 'unknown')
        self.assertFalse(p['in_scope'])

    def test_empty_and_garbage_mechanism_decline(self):
        for mech in ('Mechanism:  \n', 'Responsive-mechanism: whatever-nonsense\n'):
            p = self._profile('Styling-stack: tailwind\n' + mech + 'Confidence: HIGH\n')
            self.assertFalse(p['in_scope'])

    def test_missing_confidence_declines(self):
        p = self._profile('Styling-stack: tailwind\nResponsive-mechanism: css-toggle\n')
        self.assertEqual(p['confidence'], 'LOW')
        self.assertFalse(p['in_scope'])

    def test_garbage_confidence_declines(self):
        p = self._profile(
            'Styling-stack: tailwind\nResponsive-mechanism: css-toggle\nConfidence: fairly\n'
        )
        self.assertEqual(p['confidence'], 'LOW')
        self.assertFalse(p['in_scope'])

    def test_missing_breakpoints_for_media_stack_declines(self):
        # css-modules is fully detected + HIGH but has NO breakpoints → still declines (wrong-width risk).
        p = self._profile(
            'Styling-stack: css-modules\nResponsive-mechanism: css-toggle\nConfidence: HIGH\n'
        )
        self.assertFalse(p['in_scope'])


class ResponsiveBlockScopingTest(SimpleTestCase):
    """N1 (bughunter): label extraction is scoped to the `responsive` rule block, and stack/mechanism
    use the STRICT prefix — a stray line in ANOTHER section can't hijack detection."""

    def test_stray_stack_line_elsewhere_does_not_contaminate(self):
        # A bespoke-wrapper repo whose REAL responsive rule says bespoke; a "Project type & stack"
        # section has a bare `Stack: React + Tailwind`. The responsive block must win → decline.
        md = (
            '## Project type & stack\n\n### framework\nStack: React + Tailwind\n\n'
            '## Components / UI\n\n### responsive\n'
            'Styling-stack: our in-house Responsive wrapper\n'
            'Responsive-mechanism: component-swap\nConfidence: HIGH\n'
            'Evidence: src/Responsive.tsx:1; app/Nav.tsx:9\n'
        )
        p = rp.profile_from_scan(md)
        self.assertEqual(
            p['styling_stack'], 'bespoke-ds'
        )  # the REAL responsive stack, not the stray
        self.assertFalse(p['in_scope'])

    def test_strict_prefix_ignores_bare_styling_stack_elsewhere(self):
        # A bare `Stack: tailwind` inside the responsive block (no `Styling-` prefix) is NOT parsed →
        # no styling_stack in the block → no responsive detection → None (safe).
        md = '## Components / UI\n\n### responsive\nStack: tailwind\nMechanism: css-toggle\nConfidence: HIGH\nEvidence: x\n'
        self.assertIsNone(rp.profile_from_scan(md))

    def test_no_responsive_block_returns_none(self):
        # Labels present but NOT under a `responsive` heading → not a responsive detection.
        md = '## Components / UI\n\n### styling\nStyling-stack: tailwind\nConfidence: HIGH\nEvidence: x\n'
        self.assertIsNone(rp.profile_from_scan(md))

    def test_block_scoped_legit_case_still_in_scope(self):
        md = (
            '## Project type & stack\n\n### framework\nStack: some other thing\n\n'
            '## Components / UI\n\n### responsive\n'
            'Styling-stack: tailwind\nResponsive-mechanism: css-toggle\n'
            'Breakpoints: sm=640px, md=768px\nConfidence: HIGH\n'
            'Evidence: tailwind.config.js theme.screens; src/App.tsx:12 md:flex\n'
        )
        p = rp.profile_from_scan(md)
        self.assertEqual(p['styling_stack'], 'tailwind')
        self.assertTrue(p['in_scope'])


class ScanOutputParserTest(SimpleTestCase):
    _MD = (
        '## components\n\n### responsive\n'
        'Styling-stack: Tailwind CSS\n'
        'Responsive-mechanism: css-toggle\n'
        'Breakpoints: sm=640px, md=768px, lg=1024px\n'
        'Confidence: HIGH\n'
        'Evidence: tailwind.config.js theme.screens; src/App.tsx:12 md:flex\n'
    )

    def test_extracts_all_labels(self):
        d = rp.parse_scan_output(self._MD)
        self.assertEqual(d['styling_stack'], 'Tailwind CSS')
        self.assertEqual(d['responsive_mechanism'], 'css-toggle')
        self.assertIn('md=768px', d['breakpoints'])
        self.assertEqual(d['confidence'], 'HIGH')
        self.assertIn('tailwind.config.js', d['evidence'])

    def test_no_styling_stack_returns_none(self):
        self.assertIsNone(rp.parse_scan_output('## components\n\n### buttons\nUse the Button.'))
        self.assertIsNone(rp.parse_scan_output(''))

    def test_build_profile_drops_unevidenced_rule(self):
        # A rule with a stack but NO evidence citation proves nothing → dropped.
        md = '### responsive\nStyling-stack: tailwind\nConfidence: HIGH\n'
        self.assertIsNone(rp.profile_from_scan(md))

    def test_full_profile_derives_method_and_in_scope(self):
        p = rp.profile_from_scan(self._MD)
        self.assertEqual(p['styling_stack'], 'tailwind')
        self.assertEqual(p['responsive_method'], 'tailwind-breakpoint-classes')  # code-owned
        self.assertEqual(p['confidence'], 'HIGH')
        self.assertTrue(p['in_scope'])
        self.assertIn('768px', p['breakpoints'])
