"""M2 rulebook scan — the RUNNER-FACING CLAIM: who may claim, what the claim carries,
and what happens when a claim is abandoned.

Cross-project isolation on next-scan/scan-result, the reclaim_stale_scans Celery task
(expired lease -> pending, exhausted attempts -> failed, live lease untouched), and the
per-persona agent_models pin the claim must deliver so the runner's auditor slot has a
producer. The rendered document those scans write lives in test_rulebook_scan_render.py
and test_rulebook_scan_layers.py.
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase, TransactionTestCase, tag
from django.utils import timezone

from ..factories import give_anthropic, give_github, mkproject
from ..models import ProjectCredential, ProjectRulebook, RunnerToken


def _make_creds_valid(project):
    """Give a project valid (set + validated) credentials so _credentials_valid() is True."""
    give_github(project, 'ghp_test', validated=True)
    give_anthropic(project, 'sk-ant-test', validated=True)
    return ProjectCredential.objects.get_or_create(project=project)[0]


@tag('desktop')
class CrossProjectIsolationTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('iso_u', 'iso@t.com', 'pw')
        self.pa = mkproject(name='A', github_repo='o/a', owner=self.user)
        self.pb = mkproject(name='B', github_repo='o/b', owner=self.user)
        _make_creds_valid(self.pa)
        _make_creds_valid(self.pb)
        self.rb_b = ProjectRulebook.objects.create(
            project=self.pb, scan_state='scanning', scan_id='bbb'
        )
        ProjectRulebook.objects.create(project=self.pa, scan_state='pending')
        self.token_a = RunnerToken.objects.create(project=self.pa).token

    def test_token_a_claims_only_its_own_project(self):
        resp = self.client.get(
            '/api/devtools/runner/next-scan/', HTTP_AUTHORIZATION=f'Bearer {self.token_a}'
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['project_id'], self.pa.id)
        # project B untouched
        self.rb_b.refresh_from_db()
        self.assertEqual(self.rb_b.scan_id, 'bbb')

    def test_token_a_cannot_post_result_for_project_b(self):
        resp = self.client.post(
            '/api/devtools/runner/scan-result/',
            data={'scan_id': 'bbb', 'ok': True, 'system_md': '## api\n\n### k\n\nb'},
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token_a}',
        )
        # token A resolves to project A whose rulebook is pending (not scanning) → 409/404,
        # never a write to B.
        self.assertIn(resp.status_code, (404, 409))
        self.rb_b.refresh_from_db()
        self.assertEqual(self.rb_b.scan_state, 'scanning')


@tag('desktop')
class ReclaimStaleScansTest(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user('rc_u', 'rc@t.com', 'pw')
        self.project = mkproject(name='P', github_repo='o/r', owner=self.user)

    def test_expired_lease_reset_to_pending(self):
        from ..tasks import reclaim_stale_scans

        rb = ProjectRulebook.objects.create(
            project=self.project,
            scan_state='scanning',
            scan_id='x',
            scan_attempts=1,
            scan_lease_expires_at=timezone.now() - timedelta(minutes=1),
        )
        reclaim_stale_scans()
        rb.refresh_from_db()
        self.assertEqual(rb.scan_state, 'pending')
        self.assertIsNone(rb.scan_id)
        self.assertIsNone(rb.scan_lease_expires_at)

    def test_exhausted_attempts_marked_failed(self):
        from ..tasks import reclaim_stale_scans

        rb = ProjectRulebook.objects.create(
            project=self.project,
            scan_state='scanning',
            scan_id='x',
            scan_attempts=5,
            scan_lease_expires_at=timezone.now() - timedelta(minutes=1),
        )
        reclaim_stale_scans()
        rb.refresh_from_db()
        self.assertEqual(rb.scan_state, 'failed')

    def test_live_lease_not_reclaimed(self):
        from ..tasks import reclaim_stale_scans

        rb = ProjectRulebook.objects.create(
            project=self.project,
            scan_state='scanning',
            scan_id='x',
            scan_attempts=1,
            scan_lease_expires_at=timezone.now() + timedelta(minutes=10),
        )
        reclaim_stale_scans()
        rb.refresh_from_db()
        self.assertEqual(rb.scan_state, 'scanning')


@tag('desktop')
class NextScanAgentModelsTest(TestCase):
    """The scan claim must DELIVER the harness's per-persona pins: without
    agent_models on NextScanOut the runner's auditor-slot read has no producer
    and every cloud scan silently runs its SONNET fallback, no matter what the
    harness 'auditor' slot says."""

    def setUp(self):
        self.user = User.objects.create_user('am_u', 'am@t.com', 'pw')
        self.project = mkproject(name='AM', github_repo='o/am', owner=self.user)
        self.cred = _make_creds_valid(self.project)
        ProjectRulebook.objects.create(project=self.project, scan_state='pending')
        self.token = RunnerToken.objects.create(project=self.project).token

    def _claim(self):
        return self.client.get(
            '/api/devtools/runner/next-scan/', HTTP_AUTHORIZATION=f'Bearer {self.token}'
        )

    def test_claim_carries_the_harness_auditor_pin(self):
        from ..models import DevToolsHarness

        h = DevToolsHarness.objects.create(
            id='am-h1',
            name='H',
            owner=self.user,
            worker_model='claude-haiku-4-5-20251001',
            review_model='claude-sonnet-4-6',
            agent_models={'auditor': 'gpt-5.6-sol'},
        )
        # The auditor pin bills to OpenAI, so the widened credential gate needs
        # the OpenAI key present before the scan may be claimed.
        self.cred.extra_provider_keys = {'openai': 'sk-openai-test'}
        self.cred.save()
        self.project.harness = h
        self.project.save(update_fields=['harness'])
        resp = self._claim()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['agent_models'], {'auditor': 'gpt-5.6-sol'})

    def test_claim_without_pins_resolves_the_auditor_server_side(self):
        """CONTRACT CHANGED (scoped re-review C1): an empty auditor slot used to
        travel empty, making the runner's hardcoded SONNET fallback the real
        decision-maker — a GPT-only project's scan passed the widened gate and
        then ran Claude. The claim now ships the auditor RESOLVED to the scan
        role for the harness's own provider. On an Anthropic harness that is
        byte-identical to the old runner fallback, so nothing moves."""
        resp = self._claim()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['agent_models'].get('auditor'), 'claude-sonnet-4-6')

    def test_gpt_harness_unpinned_auditor_scans_on_gpt(self):
        """The case that motivated C1: GPT-only harness, auditor left on the UI
        default — the scan must resolve to that provider's scan model, never to
        a Claude id the project may hold no credential for."""
        from ..models import DevToolsHarness

        h = DevToolsHarness.objects.create(
            owner=self.user,
            name='gpt-crew',
            worker_model='gpt-5.6-luna',
            review_model='gpt-5.6-terra',
            agent_models={},
        )
        self.cred.extra_provider_keys = {'openai': 'sk-openai-test'}
        self.cred.save()
        self.project.harness = h
        self.project.save(update_fields=['harness'])
        resp = self._claim()
        self.assertEqual(resp.status_code, 200, resp.content)
        got = resp.json()['agent_models'].get('auditor')
        self.assertTrue(got and got.startswith('gpt-'), f'GPT harness scan resolved to {got}')


@tag('desktop')
class LocalProjectScanGateTest(TestCase):
    """The bridge/local scan lane is NAMED DEBT:
    the twin's checkout lives on the registrant's machine and its rulebook is
    deliberately disabled at registration — but the owner can toggle rulebook on
    from the web app, and the widened LOCAL credential gate (github-only) would
    then hand the bridge runner a scan nobody designed for this plane. next-scan
    must refuse LOCAL projects outright until that lane is designed."""

    def setUp(self):
        from ..models import Project

        self.user = User.objects.create_user('scan_local_u', 'sl@t.com', 'pw')
        self.project = mkproject(
            name='L',
            github_repo='o/l',
            owner=self.user,
            execution_mode=Project.ExecutionMode.LOCAL,
        )
        _make_creds_valid(self.project)
        ProjectRulebook.objects.create(project=self.project, scan_state='pending')
        self.token = RunnerToken.objects.create(project=self.project).token

    def test_local_project_scan_claim_is_refused(self):
        resp = self.client.get(
            '/api/devtools/runner/next-scan/', HTTP_AUTHORIZATION=f'Bearer {self.token}'
        )
        self.assertEqual(resp.status_code, 204)
        rb = ProjectRulebook.objects.get(project=self.project)
        self.assertEqual(rb.scan_state, 'pending')  # untouched — never leased
