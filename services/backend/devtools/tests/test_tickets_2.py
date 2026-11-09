from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase, tag
from django.utils import timezone

from ..factories import mkproject
from ..models import (
    DevToolsConversation,
    DevToolsTicket,
    Run,
    RunJob,
    RunnerToken,
)


@tag('desktop')
class TicketTitlesClaimTest(TestCase):
    """NextJobOut.ticket_titles — human-readable titles parallel to ticket_ids,
    derived by _ticket_title (extraction-draft title preferred, else the first
    non-empty line of what_to_do). Additive/defaulted; no CONTRACT_VERSION bump.
    Drives the runner's conventional branch/PR naming (feat|fix/<slug>-j<id>)."""

    def setUp(self):
        self.user = User.objects.create_user('tt_user', 'tt@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.token = RunnerToken.objects.create(project=self.project).token

    def _make_ticket(self, tid, what_to_do='do'):
        return DevToolsTicket.objects.create(
            id=tid,
            agent='a',
            type='feature',
            status='queued',
            prerequisites=[],
            what_to_do=what_to_do,
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
        )

    def _claim(self, path):
        return self.client.get(path, HTTP_AUTHORIZATION=f'Bearer {self.token}')

    def test_v1_claim_carries_ticket_titles(self):
        self._make_ticket('GE-TT1', 'Add dark mode toggle\nMore detail below')
        self._make_ticket('GE-TT2', 'Fix login crash')
        resp = self._claim('/api/devtools/runner/next-job/')
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(len(body['ticket_titles']), len(body['ticket_ids']))
        self.assertEqual(
            dict(zip(body['ticket_ids'], body['ticket_titles'])),  # noqa: B905
            {'GE-TT1': 'Add dark mode toggle', 'GE-TT2': 'Fix login crash'},
        )

    def test_v2_claim_carries_ticket_titles(self):
        # The production runner defaults to next-job-v2 — it must carry titles too.
        self._make_ticket('GE-TT3', 'Improve performance of the board')
        resp = self._claim('/api/devtools/runner/next-job-v2/')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['ticket_titles'], ['Improve performance of the board'])

    def test_extracted_draft_title_preferred(self):
        # A ticket converted from a chat-extracted draft carries the draft's short
        # imperative title, not the (longer) what_to_do first line.
        from ..models import DevToolsExtractedTicket  # local import: keep top-of-file untouched

        ticket = self._make_ticket('GE-TT4', 'long spec body first line')
        DevToolsExtractedTicket.objects.create(
            agent='a',
            type='feature',
            title='Ship the widget',
            what_to_do='x',
            acceptance_criteria=[],
            prerequisites=[],
            notes='',
            actual_ticket=ticket,
        )
        resp = self._claim('/api/devtools/runner/next-job/')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['ticket_titles'], ['Ship the widget'])

    def test_whitespace_only_draft_title_falls_back_to_what_to_do(self):
        # A whitespace-only draft title must NOT short-circuit the fallback.
        from ..models import DevToolsExtractedTicket  # local import: keep top-of-file untouched

        ticket = self._make_ticket('GE-TT5', 'Real first line')
        DevToolsExtractedTicket.objects.create(
            agent='a',
            type='feature',
            title='   ',
            what_to_do='x',
            acceptance_criteria=[],
            prerequisites=[],
            notes='',
            actual_ticket=ticket,
        )
        resp = self._claim('/api/devtools/runner/next-job/')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['ticket_titles'], ['Real first line'])

    def test_title_interior_whitespace_normalized(self):
        # LLM-extracted titles can carry '\n'/tabs — normalized to single spaces
        # so they never reach `gh pr create --title` or the body bullets raw.
        from ..models import DevToolsExtractedTicket  # local import: keep top-of-file untouched

        ticket = self._make_ticket('GE-TT6', 'fallback')
        DevToolsExtractedTicket.objects.create(
            agent='a',
            type='feature',
            title='Ship\nthe\twidget',
            what_to_do='x',
            acceptance_criteria=[],
            prerequisites=[],
            notes='',
            actual_ticket=ticket,
        )
        resp = self._claim('/api/devtools/runner/next-job/')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['ticket_titles'], ['Ship the widget'])


