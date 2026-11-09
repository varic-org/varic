import json as _json

from django.contrib.auth.models import User
from django.test import TestCase

from ..factories import mkproject
from ..models import (
    DevToolsTicket,
    Project,
    Run,
    RunnerToken,
)


class ReasoningBankModeTest(TestCase):
    """Per-project ReasoningBank gating (safe-rollout slice):
      - effective_reasoningbank_mode() resolution (cloud passthrough; local forced off; default shadow)
      - claim stamping on Run + payload (next_job AND next_job_v2), incl. local→off
      - set_reasoningbank_mode endpoint: owner-auth, validation, single audit row only on a real change

    Mirrors IntelligenceLevelTest conventions (claim via Bearer token, settings via session login)."""

    def setUp(self):
        from ..models import ProjectSettingChange  # local import: keep top-of-file untouched

        self._ProjectSettingChange = ProjectSettingChange
        self.user = User.objects.create_user('rb_user', 'rb@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.token = RunnerToken.objects.create(project=self.project).token

    def _make_ticket(self, tid):
        DevToolsTicket.objects.create(
            id=tid,
            agent='a',
            type='feature',
            status='queued',
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
        )

    # ── effective_reasoningbank_mode() ────────────────────────────────────────
    def test_default_field_value_is_shadow(self):
        # A freshly-merged ReasoningBank observes before it ever changes a PR.
        self.assertEqual(self.project.reasoningbank_mode, 'shadow')

    def test_effective_cloud_passes_field_through(self):
        # execution_mode defaults to 'cloud'; effective == the field for all three values.
        for mode in ('off', 'shadow', 'on'):
            self.project.reasoningbank_mode = mode
            self.project.save(update_fields=['reasoningbank_mode'])
            self.assertEqual(self.project.effective_reasoningbank_mode(), mode)

    def test_effective_local_forces_off_regardless_of_field(self):
        # Local-execution project: lessons persist to the CLOUD backend; data-residency
        # unresolved → FORCED off even when the field says shadow/on.
        self.project.execution_mode = Project.ExecutionMode.LOCAL
        for mode in ('off', 'shadow', 'on'):
            self.project.reasoningbank_mode = mode
            self.project.save(update_fields=['execution_mode', 'reasoningbank_mode'])
            self.assertEqual(self.project.effective_reasoningbank_mode(), 'off')

    # ── claim stamping (next_job + next_job_v2) ───────────────────────────────
    def _claim(self, path, tid):
        self._make_ticket(tid)
        return self.client.get(path, HTTP_AUTHORIZATION=f'Bearer {self.token}')

    def test_v1_claim_stamps_and_returns_effective_mode(self):
        self.project.reasoningbank_mode = 'on'
        self.project.save(update_fields=['reasoningbank_mode'])
        resp = self._claim('/api/devtools/runner/next-job/', 'GE-RB1')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['reasoningbank_mode'], 'on')
        run = Run.objects.get(id=resp.json()['run_id'])
        self.assertEqual(run.reasoningbank_mode, 'on')

    def test_v2_claim_stamps_and_returns_effective_mode(self):
        # The production runner defaults to next-job-v2 — it must stamp+return too.
        self.project.reasoningbank_mode = 'shadow'
        self.project.save(update_fields=['reasoningbank_mode'])
        resp = self._claim('/api/devtools/runner/next-job-v2/', 'GE-RB2')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['reasoningbank_mode'], 'shadow')
        run = Run.objects.get(id=resp.json()['run_id'])
        self.assertEqual(run.reasoningbank_mode, 'shadow')

    def test_v1_local_project_claim_stamps_off(self):
        # Local project with field=on must be stamped EFFECTIVE off (the gate is at claim).
        self.project.execution_mode = Project.ExecutionMode.LOCAL
        self.project.reasoningbank_mode = 'on'
        self.project.save(update_fields=['execution_mode', 'reasoningbank_mode'])
        resp = self._claim('/api/devtools/runner/next-job/', 'GE-RB3')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['reasoningbank_mode'], 'off')
        run = Run.objects.get(id=resp.json()['run_id'])
        self.assertEqual(run.reasoningbank_mode, 'off')

    def test_v2_local_project_claim_stamps_off(self):
        self.project.execution_mode = Project.ExecutionMode.LOCAL
        self.project.reasoningbank_mode = 'shadow'
        self.project.save(update_fields=['execution_mode', 'reasoningbank_mode'])
        resp = self._claim('/api/devtools/runner/next-job-v2/', 'GE-RB4')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['reasoningbank_mode'], 'off')
        run = Run.objects.get(id=resp.json()['run_id'])
        self.assertEqual(run.reasoningbank_mode, 'off')

    def test_run_default_snapshot_is_off(self):
        # A Run created without a stamp (older payloads / direct create) defaults safe.
        run = Run.objects.create(owner=self.user, project=self.project, status=Run.Status.QUEUED)
        self.assertEqual(run.reasoningbank_mode, 'off')

    # ── set_reasoningbank_mode endpoint ───────────────────────────────────────
    URL = '/api/devtools/projects/{}/reasoningbank-mode/'

    def _patch_mode(self, project_id, mode):
        return self.client.patch(
            self.URL.format(project_id),
            data=_json.dumps({'mode': mode}),
            content_type='application/json',
        )

    def test_set_mode_requires_owner_auth_anonymous_rejected(self):
        # No session → ninja's default auth must reject (not silently mutate).
        resp = self._patch_mode(self.project.id, 'on')
        self.assertIn(resp.status_code, (401, 403), resp.content)
        self.project.refresh_from_db()
        self.assertEqual(self.project.reasoningbank_mode, 'shadow')  # unchanged
        self.assertEqual(self._ProjectSettingChange.objects.count(), 0)

    def test_set_mode_valid_change_updates_and_writes_one_audit_row(self):
        self.client.force_login(self.user)
        resp = self._patch_mode(self.project.id, 'on')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['reasoningbank_mode'], 'on')
        self.project.refresh_from_db()
        self.assertEqual(self.project.reasoningbank_mode, 'on')
        rows = self._ProjectSettingChange.objects.filter(project=self.project)
        self.assertEqual(rows.count(), 1)
        row = rows.get()
        self.assertEqual(row.field, 'reasoningbank_mode')
        self.assertEqual(row.old_value, 'shadow')  # default → on
        self.assertEqual(row.new_value, 'on')
        self.assertEqual(row.changed_by, self.user)

    def test_set_mode_no_op_when_value_unchanged_writes_no_row(self):
        # Default is 'shadow'; PATCHing 'shadow' is a no-op → NO audit row, NO needless save.
        self.client.force_login(self.user)
        resp = self._patch_mode(self.project.id, 'shadow')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['reasoningbank_mode'], 'shadow')
        self.assertEqual(self._ProjectSettingChange.objects.count(), 0)

    def test_set_mode_invalid_value_rejected_no_mutation_no_audit(self):
        self.client.force_login(self.user)
        resp = self._patch_mode(self.project.id, 'bogus')
        self.assertIn(resp.status_code, (400, 422), resp.content)
        self.project.refresh_from_db()
        self.assertEqual(self.project.reasoningbank_mode, 'shadow')  # unchanged
        self.assertEqual(self._ProjectSettingChange.objects.count(), 0)

    def test_set_mode_empty_string_rejected(self):
        # Empty string is not a valid choice → must be rejected, not coerced.
        self.client.force_login(self.user)
        resp = self._patch_mode(self.project.id, '')
        self.assertIn(resp.status_code, (400, 422), resp.content)
        self.project.refresh_from_db()
        self.assertEqual(self.project.reasoningbank_mode, 'shadow')

    def test_set_mode_second_change_appends_second_audit_row(self):
        # Each real change appends exactly one row; old_value tracks the prior state.
        self.client.force_login(self.user)
        self._patch_mode(self.project.id, 'on')
        self._patch_mode(self.project.id, 'off')
        rows = list(
            self._ProjectSettingChange.objects.filter(project=self.project).order_by(
                'created_at', 'id'
            )
        )
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[0].old_value, rows[0].new_value), ('shadow', 'on'))
        self.assertEqual((rows[1].old_value, rows[1].new_value), ('on', 'off'))

    def test_non_owner_cannot_change_another_projects_mode(self):
        # get_project_or_404 filters by owner → a stranger gets 404, no mutation, no audit.
        other = User.objects.create_user('rb_intruder', 'x@test.com', 'pw')
        self.client.force_login(other)
        resp = self._patch_mode(self.project.id, 'on')
        self.assertEqual(resp.status_code, 404, resp.content)
        self.project.refresh_from_db()
        self.assertEqual(self.project.reasoningbank_mode, 'shadow')  # untouched
        self.assertEqual(self._ProjectSettingChange.objects.count(), 0)

    def test_project_out_carries_reasoningbank_mode(self):
        self.client.force_login(self.user)
        self.project.reasoningbank_mode = 'on'
        self.project.save(update_fields=['reasoningbank_mode'])
        resp = self.client.get(f'/api/devtools/projects/{self.project.id}/')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['reasoningbank_mode'], 'on')
