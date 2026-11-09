from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from ..factories import (
    mkproject,
)
from ..models import (
    DevToolsConversation,
    DevToolsTicket,
    RunSession,
)


class ShippedStreamReadOnlyTest(TestCase):
    """A shipped stream (status=CLOSED, merge_state=SHIPPED) is FULLY read-only: sends,
    extraction, draft->ticket conversion, new conversations and stream-reassignment all 409;
    closed_at is serialized on StreamOut; ACTIVE streams keep working. feat/shipped-stream-readonly.

    (Reconstructed after a bughunter probe-revert clobbered codezilla's original copy; also
    adds test_assign_ticket_to_shipped_stream_409 for the F1 drag/drop dead-lane hole.)"""

    READONLY = 'This workstream shipped — its conversations are read-only.'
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
            merge_state=RunSession.MergeState.SHIPPED,
            base_branch='runner/stream-1',
            closed_at=timezone.now(),
        )
        self.active = RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name='Active',
            auto_close=False,
            status=RunSession.Status.ACTIVE,
            merge_state=RunSession.MergeState.IDLE,
            base_branch='runner/stream-2',
        )
        self.client.force_login(self.user)

    def _conv(self, stream):
        return DevToolsConversation.objects.create(
            owner=self.user, project=self.project, stream=stream, title='c'
        )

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

    # ── (a) send into a CLOSED-stream conversation → 409 ─────────────────────────
    def test_send_closed_stream_conversation_409(self):
        conv = self._conv(self.shipped)
        resp = self._post(
            '/api/devtools/chat/stream/',
            {
                'conversation_id': str(conv.id),
                'message': 'hi',
                'model': 'claude-haiku-4-5-20251001',
            },
        )
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertEqual(resp.json()['detail'], self.READONLY)

    def test_send_stream_endpoint_closed_stream_conversation_409(self):
        conv = self._conv(self.shipped)
        resp = self._post(
            '/api/devtools/chat/stream/',
            {
                'conversation_id': str(conv.id),
                'message': 'hi',
                'model': 'claude-haiku-4-5-20251001',
            },
        )
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertEqual(resp.json()['detail'], self.READONLY)

    def test_create_message_closed_stream_409(self):
        conv = self._conv(self.shipped)
        resp = self._post(
            '/api/devtools/chat/messages/',
            {'conversation_id': str(conv.id), 'role': 'user', 'content': 'hi'},
        )
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertEqual(resp.json()['detail'], self.READONLY)

    # ── (b) extract draft from a CLOSED-stream conversation → 409 ────────────────
    def test_extract_ticket_closed_stream_409(self):
        conv = self._conv(self.shipped)
        resp = self._post('/api/devtools/chat/extract-ticket/', {'conversation_id': str(conv.id)})
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertEqual(resp.json()['detail'], self.READONLY)

    def test_extract_tickets_closed_stream_409(self):
        conv = self._conv(self.shipped)
        resp = self._post('/api/devtools/chat/extract-tickets/', {'conversation_id': str(conv.id)})
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertEqual(resp.json()['detail'], self.READONLY)

    # ── (c) draft → ticket conversion → 409 ──────────────────────────────────────
    def test_create_ticket_from_extracted_closed_stream_409(self):
        from ..models import DevToolsExtractedTicket

        conv = self._conv(self.shipped)
        extracted = DevToolsExtractedTicket.objects.create(
            agent='',
            type='feature',
            title='t',
            what_to_do='w',
            acceptance_criteria=[],
            prerequisites=[],
            notes='',
            status=DevToolsExtractedTicket.Status.DRAFT,
        )
        resp = self._post(
            '/api/devtools/chat/create-ticket/',
            {'extracted_ticket_id': str(extracted.id), 'conversation_id': str(conv.id)},
        )
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertEqual(resp.json()['detail'], self.READONLY)

    def test_batch_create_closed_stream_409(self):
        conv = self._conv(self.shipped)
        resp = self._post(
            '/api/devtools/tickets/batch/',
            {
                'conversation_id': str(conv.id),
                'tickets': [
                    {'what_to_do': 'w', 'acceptance_criteria': [], 'prerequisites': [], 'notes': ''}
                ],
            },
        )
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertEqual(resp.json()['detail'], self.READONLY)

    # ── (d) new conversation on a CLOSED stream_id → 409 (explicit, not General) ──
    def test_new_conversation_closed_stream_id_409(self):
        resp = self._post(
            '/api/devtools/chat/stream/',
            {
                'conversation_id': None,
                'message': 'hi',
                'stream_id': self.shipped.id,
                'model': 'claude-haiku-4-5-20251001',
            },
        )
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertEqual(resp.json()['detail'], self.NEW_CHAT)

    # ── F1 (BLOCKER): drag/drop reassign a ticket onto a shipped stream → 409 ────
    def test_assign_ticket_to_shipped_stream_409(self):
        self._make_ticket('GE-001', stream=None, status='ready')  # General ticket
        resp = self._post(
            '/api/devtools/tickets/GE-001/assign-stream/', {'stream_id': self.shipped.id}
        )
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertEqual(resp.json()['detail'], self.NEW_CHAT)
        # Ticket must NOT have been bound to the dead lane.
        self.assertIsNone(DevToolsTicket.objects.get(id='GE-001').stream_id)

    # ── closed_at serialized on the stream list ──────────────────────────────────
    def test_closed_at_serialized_in_stream_list(self):
        resp = self.client.get(f'/api/devtools/streams/?project_id={self.project.id}')
        self.assertEqual(resp.status_code, 200, resp.content)
        by_id = {s['id']: s for s in resp.json()}
        self.assertIsNotNone(by_id[self.shipped.id]['closed_at'])
        self.assertIsNone(by_id[self.active.id]['closed_at'])

    # ── ACTIVE streams keep working (guard must not over-fire) ───────────────────
    def test_assign_ticket_to_active_stream_ok(self):
        self._make_ticket('GE-001', stream=None, status='ready')
        resp = self._post(
            '/api/devtools/tickets/GE-001/assign-stream/', {'stream_id': self.active.id}
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(DevToolsTicket.objects.get(id='GE-001').stream_id, self.active.id)

    def test_create_message_active_stream_ok(self):
        conv = self._conv(self.active)
        resp = self._post(
            '/api/devtools/chat/messages/',
            {'conversation_id': str(conv.id), 'role': 'user', 'content': 'hi'},
        )
        self.assertEqual(resp.status_code, 200, resp.content)