class OwnerFilteringTest(TestCase):
    """User B cannot see or mutate User A's data, and receives 404 (not 403 or a data leak).

    A ticket and a chat live in a project, and the project is the boundary: B, outside A's
    workspace, gets a 404 naming A's project, and naming B's own project does not reach A's
    rows by id either."""

    def setUp(self):
        self.user_a = User.objects.create_user('owner_a', 'a@test.com', 'passA')
        self.user_b = User.objects.create_user('owner_b', 'b@test.com', 'passB')
        self.project_a = mkproject(name='A', github_repo='o/a', owner=self.user_a)
        self.project_b = mkproject(name='B', github_repo='o/b', owner=self.user_b)
        self.ticket = DevToolsTicket.objects.create(
            id='GE-001',
            agent='domain-general',
            type='feature',
            status='ready',
            prerequisites=[],
            what_to_do='Test task',
            acceptance_criteria=[],
            notes='',
            owner=self.user_a,
            project=self.project_a,
        )
        self.conv = DevToolsConversation.objects.create(
            title='Test',
            model='claude-haiku-4-5-20251001',
            owner=self.user_a,
            project=self.project_a,
        )
        self.conv_id = str(self.conv.id)

    def _as_b_in_each_project(self):
        """A's project (B is no member) and B's own: both must refuse A's rows."""
        self.client.force_login(self.user_b)
        return (self.project_a.id, self.project_b.id)

    def test_user_b_cannot_list_user_a_tickets(self):
        """GET /tickets/ as user_b: A's project is a 404, B's own lists nothing of A's."""
        self.client.force_login(self.user_b)
        response = self.client.get(f'/api/devtools/tickets/?project_id={self.project_a.id}')
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b'GE-001', response.content)
        response = self.client.get(f'/api/devtools/tickets/?project_id={self.project_b.id}')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_user_b_cannot_patch_user_a_ticket(self):
        """PATCH /tickets/GE-001/ as user_b returns 404 and leaves the ticket alone."""
        for pid in self._as_b_in_each_project():
            response = self.client.patch(
                f'/api/devtools/tickets/GE-001/?project_id={pid}',
                data={'current_status': 'ready', 'new_status': 'in_progress'},
                content_type='application/json',
            )
            self.assertEqual(response.status_code, 404, f'project {pid}')
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, 'ready')

    def test_user_b_cannot_put_user_a_ticket(self):
        """PUT /tickets/GE-001/ as user_b returns 404 and leaves the ticket alone."""
        for pid in self._as_b_in_each_project():
            response = self.client.put(
                f'/api/devtools/tickets/GE-001/?project_id={pid}',
                data={
                    'what_to_do': 'Hijacked',
                    'acceptance_criteria': [],
                    'notes': '',
                    'prerequisites': [],
                },
                content_type='application/json',
            )
            self.assertEqual(response.status_code, 404, f'project {pid}')
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.what_to_do, 'Test task')

    def test_user_b_cannot_read_user_a_conversation_messages(self):
        """GET /conversations/<id>/messages/ as user_b returns 404."""
        for pid in self._as_b_in_each_project():
            response = self.client.get(
                f'/api/devtools/conversations/{self.conv_id}/messages/?project_id={pid}'
            )
            self.assertEqual(response.status_code, 404, f'project {pid}')

    def test_user_b_cannot_delete_user_a_conversation(self):
        """DELETE /conversations/<id>/ as user_b returns 404 and deletes nothing."""
        for pid in self._as_b_in_each_project():
            response = self.client.delete(
                f'/api/devtools/conversations/{self.conv_id}/?project_id={pid}'
            )
            self.assertEqual(response.status_code, 404, f'project {pid}')
        self.conv.refresh_from_db()
        self.assertFalse(self.conv.is_deleted)

    def test_user_b_cannot_list_user_a_conversations(self):
        """GET /conversations/ as user_b: A's project is a 404, B's own lists nothing."""
        self.client.force_login(self.user_b)
        response = self.client.get(f'/api/devtools/conversations/?project_id={self.project_a.id}')
        self.assertEqual(response.status_code, 404)
        response = self.client.get(f'/api/devtools/conversations/?project_id={self.project_b.id}')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_user_a_can_see_own_ticket(self):
        """GET /tickets/ as user_a returns exactly one ticket (GE-001)."""
        self.client.force_login(self.user_a)
        response = self.client.get(f'/api/devtools/tickets/?project_id={self.project_a.id}')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]['id'], 'GE-001')

    def test_create_ticket_stamps_owner(self):
        """POST /tickets/ stamps the project's owner and the project on the created ticket."""
        self.client.force_login(self.user_a)
        response = self.client.post(
            f'/api/devtools/tickets/?project_id={self.project_a.id}',
            data={
                'agent': 'domain-general',
                'type': 'feature',
                'prerequisites': [],
                'what_to_do': 'New task',
                'acceptance_criteria': [],
                'notes': '',
            },
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200, response.content)
        created_ticket = DevToolsTicket.objects.get(
            id=response.json()['id'], project=self.project_a
        )
        self.assertEqual(created_ticket.owner, self.user_a)


class TicketPrUrlTest(TestCase):
    """A ticket carries the PR its latest run opened, so the board can link to it."""

    def setUp(self):
        self.user = User.objects.create_user('pr_user', 'pr@test.com', 'pw')
        self.project = mkproject(name='P', github_repo='o/r', owner=self.user)
        self.ticket = DevToolsTicket.objects.create(
            id='PR-1',
            type='fix',
            what_to_do='x',
            owner=self.user,
            project=self.project,
            status='done',
        )
        run = Run.objects.create(owner=self.user, project=self.project)
        now = timezone.now()
        for url, ago in (('https://github.com/o/r/pull/21', 60), ('', 30)):
            RunJob.objects.create(
                run=run,
                ticket=self.ticket,
                owner=self.user,
                project=self.project,
                status='done',
                pr_url=url,
                completed_at=now - timedelta(seconds=ago),
            )
        self.client.force_login(self.user)

    def _row(self):
        resp = self.client.get(f'/api/devtools/tickets/?project_id={self.project.id}')
        self.assertEqual(resp.status_code, 200, resp.content)
        return resp.json()[0]

    def test_the_board_list_carries_the_pr(self):
        self.assertEqual(self._row()['pr_url'], 'https://github.com/o/r/pull/21')

    def test_a_ticket_with_no_pr_says_so_with_an_empty_string(self):
        RunJob.objects.filter(ticket=self.ticket).update(pr_url='')
        self.assertEqual(self._row()['pr_url'], '')
