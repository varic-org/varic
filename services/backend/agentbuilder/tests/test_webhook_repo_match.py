"""An inbound GitHub event resolves to the live projects that own that repo — and to no others.

`github_webhook` defaults a missing `repository.full_name` to `''`, and `_projects_for_repo`
matched by equality against that default, so a payload without a repository block matched
every project whose `github_repo` is blank and fired their active workflows. A soft-deleted
project must never match either.

The repo is `Project.github_repo` alone: a GitHub connection is the workspace's (R617) and
binds no repo, so a workspace row carrying an old `repo` key answers for nothing.
"""

from django.contrib.auth.models import User
from django.test import TestCase

from agentbuilder import api_workflow as aw
from agentbuilder.models import Connection
from devtools.factories import mkproject


class WebhookRepoMatching(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('hook', 'h@test.com', 'pw')

    def _project(self, repo='', deleted=False):
        p = mkproject(owner=self.user, name=f'p{repo or "blank"}{deleted}', github_repo=repo)
        if deleted:
            from django.utils import timezone

            p.deleted_at = timezone.now()
            p.save(update_fields=['deleted_at'])
        return p

    def test_an_event_with_no_repo_matches_nothing(self):
        """The reported fan-out. A payload with no `repository.full_name` arrives as ''."""
        self._project(repo='')
        self._project(repo='acme/api')
        self.assertEqual(aw._projects_for_repo(''), set())
        self.assertEqual(aw._projects_for_repo('   '), set())

    def test_the_owning_project_still_matches(self):
        p = self._project(repo='acme/api')
        self.assertIn(p.id, aw._projects_for_repo('acme/api'))
        self.assertIn(p.id, aw._projects_for_repo('ACME/API'))

    def test_a_soft_deleted_project_never_matches(self):
        self._project(repo='acme/api', deleted=True)
        self.assertEqual(aw._projects_for_repo('acme/api'), set())

    def test_the_workspace_connection_binds_no_repo(self):
        """A stale `repo` on the workspace's GitHub row once answered for every project in it."""
        p = self._project(repo='')
        row = Connection(
            owner=self.user, workspace=p.workspace, integration='github', name='GitHub',
            public_config={'repo': 'acme/other'},
        )  # fmt: skip
        row.save()
        self.assertEqual(aw._projects_for_repo('acme/other'), set())
