"""M2 rulebook scan — the responsive profile's trip through the backend.

POST /runner/scan-result/ parses the responsive labels, persists responsive_profile and
re-renders the export with the conformance/decline rule; GET /runner/rulebook/ then serves
the STRUCTURED profile (not just the markdown) so the runner's idiom gate has method and
in_scope. The parser and the gate themselves are the test_responsive_profile_* family.
"""

from django.contrib.auth.models import User
from django.test import TestCase

from ..factories import mkproject
from ..models import ProjectRulebook, RunnerToken


class ScanResultResponsiveProfileTest(TestCase):
    """Integration: POST /runner/scan-result/ parses the responsive labels → persists
    responsive_profile → the re-rendered export carries the conformance/decline rule."""

    def setUp(self):
        self.user = User.objects.create_user('rp_u', 'rp@t.com', 'pw')
        self.project = mkproject(name='RP', github_repo='o/r', owner=self.user)
        self.rb = ProjectRulebook.objects.create(
            project=self.project, scan_state='scanning', scan_id='sid'
        )
        self.token = RunnerToken.objects.create(project=self.project).token

    def _post(self, system_md):
        return self.client.post(
            '/api/devtools/runner/scan-result/',
            data={'scan_id': 'sid', 'ok': True, 'head_commit': 'abc', 'system_md': system_md},
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )

    _TAILWIND = (
        '## components\n\n### responsive\n'
        'Styling-stack: tailwind\nResponsive-mechanism: css-toggle\n'
        'Breakpoints: sm=640px, md=768px\nConfidence: HIGH\n'
        'Evidence: tailwind.config.js theme.screens; src/App.tsx:12 md:flex\n'
    )

    def test_in_scope_profile_persisted_and_rendered(self):
        self.assertEqual(self._post(self._TAILWIND).status_code, 200)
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
        self.assertEqual(self._post(md).status_code, 200)
        self.rb.refresh_from_db()
        self.assertFalse(self.rb.responsive_profile['in_scope'])
        self.assertIn('responsive-decline', self.rb.export_cache)

    def test_no_responsive_detection_leaves_profile_null(self):
        self.assertEqual(self._post('## api\n\n### style\nREST.').status_code, 200)
        self.rb.refresh_from_db()
        self.assertIsNone(self.rb.responsive_profile)
        self.assertNotIn('Responsive idiom', self.rb.export_cache)


class RunnerRulebookServesProfileTest(TestCase):
    """GET /runner/rulebook/ must return the structured responsive_profile so the runner's
    idiom-conformance gate has the method/in_scope/confidence (not just the rendered markdown)."""

    def setUp(self):
        self.user = User.objects.create_user('rr_u', 'rr@t.com', 'pw')
        self.project = mkproject(name='RR', github_repo='o/r', owner=self.user)
        self.token = RunnerToken.objects.create(project=self.project).token

    def _get(self):
        return self.client.get(
            '/api/devtools/runner/rulebook/', HTTP_AUTHORIZATION=f'Bearer {self.token}'
        )

    def test_profile_present_in_payload(self):
        prof = {
            'styling_stack': 'tailwind',
            'responsive_method': 'tailwind-breakpoint-classes',
            'in_scope': True,
            'confidence': 'HIGH',
        }
        ProjectRulebook.objects.create(
            project=self.project,
            scan_state='ready',
            system_md='## x\n\n### y\n\nz',
            responsive_profile=prof,
        )
        body = self._get().json()
        self.assertEqual(
            body['responsive_profile']['responsive_method'], 'tailwind-breakpoint-classes'
        )
        self.assertTrue(body['responsive_profile']['in_scope'])

    def test_null_profile_when_absent(self):
        ProjectRulebook.objects.create(
            project=self.project, scan_state='ready', system_md='## x\n\n### y\n\nz'
        )
        self.assertIsNone(self._get().json()['responsive_profile'])
