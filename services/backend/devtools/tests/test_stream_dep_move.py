"""Moving a ticket between lanes must never leave an edge behind: assign-stream
rejects a move that strands its own prereq or orphans a dependent, discard moves
everything together, and archive strips the references it would otherwise strand
(bughunter HOLE #4 and its reverse leak).

Split out of the app-level `devtools/tests.py` (2026-08-22).
"""

from django.test import TransactionTestCase

from ..harness.stream_dep import StreamDepMixin
from ..models import DevToolsTicket


class StreamDepMoveTest(StreamDepMixin, TransactionTestCase):
    """assign_ticket_stream / discard_stream / archive_stream: the lane invariant has
    to survive every way a ticket can change lanes."""

    # ── assign_ticket_stream move guard ──────────────────────────────────────────
    def test_move_orphaning_dependent_rejected(self):
        # GE-002 (stream A) depends on GE-001 (stream A). Moving GE-001 to stream B would
        # orphan GE-002 across lanes -> reject.
        self._make_ticket('GE-001', stream=self.stream_a)
        self._make_ticket('GE-002', stream=self.stream_a, prerequisites=['GE-001'])
        resp = self.client.post(
            f'/api/devtools/tickets/GE-001/assign-stream/?project_id={self.project.id}',
            data={'stream_id': self.stream_b.id},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 422, resp.content)
        self.assertIn('GE-002', resp.json()['detail'])

    def test_move_stranding_own_prereq_rejected(self):
        # GE-002 (stream A) depends on GE-001 (stream A). Moving GE-002 to stream B strands
        # its own prereq GE-001 in stream A -> reject.
        self._make_ticket('GE-001', stream=self.stream_a)
        self._make_ticket('GE-002', stream=self.stream_a, prerequisites=['GE-001'])
        resp = self.client.post(
            f'/api/devtools/tickets/GE-002/assign-stream/?project_id={self.project.id}',
            data={'stream_id': self.stream_b.id},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 422, resp.content)
        self.assertIn('GE-001', resp.json()['detail'])

    def test_move_no_cross_lane_edges_allowed(self):
        # A ticket with no prereqs and no dependents can move freely.
        self._make_ticket('GE-001', stream=self.stream_a)
        resp = self.client.post(
            f'/api/devtools/tickets/GE-001/assign-stream/?project_id={self.project.id}',
            data={'stream_id': self.stream_b.id},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)

    # ── assign_ticket_stream: additional edge cases (verification) ───────────────
    def test_move_to_general_stranding_prereq_rejected(self):
        # GE-002 (stream A) depends on GE-001 (stream A). Moving GE-002 to General strands
        # its prereq GE-001 in stream A -> reject.
        self._make_ticket('GE-001', stream=self.stream_a, status='done')
        self._make_ticket('GE-002', stream=self.stream_a, prerequisites=['GE-001'])
        resp = self.client.post(
            f'/api/devtools/tickets/GE-002/assign-stream/?project_id={self.project.id}',
            data={'stream_id': None},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 422, resp.content)

    def test_move_middle_of_chain_rejected(self):
        # Chain A(GE-001) <- B(GE-002) <- C(GE-003), all in stream A. Moving the middle B to
        # stream B both strands its prereq (GE-001) AND orphans its dependent (GE-003).
        self._make_ticket('GE-001', stream=self.stream_a, status='done')
        self._make_ticket('GE-002', stream=self.stream_a, prerequisites=['GE-001'])
        self._make_ticket('GE-003', stream=self.stream_a, prerequisites=['GE-002'])
        resp = self.client.post(
            f'/api/devtools/tickets/GE-002/assign-stream/?project_id={self.project.id}',
            data={'stream_id': self.stream_b.id},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 422, resp.content)

    def test_move_leaf_with_no_dependents_to_general_ok_when_no_prereqs(self):
        # A leaf with no prereqs and no dependents in stream A -> can move to General.
        self._make_ticket('GE-001', stream=self.stream_a)
        resp = self.client.post(
            f'/api/devtools/tickets/GE-001/assign-stream/?project_id={self.project.id}',
            data={'stream_id': None},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(DevToolsTicket.objects.get(id='GE-001').stream_id, None)

    # ── discard_stream: all tickets move together (no cross-lane edge) ───────────
    def test_discard_stream_keeps_edges_consistent(self):
        self._make_ticket('GE-001', stream=self.stream_a, status='done')
        self._make_ticket('GE-002', stream=self.stream_a, status='queued', prerequisites=['GE-001'])

        resp = self.client.delete(
            f'/api/devtools/streams/{self.stream_a.id}/?project_id={self.project.id}'
        )
        self.assertEqual(resp.status_code, 204, resp.content)
        # Both tickets survive in General; the same-lane edge is preserved.
        self.assertEqual(DevToolsTicket.objects.get(id='GE-001').stream_id, None)
        self.assertEqual(DevToolsTicket.objects.get(id='GE-002').stream_id, None)
        self._assert_no_cross_lane_edges()

    def _assert_no_cross_lane_edges(self):
        """Invariant checker: for every ticket, each EXISTING prereq is in the same lane."""
        lane = {t.id: t.stream_id for t in DevToolsTicket.objects.filter(project=self.project)}
        for t in DevToolsTicket.objects.filter(project=self.project):
            for p in t.prerequisites or []:
                if p in lane:
                    self.assertEqual(
                        lane[p],
                        t.stream_id,
                        f'{t.id} (lane {t.stream_id}) has cross-lane prereq {p} (lane {lane[p]})',
                    )
