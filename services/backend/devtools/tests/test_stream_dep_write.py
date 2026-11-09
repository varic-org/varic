"""The write-time lane guards: every path that can WRITE a prerequisite must refuse
a cross-lane one. create_ticket, the edit-modal PUT (bughunter HOLE #1), the batch
endpoint's cross-batch real ids (HOLE #2), and draft→ticket conversion (HOLE #3).

Split out of the app-level `devtools/tests.py` (2026-08-22); the run-time readiness
gate lives in test_stream_dep_claim.py, the move/discard/archive guards in
test_stream_dep_move.py.
"""

from django.test import TransactionTestCase

from ..harness.stream_dep import StreamDepMixin
from ..models import DevToolsConversation


class StreamDepIsolationTest(StreamDepMixin, TransactionTestCase):
    """A prerequisite must be in the SAME lane as its dependent (lane = stream_id; NULL =
    General). This half covers the write-time guards. See fix/stream-dep-isolation."""

    def _create(self, tid, prerequisites, stream_id=None):
        body = {
            'id': tid,
            'type': 'feature',
            'prerequisites': prerequisites,
            'what_to_do': 'do',
            'acceptance_criteria': [],
            'notes': '',
        }
        if stream_id is not None:
            body['stream_id'] = stream_id
        return self.client.post(
            f'/api/devtools/tickets/?project_id={self.project.id}',
            data=body,
            content_type='application/json',
        )

    # ── create_ticket write-time guard ───────────────────────────────────────────
    def test_create_same_stream_prereq_allowed(self):
        self._make_ticket('GE-001', stream=self.stream_a, status='done')
        resp = self._create('GE-002', ['GE-001'], stream_id=self.stream_a.id)
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_create_general_to_general_allowed(self):
        self._make_ticket('GE-001', stream=None, status='done')
        resp = self._create('GE-002', ['GE-001'])
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_create_cross_stream_prereq_rejected(self):
        self._make_ticket('GE-001', stream=self.stream_a, status='done')
        resp = self._create('GE-002', ['GE-001'], stream_id=self.stream_b.id)
        self.assertEqual(resp.status_code, 422, resp.content)
        self.assertIn('GE-001', resp.json()['detail'])

    def test_create_stream_to_general_prereq_rejected(self):
        self._make_ticket('GE-001', stream=self.stream_a, status='done')
        resp = self._create('GE-002', ['GE-001'])  # ticket = General, prereq in stream A
        self.assertEqual(resp.status_code, 422, resp.content)

    def test_create_general_to_stream_prereq_rejected(self):
        self._make_ticket('GE-001', stream=None, status='done')
        resp = self._create('GE-002', ['GE-001'], stream_id=self.stream_a.id)
        self.assertEqual(resp.status_code, 422, resp.content)

    def test_create_unknown_prereq_id_allowed(self):
        # Not-yet-existing prereq (later in the same plan) is NOT rejected at write time.
        resp = self._create('GE-002', ['GE-999'], stream_id=self.stream_a.id)
        self.assertEqual(resp.status_code, 200, resp.content)

    # ── update_ticket_content (PUT) write-time guard ─────────────────────────────
    # Bughunter HOLE #1 (critical): the edit-modal PUT rewrites `prerequisites` with no
    # lane check, fully bypassing the create-time guard. A user can create GE-002 cleanly
    # (no prereqs) then EDIT it to depend on a cross-lane ticket.
    def _put_content(self, tid, prerequisites):
        return self.client.put(
            f'/api/devtools/tickets/{tid}/?project_id={self.project.id}',
            data={
                'what_to_do': 'do',
                'acceptance_criteria': [],
                'notes': '',
                'prerequisites': prerequisites,
            },
            content_type='application/json',
        )

    def test_put_content_cross_stream_prereq_rejected(self):
        self._make_ticket('GE-001', stream=self.stream_a, status='done')
        self._make_ticket('GE-002', stream=self.stream_b, status='ready')  # editable
        resp = self._put_content('GE-002', ['GE-001'])  # cross-lane edge via edit
        self.assertEqual(resp.status_code, 422, resp.content)
        self.assertIn('GE-001', resp.json()['detail'])

    def test_put_content_stream_to_general_prereq_rejected(self):
        self._make_ticket('GE-001', stream=self.stream_a, status='done')
        self._make_ticket('GE-002', stream=None, status='ready')  # General, editable
        resp = self._put_content('GE-002', ['GE-001'])
        self.assertEqual(resp.status_code, 422, resp.content)

    def test_put_content_same_stream_prereq_allowed(self):
        # Regression: a same-lane prereq must still be editable in.
        self._make_ticket('GE-001', stream=self.stream_a, status='done')
        self._make_ticket('GE-002', stream=self.stream_a, status='ready')
        resp = self._put_content('GE-002', ['GE-001'])
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_put_content_unknown_prereq_allowed(self):
        # Regression: an unknown prereq id is allowed (mirrors create's batch allowance).
        self._make_ticket('GE-002', stream=self.stream_a, status='ready')
        resp = self._put_content('GE-002', ['GE-999'])
        self.assertEqual(resp.status_code, 200, resp.content)

    # ── create_tickets_batch write-time guard (cross-batch real ids) ─────────────
    # Bughunter HOLE #2 (high): the batch endpoint resolves intra-batch $-symbols to the
    # batch's own stream (safe), but appends CROSS-batch real ticket ids verbatim with no
    # lane check. A batch created on a stream-scoped conversation can list an existing
    # General ticket id as a prereq -> cross-lane edge that never runs.
    def _batch(self, conversation_id, tickets):
        return self.client.post(
            f'/api/devtools/tickets/batch/?project_id={self.project.id}',
            data={'conversation_id': str(conversation_id), 'tickets': tickets},
            content_type='application/json',
        )

    def _make_conv(self, stream=None):

        return DevToolsConversation.objects.create(
            owner=self.user, project=self.project, stream=stream, title='c'
        )

    def test_batch_cross_lane_real_prereq_rejected(self):
        # Existing General ticket; batch created on stream A referencing it cross-lane.
        self._make_ticket('GE-001', stream=None, status='done')
        conv = self._make_conv(stream=self.stream_a)
        resp = self._batch(
            conv.id,
            [
                {
                    'what_to_do': 'w',
                    'acceptance_criteria': [],
                    'prerequisites': ['GE-001'],
                    'notes': '',
                },
            ],
        )
        self.assertEqual(resp.status_code, 422, resp.content)
        self.assertIn('GE-001', resp.json()['detail'])

    def test_batch_intra_batch_symbols_allowed(self):
        # Regression: intra-batch $-symbol deps resolve to the batch's own lane -> fine.
        conv = self._make_conv(stream=self.stream_a)
        resp = self._batch(
            conv.id,
            [
                {
                    'local_id': '$T1',
                    'what_to_do': 'first',
                    'acceptance_criteria': [],
                    'prerequisites': [],
                    'notes': '',
                },
                {
                    'local_id': '$T2',
                    'what_to_do': 'second',
                    'acceptance_criteria': [],
                    'prerequisites': ['$T1'],
                    'notes': '',
                },
            ],
        )
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_batch_same_lane_real_prereq_allowed(self):
        # Regression: cross-batch real prereq that IS in the same lane is fine.
        self._make_ticket('GE-001', stream=self.stream_a, status='done')
        conv = self._make_conv(stream=self.stream_a)
        resp = self._batch(
            conv.id,
            [
                {
                    'what_to_do': 'w',
                    'acceptance_criteria': [],
                    'prerequisites': ['GE-001'],
                    'notes': '',
                },
            ],
        )
        self.assertEqual(resp.status_code, 200, resp.content)

    # ── create_ticket_from_extracted write-time guard ───────────────────────────
    # Bughunter HOLE #3 (medium): converting a draft into a formal ticket copies the
    # draft's prerequisites onto the conversation's stream with no lane check.
    def _make_extracted(self, prerequisites):
        from ..models import DevToolsExtractedTicket

        return DevToolsExtractedTicket.objects.create(
            agent='',
            type='feature',
            title='t',
            what_to_do='w',
            acceptance_criteria=[],
            prerequisites=prerequisites,
            notes='',
            status=DevToolsExtractedTicket.Status.DRAFT,
        )

    def test_create_from_extracted_cross_lane_rejected(self):
        self._make_ticket('GE-001', stream=None, status='done')  # General prereq
        conv = self._make_conv(stream=self.stream_a)  # convert onto stream A
        extracted = self._make_extracted(['GE-001'])
        resp = self.client.post(
            f'/api/devtools/chat/create-ticket/?project_id={self.project.id}',
            data={'extracted_ticket_id': str(extracted.id), 'conversation_id': str(conv.id)},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 422, resp.content)
        self.assertIn('GE-001', resp.json()['detail'])

    def test_create_from_extracted_same_lane_allowed(self):
        # Regression: same-lane prereq converts fine.
        self._make_ticket('GE-001', stream=self.stream_a, status='done')
        conv = self._make_conv(stream=self.stream_a)
        extracted = self._make_extracted(['GE-001'])
        resp = self.client.post(
            f'/api/devtools/chat/create-ticket/?project_id={self.project.id}',
            data={'extracted_ticket_id': str(extracted.id), 'conversation_id': str(conv.id)},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
