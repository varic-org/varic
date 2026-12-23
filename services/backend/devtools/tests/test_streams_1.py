from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from ..factories import (
    mkproject,
)
from ..models import RunSession


class ClosedStreamTest(TestCase):
    """The list holds only active chat-built workstreams."""

    def setUp(self):

        self.user = User.objects.create_superuser('ssro_user', 'ssro@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.shipped = RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name='Shipped',
            auto_close=False,
            status=RunSession.Status.CLOSED,
            base_branch='runner/stream-1',
            closed_at=timezone.now(),
        )
        self.active = RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name='Active',
            auto_close=False,
            status=RunSession.Status.ACTIVE,
            base_branch='runner/stream-2',
        )
        self.client.force_login(self.user)

    def test_the_list_holds_only_active_chat_built_workstreams(self):
        built = RunSession.objects.create(
            owner=self.user, project=self.project, name='Built', auto_close=False, build_session=7
        )
        resp = self.client.get(f'/api/devtools/streams/?project_id={self.project.id}')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual([s['id'] for s in resp.json()], [built.id])
