"""The run-time half: next_job_v2's lane-scoped readiness gate. A done prereq in
another lane (or in General, or dangling) must not make a dependent claimable — and
the normal flow must not be blocked by a false positive.

Split out of the app-level `devtools/tests.py` (2026-08-22).
"""

from django.test import TransactionTestCase, tag

from ..harness.stream_dep import StreamDepMixin


@tag('desktop')
class StreamDepClaimTest(StreamDepMixin, TransactionTestCase):
    """Lane-scoped readiness in next_job_v2: a prereq only counts when it is in the
    dependent's own lane (lane = stream_id; NULL = General)."""

    def _claim(self):
        return self.client.get(
            '/api/devtools/runner/next-job-v2/', HTTP_AUTHORIZATION=f'Bearer {self.token}'
        )

    # ── next_job_v2 lane-scoped readiness ────────────────────────────────────────
    def test_claim_blocks_cross_stream_done_prereq(self):
        # Prereq is done but in a DIFFERENT stream -> dependent must NOT be claimed.
        self._make_ticket('GE-001', stream=self.stream_b, status='done')
        self._make_ticket('GE-002', stream=self.stream_a, status='queued', prerequisites=['GE-001'])
        resp = self._claim()
        self.assertEqual(resp.status_code, 204, resp.content)

    def test_claim_allows_same_stream_done_prereq(self):
        self._make_ticket('GE-001', stream=self.stream_a, status='done')
        self._make_ticket('GE-002', stream=self.stream_a, status='queued', prerequisites=['GE-001'])
        resp = self._claim()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['ticket_ids'], ['GE-002'])

    def test_claim_allows_general_to_general_done_prereq(self):
        self._make_ticket('GE-001', stream=None, status='done')
        self._make_ticket('GE-002', stream=None, status='queued', prerequisites=['GE-001'])
        resp = self._claim()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['ticket_ids'], ['GE-002'])

    def test_claim_blocks_dangling_prereq(self):
        self._make_ticket('GE-002', stream=self.stream_a, status='queued', prerequisites=['GE-404'])
        resp = self._claim()
        self.assertEqual(resp.status_code, 204, resp.content)

    def test_claim_blocks_general_prereq_for_stream_ticket(self):
        # done prereq in General, dependent in a stream -> cross-lane, blocked.
        self._make_ticket('GE-001', stream=None, status='done')
        self._make_ticket('GE-002', stream=self.stream_a, status='queued', prerequisites=['GE-001'])
        resp = self._claim()
        self.assertEqual(resp.status_code, 204, resp.content)

    # ── next_job_v2: no false-positive blocking of the normal flow ───────────────
    def test_claim_ticket_with_no_prereqs_runs(self):
        # Regression: a ticket with no prereqs is always ready (empty-prereq happy path).
        self._make_ticket('GE-001', stream=self.stream_a, status='queued')
        resp = self._claim()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['ticket_ids'], ['GE-001'])

    def test_claim_multi_prereq_all_same_lane_done_runs(self):
        # Two done same-lane prereqs -> dependent is ready.
        self._make_ticket('GE-001', stream=self.stream_a, status='done')
        self._make_ticket('GE-002', stream=self.stream_a, status='done')
        self._make_ticket(
            'GE-003', stream=self.stream_a, status='queued', prerequisites=['GE-001', 'GE-002']
        )
        resp = self._claim()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['ticket_ids'], ['GE-003'])

    def test_claim_one_of_many_prereqs_not_done_blocks(self):
        # One same-lane prereq still queued -> dependent blocked (correct, not a false-pos).
        self._make_ticket('GE-001', stream=self.stream_a, status='done')
        self._make_ticket('GE-002', stream=self.stream_a, status='queued')
        self._make_ticket(
            'GE-003', stream=self.stream_a, status='queued', prerequisites=['GE-001', 'GE-002']
        )
        resp = self._claim()
        # GE-002 has no prereqs so IT is claimable; GE-003 is not. Only GE-002 comes back.
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['ticket_ids'], ['GE-002'])
