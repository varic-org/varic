"""The rulebook scan — the responsive profile's trip through the backend.

A scan's answer is parsed for the responsive labels, persisted as responsive_profile and
the export re-rendered with the conformance/decline rule. The parser and the gate themselves
are the test_responsive_profile_* family.
"""

from django.contrib.auth.models import User
from django.test import TestCase

from ..factories import mkproject, scan_answers
from ..models import ProjectRulebook


class ScanResultResponsiveProfileTest(TestCase):
    """Integration: a scan's answer is parsed for the responsive labels → persists
    responsive_profile → the re-rendered export carries the conformance/decline rule."""

    def setUp(self):
        self.user = User.objects.create_user('rp_u', 'rp@t.com', 'pw')
        self.project = mkproject(name='RP', github_repo='o/r', owner=self.user)
        self.rb = ProjectRulebook.objects.create(project=self.project, scan_state='pending')

    def _post(self, system_md):
        return scan_answers(self.project, commit='abc', system_md=system_md).stored

    _TAILWIND = (
        '## components\n\n### responsive\n'
        'Styling-stack: tailwind\nResponsive-mechanism: css-toggle\n'
        'Breakpoints: sm=640px, md=768px\nConfidence: HIGH\n'
        'Evidence: tailwind.config.js theme.screens; src/App.tsx:12 md:flex\n'
    )

    def test_in_scope_profile_persisted_and_rendered(self):
        self.assertTrue(self._post(self._TAILWIND))
        self.rb.refresh_from_db()
        prof = self.rb.responsive_profile
        self.assertEqual(prof['styling_stack'], 'tailwind')
        self.assertEqual(prof['responsive_method'], 'tailwind-breakpoint-classes')
        self.assertTrue(prof['in_scope'])
        # The rendered export the coding worker reads carries the conformance rule + breakpoints.
        self.assertIn('responsive-conformance', self.rb.export_cache)
        self.assertIn('768px', self.rb.export_cache)

    def test_out_of_scope_profile_renders_decline(self):
        md = self._TAILWIND.replace('css-toggle', 'component-swap')
        self.assertTrue(self._post(md))
        self.rb.refresh_from_db()
        self.assertFalse(self.rb.responsive_profile['in_scope'])
        self.assertIn('responsive-decline', self.rb.export_cache)

    def test_no_responsive_detection_leaves_profile_null(self):
        self.assertTrue(self._post('## api\n\n### style\nREST.'))
        self.rb.refresh_from_db()
        self.assertIsNone(self.rb.responsive_profile)
        self.assertNotIn('Responsive idiom', self.rb.export_cache)
