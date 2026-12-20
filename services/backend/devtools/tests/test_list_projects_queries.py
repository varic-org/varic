"""`GET /projects/` costs the same number of queries for one project as for many: a project's
AI source (`credresolve.ai_source`) is read off the listing's own join and annotation, not a
query per project -- and so is whether the caller manages a project it does not own
(`manages`): the caller's admin workspaces are read once.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_list_projects_queries
"""

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase, tag
from django.test.utils import CaptureQueriesContext

from ..factories import give_anthropic, mkproject, workspace_for
from ..models import WorkspaceMembership


@tag('desktop')
class ListingIsNotNPlusOne(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('lister', 'l@t.com', 'pw')
        self.client.force_login(self.user)

    def count(self):
        self.client.get('/api/devtools/projects/')  # the session learns its active workspace once
        with CaptureQueriesContext(connection) as ctx:
            r = self.client.get('/api/devtools/projects/')
        self.assertEqual(r.status_code, 200, r.content)
        return len(ctx), r.json()

    def test_one_project_and_four_cost_the_same(self):
        give_anthropic(mkproject(owner=self.user, name='p0'))
        one, _ = self.count()
        for i in range(1, 4):
            give_anthropic(mkproject(owner=self.user, name=f'p{i}'))
        mkproject(owner=self.user, name='bare')
        many, body = self.count()
        self.assertEqual(many, one)
        sources = {p['name']: p['ai_source'] for p in body}
        self.assertEqual(sources['p1'], 'own')
        self.assertEqual(sources['bare'], 'workspace')

    def test_projects_the_caller_does_not_own_cost_the_same(self):
        mine = workspace_for(self.user)
        other = User.objects.create_user('other', 'o@t.com', 'pw')
        theirs = workspace_for(other)
        for ws in (mine, theirs):
            WorkspaceMembership.objects.get_or_create(
                workspace=ws, user=other if ws == mine else self.user,
                defaults={'role': WorkspaceMembership.Role.MEMBER,
                          'status': WorkspaceMembership.Status.ACTIVE},
            )  # fmt: skip
        self.client.post(f'/api/devtools/workspaces/{mine.id}/activate/')
        mkproject(owner=other, name='t0', workspace=mine)
        mkproject(owner=other, name='u0', workspace=theirs)
        one, _ = self.count()
        for i in range(1, 4):
            mkproject(owner=other, name=f't{i}', workspace=mine)
            mkproject(owner=other, name=f'u{i}', workspace=theirs)
        many, body = self.count()
        self.assertEqual(many, one)
        self.assertTrue(
            {p['name']: p['is_owner'] for p in body}['t3'],
            "an admin of the workspace manages a teammate's project",
        )
        self.client.post(f'/api/devtools/workspaces/{theirs.id}/activate/')
        _, body = self.count()
        self.assertFalse({p['name']: p['is_owner'] for p in body}['u3'], 'a plain member does not')
