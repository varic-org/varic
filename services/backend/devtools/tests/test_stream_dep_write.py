"""The write-time lane guards: every path that can WRITE a prerequisite must refuse
a cross-lane one. create_ticket, the edit-modal PUT (bughunter HOLE #1), the batch
endpoint's cross-batch real ids (HOLE #2), and draft→ticket conversion (HOLE #3).

Split out of the app-level `devtools/tests.py` (2026-08-22); the run-time readiness
gate lives in test_stream_dep_claim.py, the move/discard/archive guards in
test_stream_dep_move.py.
"""

from django.test import TransactionTestCase

from ..harness.stream_dep import StreamDepMixin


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
