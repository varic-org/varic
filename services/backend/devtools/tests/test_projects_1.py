from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from ..factories import attach_box, mkproject
from ..models import (
    DevToolsConversation,
    DevToolsTicket,
    HostWork,
    Project,
    ProjectCredential,
    Run,
    RunJob,
    RunnerToken,
)


class DeleteProjectTest(TestCase):
    """Tests for DELETE /api/devtools/projects/{project_id}/ endpoint (GE-117)."""

    def setUp(self):
        self.user_a = User.objects.create_user('owner_a', 'a@test.com', 'passA')
        self.user_b = User.objects.create_user('owner_b', 'b@test.com', 'passB')

        # Create a project for user_a with related records
        self.project_a = mkproject(
            name='Project A',
            github_repo='https://github.com/user_a/project_a',
            owner=self.user_a,
        )

        # Create a project for user_b
        self.project_b = mkproject(
            name='Project B',
            github_repo='https://github.com/user_b/project_b',
            owner=self.user_b,
        )

        # Create related records for project_a to test cascade deletion
        self.ticket = DevToolsTicket.objects.create(
            id='GE-001',
            agent='',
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
            title='Test Conversation',
            model='claude-haiku-4-5-20251001',
            owner=self.user_a,
            project=self.project_a,
        )

        self.run = Run.objects.create(
            owner=self.user_a,
            project=self.project_a,
            status='done',
        )

        self.run_job = RunJob.objects.create(
            run=self.run,
            ticket=self.ticket,
            owner=self.user_a,
            project=self.project_a,
            status='done',
        )

    def test_delete_project_returns_204_on_success(self):
        """DELETE /projects/{project_id}/ returns 204 when project exists and belongs to user."""
        self.client.force_login(self.user_a)
        response = self.client.delete(f'/api/devtools/projects/{self.project_a.id}/')
        self.assertEqual(response.status_code, 204)

        # A SOFT delete: the row is marked, and it is gone from every surface the person has.
        self.assertIsNotNone(Project.objects.get(id=self.project_a.id).deleted_at)
        listed = self.client.get('/api/devtools/projects/').json()
        self.assertNotIn(self.project_a.id, [p['id'] for p in listed])
        self.assertEqual(
            self.client.delete(f'/api/devtools/projects/{self.project_a.id}/').status_code, 404
        )

    def test_delete_project_returns_404_if_not_found(self):
        """DELETE /projects/{nonexistent}/ returns 404."""
        self.client.force_login(self.user_a)
        response = self.client.delete('/api/devtools/projects/99999/')
        self.assertEqual(response.status_code, 404)

    def test_delete_project_returns_404_if_wrong_owner(self):
        """DELETE /projects/{other_user_project}/ as user_a returns 404."""
        self.client.force_login(self.user_a)
        response = self.client.delete(f'/api/devtools/projects/{self.project_b.id}/')
        self.assertEqual(response.status_code, 404)

        # Verify project_b is NOT deleted
        self.assertTrue(Project.objects.filter(id=self.project_b.id).exists())

    def test_delete_project_returns_401_if_unauthenticated(self):
        """DELETE /projects/{project_id}/ returns 401 without authentication."""
        response = self.client.delete(f'/api/devtools/projects/{self.project_a.id}/')
        self.assertEqual(response.status_code, 401)

        # Verify project is NOT deleted
        self.assertTrue(Project.objects.filter(id=self.project_a.id).exists())

    def test_delete_project_cascades_to_tickets(self):
        """A deleted project's tickets are out of reach at once (the rows go with the later purge)."""
        self.client.force_login(self.user_a)

        # Verify ticket exists before delete
        self.assertTrue(DevToolsTicket.objects.filter(id=self.ticket.id).exists())

        response = self.client.delete(f'/api/devtools/projects/{self.project_a.id}/')
        self.assertEqual(response.status_code, 204)

        self.assertEqual(
            self.client.get(f'/api/devtools/projects/{self.project_a.id}/tickets/').status_code, 404
        )
        self.assertEqual(
            self.client.patch(
                f'/api/devtools/projects/{self.project_a.id}/tickets/{self.ticket.id}/',
                data={'title': 'x'},
                content_type='application/json',
            ).status_code,
            404,
        )

    def test_delete_project_cascades_to_conversations(self):
        """A deleted project's conversations are out of reach at once."""
        self.client.force_login(self.user_a)

        # Verify conversation exists before delete
        self.assertTrue(DevToolsConversation.objects.filter(id=self.conv.id).exists())

        response = self.client.delete(f'/api/devtools/projects/{self.project_a.id}/')
        self.assertEqual(response.status_code, 204)

        self.assertEqual(
            self.client.get(
                f'/api/devtools/projects/{self.project_a.id}/conversations/'
            ).status_code,
            404,
        )

    def test_delete_project_cascades_to_runs_and_jobs(self):
        """A deleted project's runs are out of reach at once."""
        self.client.force_login(self.user_a)

        # Verify run and job exist before delete
        self.assertTrue(Run.objects.filter(id=self.run.id).exists())
        self.assertTrue(RunJob.objects.filter(id=self.run_job.id).exists())

        response = self.client.delete(f'/api/devtools/projects/{self.project_a.id}/')
        self.assertEqual(response.status_code, 204)

        self.assertEqual(
            self.client.get(f'/api/devtools/projects/{self.project_a.id}/runs/').status_code, 404
        )

    def test_project_patch_schema_has_optional_fields(self):
        """Verify that ProjectPatch schema has name and github_repo as optional fields."""
        # This is a schema validation test. We test by attempting a PATCH with
        # missing fields and ensuring it succeeds (doesn't require them).
        self.client.force_login(self.user_a)

        # PATCH with only name (github_repo omitted)
        response = self.client.patch(
            f'/api/devtools/projects/{self.project_a.id}/',
            data={'name': 'Updated Name'},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        self.project_a.refresh_from_db()
        self.assertEqual(self.project_a.name, 'Updated Name')

        # PATCH with only github_repo (name omitted)
        response = self.client.patch(
            f'/api/devtools/projects/{self.project_a.id}/',
            data={'github_repo': 'https://github.com/new/repo'},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        self.project_a.refresh_from_db()
        self.assertEqual(self.project_a.github_repo, 'https://github.com/new/repo')

        # PATCH with empty body (both optional)
        response = self.client.patch(
            f'/api/devtools/projects/{self.project_a.id}/',
            data={},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)


class ProjectSoftDeleteTest(TestCase):
    """Soft delete (2026-08-13). The point is not recoverability for its own sake — it is that
    a project's secrets and rows outlive the delete only while a box is still working on it.

    Postgres-only like the rest of this file (`manage.py test devtools`)."""

    def setUp(self):
        self.user = User.objects.create_superuser('sd_user', 'sd@test.com', 'pw')
        self.project = mkproject(name='doomed', github_repo='o/r', owner=self.user)
        self.RunnerToken = RunnerToken
        self.token = RunnerToken.objects.create(project=self.project).token
        self.client.force_login(self.user)

    def _delete(self):
        return self.client.delete(f'/api/devtools/projects/{self.project.id}/')

    def _unit(self, state=HostWork.State.RUNNING):
        host = self.project.box or attach_box(self.project, work_kinds=['setup', 'tickets'])
        return HostWork.objects.create(
            project=self.project,
            workspace_id=self.project.workspace_id,
            kind=HostWork.Kind.TICKETS,
            state=state,
            host=host,
            claimed_at=timezone.now(),
        )

    def _unit_ends(self, unit):
        unit.state = HostWork.State.FAILED
        unit.ended_at = timezone.now()
        unit.save(update_fields=['state', 'ended_at'])

    def test_delete_marks_the_row_and_asks_its_box_units_to_stop(self):
        running = self._unit()
        r = self._delete()
        self.assertEqual(r.status_code, 204, r.content)
        self.project.refresh_from_db()
        self.assertIsNotNone(self.project.deleted_at)
        running.refresh_from_db()
        self.assertTrue(running.cancel_requested)

    def test_delete_leaves_finished_units_alone(self):
        done = self._unit(state=HostWork.State.DONE)
        self._delete()
        done.refresh_from_db()
        self.assertFalse(done.cancel_requested)

    def test_a_deleted_project_disappears_from_every_user_surface(self):
        self._delete()
        self.assertEqual(self.client.get('/api/devtools/projects/').json(), [])
        # access_q surface (get_project_or_404)…
        r = self.client.get(f'/api/devtools/projects/{self.project.id}/')
        self.assertEqual(r.status_code, 404, r.content)
        # …and the OWNER-ONLY surface, which filters by owner rather than through access_q and
        # therefore needed its own clause. This is the lookup `delete_project` itself uses.
        r = self.client.get(f'/api/devtools/projects/{self.project.id}/credentials/')
        self.assertEqual(r.status_code, 404, r.content)
        self.assertEqual(self._delete().status_code, 404, 'a second delete must not find it')

    def test_a_deleted_project_is_handed_no_more_work(self):
        """The runner token stays valid on purpose until the unit is down, so 'the token works'
        must not be readable as 'this project should get work'."""
        DevToolsTicket.objects.create(
            id='SD-1',
            agent='',
            type='feature',
            status='queued',
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
        )
        r = self.client.get(
            '/api/devtools/runner/next-job-v2/?caps=user-branch',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(r.status_code, 200, 'precondition: claimable before the delete')
        self._delete()
        DevToolsTicket.objects.filter(id='SD-1').update(status='queued')
        r = self.client.get(
            '/api/devtools/runner/next-job-v2/?caps=user-branch',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(r.status_code, 204, 'a deleted project must claim nothing')

    def test_purge_keeps_secrets_while_a_unit_runs_and_revokes_them_once_it_ends(self):
        """A 30-day recovery window must not mean a 30-day-old live GitHub token — but a runner
        still mid-ticket must not start failing its credential fetch either."""
        from devtools.tasks import purge_deleted_projects

        ProjectCredential.objects.create(project=self.project)
        unit = self._unit()
        self._delete()
        purge_deleted_projects()
        self.assertTrue(self.RunnerToken.objects.filter(project=self.project).exists())
        self.assertTrue(ProjectCredential.objects.filter(project=self.project).exists())

        self._unit_ends(unit)
        purge_deleted_projects()
        self.assertFalse(self.RunnerToken.objects.filter(project=self.project).exists())
        self.assertFalse(ProjectCredential.objects.filter(project=self.project).exists())
        self.assertTrue(
            Project.objects.filter(id=self.project.id).exists(),
            'the project itself waits for the grace period',
        )

    def test_purge_revokes_at_once_when_no_unit_ever_ran(self):
        from devtools.tasks import purge_deleted_projects

        self._delete()
        purge_deleted_projects()
        self.assertFalse(self.RunnerToken.objects.filter(project=self.project).exists())

    def test_purge_revokes_integration_connections_too(self):
        """Connections were the one secret store stage 1 forgot — a Slack bot token, a
        GitHub token and database passwords all sat live in `Connection.secret_config`
        for the whole 30-day window, which is exactly what this stage exists to prevent.
        Revoking here also releases the Slack workspace binding the row was squatting."""
        from agentbuilder.models import Connection
        from devtools.tasks import purge_deleted_projects

        conn = Connection.objects.create(
            project=self.project,
            owner=self.user,
            integration='slack',
            name='ws',
            public_config={'team_id': 'T9'},
        )
        unit = self._unit()
        self._delete()
        purge_deleted_projects()
        self.assertTrue(
            Connection.objects.filter(id=conn.id).exists(),
            'unit still running — nothing is revoked yet',
        )
        self._unit_ends(unit)
        purge_deleted_projects()
        self.assertFalse(Connection.objects.filter(id=conn.id).exists())

    def test_purge_refuses_while_a_unit_still_runs_however_old(self):
        from devtools.tasks import purge_deleted_projects

        self._unit()
        self._delete()
        Project.objects.filter(id=self.project.id).update(
            deleted_at=timezone.now() - timezone.timedelta(days=365)
        )
        out = purge_deleted_projects()
        self.assertEqual(out['purged'], 0)
        self.assertEqual(out['blocked'], 1)
        self.assertTrue(Project.objects.filter(id=self.project.id).exists())
        self.assertTrue(
            self.RunnerToken.objects.filter(project=self.project).exists(),
            'the running unit keeps its token',
        )

    def test_purge_hard_deletes_once_the_grace_period_passes_and_nothing_runs(self):
        from devtools.tasks import purge_deleted_projects

        self._unit_ends(self._unit())
        self._delete()
        Project.objects.filter(id=self.project.id).update(
            deleted_at=timezone.now() - timezone.timedelta(days=365)
        )
        out = purge_deleted_projects()
        self.assertEqual(out['purged'], 1)
        self.assertFalse(Project.objects.filter(id=self.project.id).exists())
