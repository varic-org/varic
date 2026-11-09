from django.contrib.auth.models import User
from django.test import TestCase

from ..factories import mkproject, workspace_for
from ..models import (
    DevToolsTicket,
    ProjectRulebook,
    Run,
    RunnerToken,
)


class RulebookClaimSnapshotTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('rc_u', 'rc@t.com', 'pw')
        workspace_for(self.user)
        self.project = mkproject(name='P', github_repo='o/r', owner=self.user)
        self.token = RunnerToken.objects.create(project=self.project).token
        DevToolsTicket.objects.create(
            id='RB-001',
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

    def test_claim_snapshots_none_when_no_rulebook(self):
        resp = self.client.get(
            '/api/devtools/runner/next-job-v2/',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        run = Run.objects.get(id=resp.json()['run_id'])
        self.assertEqual(run.rulebook_state_at_claim, 'none')
        self.assertEqual(run.rulebook_export_hash, '')
        self.assertEqual(run.rulebook_scan_commit, '')

    def test_claim_snapshots_ready_rulebook(self):
        rb = ProjectRulebook.objects.create(  # noqa: F841
            project=self.project,
            scan_state='ready',
            last_scan_commit='abc123',
            export_hash='deadbeef',
        )
        resp = self.client.get(
            '/api/devtools/runner/next-job-v2/',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        run = Run.objects.get(id=resp.json()['run_id'])
        self.assertEqual(run.rulebook_state_at_claim, 'ready')
        self.assertEqual(run.rulebook_export_hash, 'deadbeef')
        self.assertEqual(run.rulebook_scan_commit, 'abc123')


class RunnerRulebookEndpointTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('re_u', 're@t.com', 'pw')
        workspace_for(self.user)
        self.project = mkproject(name='P', github_repo='o/r', owner=self.user)
        self.token = RunnerToken.objects.create(project=self.project).token

    def test_no_rulebook_returns_empty(self):
        resp = self.client.get(
            '/api/devtools/runner/rulebook/',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(body['export'], '')
        self.assertEqual(body['scan_state'], 'none')

    def test_returns_rendered_export(self):
        rb = ProjectRulebook.objects.create(  # noqa: F841
            project=self.project,
            scan_state='ready',
            system_md='## tests\n\n### dir\n\ntests/ at root',
        )
        resp = self.client.get(
            '/api/devtools/runner/rulebook/',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertIn('tests/ at root', body['export'])
        self.assertTrue(body['export_hash'])
        self.assertEqual(body['scan_state'], 'ready')
