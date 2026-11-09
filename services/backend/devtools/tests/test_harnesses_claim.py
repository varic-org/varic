"""Assignment and the claim-time resolved snapshot: PATCH /projects/ sets, rejects
and clears the harness FK, and next-job v1/v2 hand the runner a resolved bundle —
with a dedicated session lane's harness outranking the project's (the R11 shape).

Split out of the app-level `devtools/tests.py` (2026-08-22).
"""

import json as _json

from django.test import TestCase

from ..harness.harnesses import HarnessMixin
from ..models import DevToolsHarness, DevToolsTicket, Run, RunSession


class HarnessClaimTest(HarnessMixin, TestCase):
    """Project assignment + the claim-time resolved snapshot (NextJobOut.harness +
    Run.harness_config)."""

    def _make_ticket(self, tid):
        return DevToolsTicket.objects.create(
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

    def _lane(self, ticket, harness=None):
        """A workflow-style dedicated session lane (what LaunchRunExec creates)."""

        session = RunSession.objects.create(
            owner=self.user,
            project=self.project,
            status=RunSession.Status.ACTIVE,
            auto_close=True,
            base_branch='codeagent/x',
            harness=harness,
        )
        ticket.stream = session
        ticket.save(update_fields=['stream'])
        return session

    def test_patch_project_sets_harness(self):
        resp = self.client.patch(
            f'/api/devtools/projects/{self.project.id}/',
            data=_json.dumps({'harness_id': 'gemini'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(body['harness_id'], 'gemini')
        self.assertEqual(body['harness_name'], 'Gemini')
        self.project.refresh_from_db()
        self.assertEqual(self.project.harness_id, 'gemini')

    def test_patch_project_rejects_unknown_harness(self):
        resp = self.client.patch(
            f'/api/devtools/projects/{self.project.id}/',
            data=_json.dumps({'harness_id': 'nope'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 400, resp.content)

    def test_claim_v1_returns_harness_fallback_fast(self):
        # No harness FK + intelligence_level 'low' -> resolved builtin 'claude'.
        self._make_ticket('GE-H01')
        resp = self.client.get(
            '/api/devtools/runner/next-job/', HTTP_AUTHORIZATION=f'Bearer {self.token}'
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(body['harness']['name'], 'Claude')
        self.assertEqual(body['harness']['worker_model'], 'claude-sonnet-4-6')
        self.assertEqual(body['intelligence_level'], 'low')  # legacy field untouched
        run = Run.objects.get(id=body['run_id'])
        self.assertEqual(run.harness_config, body['harness'])

    def test_claim_v2_returns_assigned_harness(self):
        self.project.harness = DevToolsHarness.objects.get(id='gemini')
        self.project.save()
        self._make_ticket('GE-H02')
        resp = self.client.get(
            '/api/devtools/runner/next-job-v2/', HTTP_AUTHORIZATION=f'Bearer {self.token}'
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        # 0086 fixed the live bug this test used to DOCUMENT: the gemini row
        # carried claude placeholder ids, and cloud ships columns raw — so a
        # gemini project was handed Claude models at claim. The row now names
        # Gemini's own models; efforts are NULL (no reasoning_levels ladder).
        self.assertEqual(
            body['harness'],
            {
                'name': 'Gemini',
                'worker_model': 'gemini-3.6-flash',
                'review_model': 'gemini-3.1-pro-preview',
                'worker_effort': None,
                'review_effort': None,
                'premap_enabled': True,
                'arch_review_enabled': True,
                'agent_models': {
                    'sherlock': 'gemini-3.6-flash',
                    'bughunter': 'gemini-3.6-flash',
                    'architect': 'gemini-3.1-pro-preview',
                    'auditor': 'gemini-3.6-flash',
                },
            },
        )
        self.assertIn('intelligence_level', body)  # legacy field untouched
        run = Run.objects.get(id=body['run_id'])
        self.assertEqual(run.harness_config, body['harness'])

    def test_claim_v2_session_harness_overrides_project(self):
        # Same precedence shape as session.delivery_mode over project.delivery_mode
        # (R11): the launch_run node's session harness wins over the project FK.
        self.project.harness = DevToolsHarness.objects.get(id='gemini')
        self.project.save()
        self._lane(self._make_ticket('GE-H03'), harness=DevToolsHarness.objects.get(id='claude'))
        resp = self.client.get(
            '/api/devtools/runner/next-job-v2/', HTTP_AUTHORIZATION=f'Bearer {self.token}'
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(body['harness']['name'], 'Claude')
        self.assertEqual(body['harness']['worker_model'], 'claude-sonnet-4-6')
        run = Run.objects.get(id=body['run_id'])
        self.assertEqual(run.harness_config, body['harness'])

    def test_claim_v2_null_session_harness_falls_back_to_project(self):
        self.project.harness = DevToolsHarness.objects.get(id='gemini')
        self.project.save()
        session = self._lane(self._make_ticket('GE-H04'))  # harness=None ⇒ inherit
        self.assertIsNone(session.harness_id)
        resp = self.client.get(
            '/api/devtools/runner/next-job-v2/', HTTP_AUTHORIZATION=f'Bearer {self.token}'
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['harness']['name'], 'Gemini')

    def test_patch_project_empty_harness_id_clears(self):
        # '' = explicit unassign (back to the intelligence_level tier fallback) — the
        # desktop orchestrator proxies harness_id straight through (exclude_none), and
        # its local store treats '' as clear, so the cloud backend must accept it too.
        self.project.harness = DevToolsHarness.objects.get(id='gemini')
        self.project.save()
        resp = self.client.patch(
            f'/api/devtools/projects/{self.project.id}/',
            data=_json.dumps({'harness_id': ''}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertIsNone(body['harness_id'])
        self.assertIsNone(body['harness_name'])
        self.project.refresh_from_db()
        self.assertIsNone(self.project.harness_id)
