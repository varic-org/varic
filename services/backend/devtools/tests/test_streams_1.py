from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from ..factories import (
    mkproject,
)
from ..models import DevToolsTicket, RunSession


class ClosedStreamTest(TestCase):
    """A closed workstream takes no ticket; the list holds only chat-built ones."""

    NEW_CHAT = 'This workstream shipped — new chats go in General or a new workstream.'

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

    def _post(self, path, data):
        return self.client.post(
            f'{path}?project_id={self.project.id}', data=data, content_type='application/json'
        )

    def _make_ticket(self, tid, stream=None, status='ready'):
        return DevToolsTicket.objects.create(
            id=tid,
            agent='',
            type='feature',
            status=status,
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
            stream=stream,
        )

    def test_assign_ticket_to_shipped_stream_409(self):
        self._make_ticket('GE-001', stream=None, status='ready')  # General ticket
        resp = self._post(
            '/api/devtools/tickets/GE-001/assign-stream/', {'stream_id': self.shipped.id}
        )
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertEqual(resp.json()['detail'], self.NEW_CHAT)
        # Ticket must NOT have been bound to the dead lane.
        self.assertIsNone(DevToolsTicket.objects.get(id='GE-001').stream_id)

    def test_the_list_holds_only_active_chat_built_workstreams(self):
        built = RunSession.objects.create(
            owner=self.user, project=self.project, name='Built', auto_close=False, build_session=7
        )
        resp = self.client.get(f'/api/devtools/streams/?project_id={self.project.id}')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual([s['id'] for s in resp.json()], [built.id])

    def test_assign_ticket_to_active_stream_ok(self):
        self._make_ticket('GE-001', stream=None, status='ready')
        resp = self._post(
            '/api/devtools/tickets/GE-001/assign-stream/', {'stream_id': self.active.id}
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(DevToolsTicket.objects.get(id='GE-001').stream_id, self.active.id)
