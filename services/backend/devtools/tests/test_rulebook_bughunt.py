"""Bughunter suite for the codebase-rulebook epic.

Targets invariant holes, races, and edge cases in the new architecture.
"""

from django.contrib.auth.models import User
from django.test import TestCase

from ..factories import give_anthropic, give_github, mkproject
from ..models import ProjectCredential, ProjectRulebook


def _make_creds_valid(project, *, github=True, anthropic=True):
    give_github(project, 'ghp_test', validated=github, error='HTTP 401')
    give_anthropic(project, 'sk-ant-test', validated=anthropic, error='HTTP 401')
    return ProjectCredential.objects.get_or_create(project=project)[0]


class ToggleIdempotencyTest(TestCase):
    """Toggle rulebook off then on must not reset READY to pending."""

    def setUp(self):
        self.user = User.objects.create_user('ti_u', 'ti@t.com', 'pw')
        self.client.force_login(self.user)
        self.project = mkproject(
            name='P', github_repo='o/r', owner=self.user, rulebook_enabled=True
        )
        _make_creds_valid(self.project)
        self.rb = ProjectRulebook.objects.create(
            project=self.project, scan_state='ready', last_scan_commit='abc'
        )

    def _patch(self, val):
        return self.client.patch(
            f'/api/devtools/projects/{self.project.id}/',
            data={'rulebook_enabled': val},
            content_type='application/json',
        )

    def test_off_then_on_keeps_single_ready_rulebook(self):
        self._patch(False)
        self._patch(True)
        rbs = ProjectRulebook.objects.filter(project=self.project)
        self.assertEqual(rbs.count(), 1, 'toggle created a duplicate ProjectRulebook')
        rb = rbs.first()
        self.assertEqual(rb.scan_state, 'ready', 'toggle-on reset a ready rulebook to pending')
        self.assertEqual(rb.last_scan_commit, 'abc')
