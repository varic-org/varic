"""M2 rulebook scan — the two LAYERS, and that neither writer clobbers the other.

PATCH /rulebook/user/ owns user_md (and re-renders the export cache) while never touching
system_md; scan_rulebook() owns system_md (Markdown generation, section grouping, empty-key
filtering) while user_md stays BYTE-IDENTICAL across a scan. The concatenation and hashing
those two feed is test_rulebook_scan_render.py.
"""

from django.contrib.auth.models import User
from django.test import TestCase

from ..factories import mkproject
from ..models import ProjectRulebook, RunnerToken
from ..tasks import scan_rulebook


class PatchRulebookUserTest(TestCase):
    """Test the PATCH /rulebook/user/ endpoint."""

    def setUp(self):
        self.user = User.objects.create_user('pu_u', 'pu@t.com', 'pw')
        self.client.force_login(self.user)
        self.project = mkproject(name='P', github_repo='o/r', owner=self.user)
        self.rb = ProjectRulebook.objects.create(project=self.project, scan_state='ready')

    def test_patch_user_md_updates_field(self):
        """PATCH /rulebook/user/ updates the user_md field."""
        resp = self.client.patch(
            f'/api/devtools/projects/{self.project.id}/rulebook/user/',
            data={'user_md': '## custom\n\nMy rules'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        self.rb.refresh_from_db()
        self.assertEqual(self.rb.user_md, '## custom\n\nMy rules')

    def test_patch_updates_export_cache(self):
        """PATCH /rulebook/user/ calls render_and_cache to update export_cache/hash."""
        self.rb.system_md = '## api\n\n### style\n\nREST'
        self.rb.save(update_fields=['system_md'])

        resp = self.client.patch(
            f'/api/devtools/projects/{self.project.id}/rulebook/user/',
            data={'user_md': '## custom\n\nvalue'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        self.rb.refresh_from_db()

        # export_cache should contain both system_md and user_md
        self.assertIn('## api', self.rb.export_cache)
        self.assertIn('---', self.rb.export_cache)
        self.assertIn('## custom', self.rb.export_cache)
        self.assertTrue(self.rb.export_hash)
        self.assertIsNotNone(self.rb.export_rendered_at)

    def test_patch_does_not_touch_system_md(self):
        """PATCH /rulebook/user/ never touches system_md."""
        self.rb.system_md = '## api\n\n### style\n\nREST'
        self.rb.save(update_fields=['system_md'])

        self.client.patch(
            f'/api/devtools/projects/{self.project.id}/rulebook/user/',
            data={'user_md': '## custom\n\nvalue'},
            content_type='application/json',
        )
        self.rb.refresh_from_db()
        self.assertEqual(self.rb.system_md, '## api\n\n### style\n\nREST')

    def test_patch_empty_user_md_allowed(self):
        """PATCH /rulebook/user/ with empty string is allowed."""
        self.rb.system_md = '## api\n\n### style\n\nREST'
        self.rb.user_md = 'old content'
        self.rb.save(update_fields=['system_md', 'user_md'])

        resp = self.client.patch(
            f'/api/devtools/projects/{self.project.id}/rulebook/user/',
            data={'user_md': ''},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        self.rb.refresh_from_db()
        self.assertEqual(self.rb.user_md, '')

    def test_patch_response_includes_updated_export(self):
        """PATCH answers with the re-rendered export, the same one it stored."""
        resp = self.client.patch(
            f'/api/devtools/projects/{self.project.id}/rulebook/user/',
            data={'user_md': '## test\n\nContent'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.rb.refresh_from_db()
        self.assertEqual(body['user_md'], '## test\n\nContent')
        self.assertIn('## test\n\nContent', body['export_cache'])
        self.assertEqual(
            (body['export_cache'], body['export_hash']), (self.rb.export_cache, self.rb.export_hash)
        )


class ScanRulebookWritesSystemMdTest(TestCase):
    """Test that scan_rulebook writes to system_md without touching user_md."""

    def setUp(self):
        self.user = User.objects.create_user('sr_u', 'sr@t.com', 'pw')
        self.project = mkproject(name='P', github_repo='o/r', owner=self.user)
        self.rb = ProjectRulebook.objects.create(project=self.project, scan_state='ready')

    def test_scan_rulebook_generates_markdown(self):
        """scan_rulebook() generates Markdown from rules list."""
        rules = [
            {'section': 'api', 'key': 'style', 'body': 'REST', 'evidence': 'api.py'},
            {
                'section': 'tests',
                'key': 'location',
                'body': 'tests/ at root',
                'evidence': 'test_*.py',
            },
        ]
        md = scan_rulebook(rules)
        self.assertIn('## api', md)
        self.assertIn('### style', md)
        self.assertIn('REST', md)
        self.assertIn('## tests', md)
        self.assertIn('### location', md)
        self.assertIn('tests/ at root', md)

    def test_scan_rulebook_empty_rules_returns_empty_string(self):
        """scan_rulebook() with no rules returns empty string."""
        md = scan_rulebook([])
        self.assertEqual(md, '')

    def test_scan_rulebook_groups_by_section(self):
        """scan_rulebook() groups rules by section."""
        rules = [
            {'section': 'api', 'key': 'auth', 'body': 'Bearer', 'evidence': 'x'},
            {'section': 'api', 'key': 'style', 'body': 'REST', 'evidence': 'x'},
            {'section': 'tests', 'key': 'location', 'body': 'tests/', 'evidence': 'x'},
        ]
        md = scan_rulebook(rules)
        # api section should come before tests (alphabetically)
        api_pos = md.find('## api')
        tests_pos = md.find('## tests')
        self.assertGreater(api_pos, -1)
        self.assertGreater(tests_pos, -1)
        self.assertLess(api_pos, tests_pos)

    def test_scan_rulebook_filters_empty_keys_or_bodies(self):
        """scan_rulebook() skips rules with missing key or body."""
        rules = [
            {'section': 'api', 'key': 'style', 'body': 'REST', 'evidence': 'x'},
            {'section': 'api', 'key': '', 'body': 'ignore', 'evidence': 'x'},  # empty key
            {
                'section': 'api',
                'key': 'other',
                'body': '   ',
                'evidence': 'x',
            },  # whitespace-only body
            {'section': 'tests', 'key': 'loc', 'body': 'tests/', 'evidence': 'x'},
        ]
        md = scan_rulebook(rules)
        self.assertIn('## api', md)
        self.assertIn('### style', md)
        self.assertIn('REST', md)
        self.assertNotIn('ignore', md)
        self.assertIn('## tests', md)

    def test_scan_updates_system_md_preserves_user_md(self):
        """The runner's scan-result writes system_md and re-renders the export; user_md is
        byte-identical across it."""
        self.rb.user_md = '## custom\n\nMy rules'
        self.rb.scan_state, self.rb.scan_id = 'scanning', 'scan-1'
        self.rb.save(update_fields=['user_md', 'scan_state', 'scan_id'])
        token = RunnerToken.objects.create(project=self.project).token

        rules = [{'section': 'api', 'key': 'style', 'body': 'REST', 'evidence': 'x'}]
        resp = self.client.post(
            '/api/devtools/runner/scan-result/',
            data={'scan_id': 'scan-1', 'ok': True, 'system_md': scan_rulebook(rules)},
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {token}',
        )
        self.assertEqual(resp.status_code, 200, resp.content)

        self.rb.refresh_from_db()
        self.assertEqual(self.rb.scan_state, 'ready')
        self.assertEqual(self.rb.user_md, '## custom\n\nMy rules')
        self.assertIn('## api', self.rb.system_md)
        self.assertIn('## api', self.rb.export_cache)
        self.assertIn('## custom', self.rb.export_cache)
