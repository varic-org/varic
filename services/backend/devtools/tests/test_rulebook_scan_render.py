"""M2 rulebook scan — render_rulebook(): concatenation and the export digest.

system_md alone, user_md alone, both with the separator, the empty placeholder, and the
SHA256 that must be stable for identical content and must move for any content change
(whitespace included). Who WRITES each layer is test_rulebook_scan_layers.py.
"""

from django.contrib.auth.models import User
from django.test import TestCase

from ..factories import mkproject
from ..models import ProjectRulebook
from ..rulebook import render_rulebook


class RenderRulebookConcatenationTest(TestCase):
    """Test the new render_rulebook() function for correct concatenation and hashing."""

    def setUp(self):
        self.user = User.objects.create_user('rr_u', 'rr@t.com', 'pw')
        self.project = mkproject(name='P', github_repo='o/r', owner=self.user)
        self.rb = ProjectRulebook.objects.create(project=self.project, scan_state='ready')

    def test_render_system_md_only(self):
        """render_rulebook() with only system_md returns that content."""
        self.rb.system_md = '## api\n\n### style\n\nREST'
        self.rb.user_md = ''
        self.rb.save(update_fields=['system_md', 'user_md'])
        text, digest = render_rulebook(self.rb)
        self.assertEqual(text, '## api\n\n### style\n\nREST')
        self.assertTrue(digest)
        self.assertEqual(len(digest), 64)  # SHA256 hex is 64 chars

    def test_render_user_md_only(self):
        """render_rulebook() with only user_md returns that content."""
        self.rb.system_md = ''
        self.rb.user_md = '## custom\n\n### setting\n\nvalue'
        self.rb.save(update_fields=['system_md', 'user_md'])
        text, digest = render_rulebook(self.rb)
        self.assertEqual(text, '## custom\n\n### setting\n\nvalue')
        self.assertTrue(digest)

    def test_render_concatenates_both_with_separator(self):
        """render_rulebook() with both concatenates with Markdown separator."""
        self.rb.system_md = '## api\n\n### style\n\nREST'
        self.rb.user_md = '## custom\n\n### thing\n\nvalue'
        self.rb.save(update_fields=['system_md', 'user_md'])
        text, digest = render_rulebook(self.rb)
        self.assertIn('## api', text)
        self.assertIn('---', text)  # separator
        self.assertIn('## custom', text)
        # order: system first, then separator, then user
        self.assertLess(text.find('## api'), text.find('---'))
        self.assertLess(text.find('---'), text.find('## custom'))

    def test_render_empty_placeholder(self):
        """render_rulebook() with both empty returns placeholder."""
        self.rb.system_md = ''
        self.rb.user_md = ''
        self.rb.save(update_fields=['system_md', 'user_md'])
        text, digest = render_rulebook(self.rb)
        self.assertIn('No rules defined yet', text)
        self.assertTrue(digest)

    def test_render_stable_sha256(self):
        """Identical content produces identical SHA256."""
        self.rb.system_md = '## api\n\n### style\n\nREST'
        self.rb.user_md = '## custom\n\nvalue'
        self.rb.save(update_fields=['system_md', 'user_md'])
        _, digest1 = render_rulebook(self.rb)
        # re-fetch and render again
        self.rb.refresh_from_db()
        _, digest2 = render_rulebook(self.rb)
        self.assertEqual(digest1, digest2)

    def test_render_different_content_different_sha256(self):
        """Different content produces different SHA256."""
        self.rb.system_md = '## api\n\n### style\n\nREST'
        self.rb.user_md = ''
        self.rb.save(update_fields=['system_md', 'user_md'])
        _, digest1 = render_rulebook(self.rb)

        self.rb.system_md = '## api\n\n### style\n\nGraphQL'
        self.rb.save(update_fields=['system_md'])
        _, digest2 = render_rulebook(self.rb)

        self.assertNotEqual(digest1, digest2)

    def test_render_whitespace_change_changes_sha256(self):
        """Even whitespace differences change SHA256."""
        self.rb.system_md = 'test content'
        self.rb.user_md = ''
        self.rb.save(update_fields=['system_md', 'user_md'])
        _, digest1 = render_rulebook(self.rb)

        self.rb.system_md = 'test  content'  # extra space
        self.rb.save(update_fields=['system_md'])
        _, digest2 = render_rulebook(self.rb)

        self.assertNotEqual(digest1, digest2)
