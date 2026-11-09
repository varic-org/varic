import threading

from django.contrib.auth.models import User
from django.db import connections
from django.test import Client, TestCase, TransactionTestCase, tag

from ..factories import (
    mkproject,
)
from ..models import (
    DevToolsConversation,
    DevToolsTicket,
    RunSession,
)


@tag('desktop')
class TicketIdAllocatorTest(TransactionTestCase):
    """Lane-scoped ticket identity (plan §2.1).

    Ids are S{run_session.pk}-{seq:03d} in a stream lane and G{project.pk}-{seq:03d} in
    General, allocated off that lane's counter row. The counter row IS the allocation
    lock, which is what makes ids dense and gap-free under concurrency — the thing the
    old global per-prefix max-scan could not do.

    TransactionTestCase (not TestCase) is required: each thread needs its own real DB
    transaction to acquire and release row-level locks. TestCase wraps every test in one
    outer transaction, so select_for_update() would not block across threads and the
    concurrency test would pass vacuously.
    """

    def setUp(self):
        self.user = User.objects.create_superuser('testuser', 'test@example.com', 'testpass123')
        self.project = mkproject(name='Alloc', github_repo='o/r', owner=self.user)
        self.stream = RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name='Checkout',
            auto_close=False,
            status=RunSession.Status.ACTIVE,
        )

    def _payload(self, index, stream_id=None, **extra):
        body = {
            'type': 'backend',
            'prerequisites': [],
            'what_to_do': f'Task {index}',
            'acceptance_criteria': [],
            'notes': '',
        }
        if stream_id is not None:
            body['stream_id'] = stream_id
        body.update(extra)
        return body

    def _post(self, client, index, stream_id=None, **extra):
        return client.post(
            f'/api/devtools/tickets/?project_id={self.project.id}',
            data=self._payload(index, stream_id, **extra),
            content_type='application/json',
        )

    # ── shape ────────────────────────────────────────────────────────────
    def test_general_lane_id_shape_and_padding(self):
        self.client.force_login(self.user)
        for n in range(1, 4):
            resp = self._post(self.client, n)
            self.assertEqual(resp.status_code, 200, resp.content)
            self.assertEqual(resp.json()['id'], f'G{self.project.id}-{n:03d}')

    def test_stream_lane_id_shape(self):
        self.client.force_login(self.user)
        resp = self._post(self.client, 1, stream_id=self.stream.id)
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['id'], f'S{self.stream.id}-001')
        self.assertEqual(resp.json()['stream_id'], self.stream.id)

    def test_seq_over_999_widens_and_still_fits_max_length(self):
        from ..api import _allocate_ticket_id

        RunSession.objects.filter(pk=self.stream.pk).update(ticket_seq=999)
        self.stream.refresh_from_db()
        tid = _allocate_ticket_id(self.project, self.stream)
        self.assertEqual(tid, f'S{self.stream.id}-1000')
        self.assertLessEqual(len(tid), DevToolsTicket._meta.get_field('id').max_length)

    def test_lanes_are_independent_counters(self):
        from ..api import _allocate_ticket_id

        self.assertEqual(_allocate_ticket_id(self.project, None), f'G{self.project.id}-001')
        self.assertEqual(_allocate_ticket_id(self.project, self.stream), f'S{self.stream.id}-001')
        self.assertEqual(_allocate_ticket_id(self.project, None), f'G{self.project.id}-002')
        self.assertEqual(_allocate_ticket_id(self.project, self.stream), f'S{self.stream.id}-002')

    def test_general_lane_isolated_per_project(self):
        """Two projects both start at G{pk}-001 and cannot collide — the pk in the
        prefix is what makes the id globally unique without a cross-project scan."""
        from ..api import _allocate_ticket_id

        p2 = mkproject(name='Alloc2', github_repo='o/r2', owner=self.user)
        a = _allocate_ticket_id(self.project, None)
        b = _allocate_ticket_id(p2, None)
        self.assertEqual(a, f'G{self.project.id}-001')
        self.assertEqual(b, f'G{p2.id}-001')
        self.assertNotEqual(a, b)

    def test_allocation_is_not_shared_between_two_streams(self):
        from ..api import _allocate_ticket_id

        other = RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name='Billing',
            auto_close=False,
            status=RunSession.Status.ACTIVE,
        )
        self.assertEqual(_allocate_ticket_id(self.project, self.stream), f'S{self.stream.id}-001')
        self.assertEqual(_allocate_ticket_id(self.project, other), f'S{other.id}-001')

    # ── retry ────────────────────────────────────────────────────────────
    def test_retry_heals_when_the_allocated_id_is_already_taken(self):
        """A caller-supplied id can squat on the value the counter is about to mint.
        The counter bump survives the failed INSERT's savepoint rollback, so the retry
        allocates a HIGHER id and the create succeeds — the old per-prefix rescan
        re-derived the SAME colliding id five times and 500'd forever."""
        from ..api import _create_ticket_with_unique_id

        DevToolsTicket.objects.create(
            id=f'G{self.project.id}-001',
            type='feature',
            status='ready',
            what_to_do='squatter',
            owner=self.user,
            project=self.project,
        )
        ticket = _create_ticket_with_unique_id(
            self.project, None, type='feature', status='ready', what_to_do='healed'
        )
        self.assertEqual(ticket.id, f'G{self.project.id}-002')
        self.project.refresh_from_db()
        self.assertEqual(self.project.general_ticket_seq, 2)

    def test_caller_supplied_id_is_respected(self):
        self.client.force_login(self.user)
        resp = self._post(self.client, 1, id='GE-999')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['id'], 'GE-999')
        # An explicit id never consumes the lane counter.
        self.project.refresh_from_db()
        self.assertEqual(self.project.general_ticket_seq, 0)

    def test_duplicate_caller_supplied_id_returns_400(self):
        self.client.force_login(self.user)
        self.assertEqual(self._post(self.client, 1, id='GE-100').status_code, 200)
        self.assertEqual(self._post(self.client, 2, id='GE-100').status_code, 400)

    # ── concurrency (R112) ───────────────────────────────────────────────
    def _concurrent_creates(self, n, stream_id=None):
        results = [None] * n

        def worker(index):
            client = Client()
            client.force_login(self.user)
            try:
                results[index] = self._post(client, index, stream_id)
            finally:
                # Each thread opens its own real connection (the point of
                # TransactionTestCase). Leaving them open makes DROP DATABASE fail at
                # teardown with "being accessed by other users".
                connections.close_all()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        for i, resp in enumerate(results):
            self.assertIsNotNone(resp, f'Thread {i} produced no response')
            self.assertEqual(
                resp.status_code, 200, f'Thread {i} got HTTP {resp.status_code}: {resp.content}'
            )
        return [r.json()['id'] for r in results]

    def test_concurrent_extraction_in_one_stream_is_unique_and_dense(self):
        """R112: N simultaneous creates in the SAME stream produce N distinct ids with
        no gaps and no 500. Density is the real assertion — uniqueness alone would also
        hold for a scheme that skipped numbers, and a gap means a lost allocation."""
        n = 10
        ids = self._concurrent_creates(n, stream_id=self.stream.id)
        self.assertEqual(len(set(ids)), n, f'Duplicate ids: {sorted(ids)}')
        self.assertEqual(
            sorted(ids),
            [f'S{self.stream.id}-{i:03d}' for i in range(1, n + 1)],
            f'Ids are not dense: {sorted(ids)}',
        )
        self.stream.refresh_from_db()
        self.assertEqual(self.stream.ticket_seq, n)
        self.assertEqual(
            DevToolsTicket.objects.filter(project=self.project, stream=self.stream).count(), n
        )

    def test_concurrent_creates_in_general_lane_are_unique_and_dense(self):
        n = 10
        ids = self._concurrent_creates(n)
        self.assertEqual(sorted(ids), [f'G{self.project.id}-{i:03d}' for i in range(1, n + 1)])
        self.project.refresh_from_db()
        self.assertEqual(self.project.general_ticket_seq, n)

    def test_concurrent_creates_across_lanes_do_not_block_each_other(self):
        """Two lanes allocate from two different counter rows, so a stream create and a
        General create both land — the lock is per-lane, never global."""
        results = {}

        def worker(key, stream_id):
            client = Client()
            client.force_login(self.user)
            try:
                results[key] = self._post(client, 0, stream_id)
            finally:
                connections.close_all()

        threads = [
            threading.Thread(target=worker, args=('stream', self.stream.id)),
            threading.Thread(target=worker, args=('general', None)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results['stream'].json()['id'], f'S{self.stream.id}-001')
        self.assertEqual(results['general'].json()['id'], f'G{self.project.id}-001')

    def test_batch_extraction_allocates_dense_ids_in_the_conversation_lane(self):
        """The chat-extraction path (POST /tickets/batch/) inherits the conversation's
        stream and allocates from that lane — one counter, one lock, dense ids."""
        self.client.force_login(self.user)
        conv = DevToolsConversation.objects.create(
            project=self.project, owner=self.user, stream=self.stream
        )
        resp = self.client.post(
            f'/api/devtools/tickets/batch/?project_id={self.project.id}',
            data={
                'conversation_id': str(conv.id),
                'tickets': [
                    {
                        'what_to_do': f'item {i}',
                        'acceptance_criteria': [],
                        'prerequisites': [],
                        'notes': '',
                    }
                    for i in range(3)
                ],
            },
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(
            [t['id'] for t in resp.json()], [f'S{self.stream.id}-{i:03d}' for i in (1, 2, 3)]
        )


class TicketEditContentStatusGuardTest(TestCase):
    """PUT /tickets/{id}/ (content edit) is allowed in every state EXCEPT the two
    where a ticket shouldn't be mutated: in_progress (running) and done (terminal).
    ready/queued/blocked are all editable — see update_ticket_content."""

    def setUp(self):
        self.user = User.objects.create_user('editguard', 'eg@test.com', 'pw')
        self.project = mkproject(
            name='EG',
            github_repo='owner/repo',
            owner=self.user,
        )
        self.client.force_login(self.user)

    def _make_ticket(self, status, tid='EG-001'):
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
        )

    def _url(self, tid):
        return f'/api/devtools/tickets/{tid}/?project_id={self.project.id}'

    def _edit(self, tid, what='edited'):
        # Content-only edit: no status field, so the legal-transition guard never fires.
        return self.client.put(
            self._url(tid),
            data={'what_to_do': what, 'acceptance_criteria': [], 'notes': '', 'prerequisites': []},
            content_type='application/json',
        )

    def test_ready_editable(self):
        t = self._make_ticket('ready')
        resp = self._edit(t.id)
        self.assertEqual(resp.status_code, 200, resp.content)
        t.refresh_from_db()
        self.assertEqual(t.what_to_do, 'edited')

    def test_queued_editable(self):
        t = self._make_ticket('queued')
        resp = self._edit(t.id)
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_blocked_editable(self):
        t = self._make_ticket('blocked')
        resp = self._edit(t.id)
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_in_progress_rejected(self):
        t = self._make_ticket('in_progress')
        resp = self._edit(t.id, what='nope')
        self.assertEqual(resp.status_code, 400, resp.content)
        t.refresh_from_db()
        self.assertEqual(t.what_to_do, 'do')  # unchanged

    def test_done_rejected(self):
        t = self._make_ticket('done')
        resp = self._edit(t.id, what='nope')
        self.assertEqual(resp.status_code, 400, resp.content)
        t.refresh_from_db()
        self.assertEqual(t.what_to_do, 'do')  # unchanged


class TicketPathGuardTest(TestCase):
    """Guard 2: authoring-time file-path validation warns on paths that don't exist
    in the repo (the GE-135 bug), with the closest real-path suggestion."""

    def setUp(self):
        from devtools import api

        # Mock the repo file list so the test is hermetic (no GitHub call).
        self._orig = api._repo_file_set
        api._repo_file_set = lambda project: {
            'frontend/src/pages/ProjectsPage.tsx',
            'backend/devtools/api/__init__.py',
        }

    def tearDown(self):
        from devtools import api

        api._repo_file_set = self._orig

    def test_wrong_path_suggests_real_file(self):
        from devtools import api

        w = api._path_warning(object(), 'edit frontend/src/pages/ProjectsPage/ProjectsPage.tsx')
        self.assertIn('did you mean `frontend/src/pages/ProjectsPage.tsx`', w)

    def test_correct_path_no_warning(self):
        from devtools import api

        self.assertEqual(
            api._path_warning(object(), 'edit frontend/src/pages/ProjectsPage.tsx'), ''
        )

    def test_missing_file_flagged(self):
        from devtools import api

        self.assertIn(
            'not found in the repo', api._path_warning(object(), 'edit backend/devtools/nope.py')
        )

    def test_augment_notes_appends_warning(self):
        from devtools import api

        out = api._augment_notes(
            object(), 'orig', 'touch frontend/src/pages/ProjectsPage/ProjectsPage.tsx', []
        )
        self.assertTrue(out.startswith('orig'))
        self.assertIn('path check', out)

    def test_no_repo_list_skips_silently(self):
        from devtools import api

        api._repo_file_set = lambda project: None
        self.assertEqual(api._path_warning(object(), 'edit whatever/nope.tsx'), '')
