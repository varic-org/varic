"""A local-execution project's OWN runner delivers its extension builds.

The delivery needed no new channel, and this file pins that as behavior rather than a
reading of the code: the envelope ticket is a plain queued DevToolsTicket, both claim
endpoints filter only project + status='queued' (NO execution-mode filter — a filter
someone adds "for safety" is exactly what this suite goes red on), and the runner's
ordinary completion settles the per-mark ledger the same way a cloud run's does.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_local_delivery
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.test import override_settings

from devtools.factories import _PRIMARY_KEY, give_github
from devtools.models import ExtensionVerdict, Project, RunnerToken
from devtools.tests.test_extension_arc import ArcTestCase, entry, packet

V1_PATH = '/api/devtools/runner/next-job/'
V2_PATH = '/api/devtools/runner/next-job-v2/'


@override_settings(CREDENTIAL_RUN_GATE_ENFORCED=False)
class LocalDeliveryTests(ArcTestCase):
    def setUp(self):
        super().setUp()
        Project.objects.filter(pk=self.project.pk).update(
            execution_mode=Project.ExecutionMode.LOCAL
        )
        self.project.refresh_from_db()
        self.token = RunnerToken.objects.create(project=self.project).token

    def _claim(self, path=V1_PATH):
        return self.client.get(path, HTTP_AUTHORIZATION=f'Bearer {self.token}')

    def _queued_build(self):
        build = self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))
        return build, self.envelope_of(build)

    def test_the_envelope_is_claimable_and_completion_settles_the_ledger(self):
        build, envelope = self._queued_build()
        resp = self._claim()
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertIn(envelope.id, body['ticket_ids'])
        self.assertEqual(body['execution_mode'], 'local')

        done = self.client.post(
            f'/api/devtools/runner/jobs/{body["job_id"]}/complete/',
            data={
                'status': 'done',
                'mark_results': [{'key': 'e_1', 'outcome': 'placed', 'sha': 'abc123'}],
            },
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(done.status_code, 200, done.content)
        row = ExtensionVerdict.objects.get(build=build, entry_id='e_1')
        self.assertEqual(row.decision, ExtensionVerdict.Decision.PLACED)
        self.assertEqual(row.commit_sha, 'abc123')

    def test_next_job_v2_claims_it_too(self):
        _build, envelope = self._queued_build()
        resp = self._claim(V2_PATH)
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertIn(envelope.id, resp.json()['ticket_ids'])


@override_settings(CREDENTIAL_RUN_GATE_ENFORCED=True, CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class GateOnLocalDeliveryTests(ArcTestCase):
    """The prod-shaped proof: CREDENTIAL_RUN_GATE_ENFORCED=True (as prod runs it) and
    a REAL encrypted GitHub credential — no model key anywhere. Every gate-OFF test
    above would stay green with the claim gate refusing local twins; this one goes
    red the moment the local widening regresses."""

    def setUp(self):
        super().setUp()
        Project.objects.filter(pk=self.project.pk).update(
            execution_mode=Project.ExecutionMode.LOCAL
        )
        self.project.refresh_from_db()
        give_github(self.project, 'ghp_bridge')
        self.token = RunnerToken.objects.create(project=self.project).token

    def test_gate_on_envelope_claims_and_settles(self):
        build = self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))
        envelope = self.envelope_of(build)
        resp = self.client.get(V1_PATH, HTTP_AUTHORIZATION=f'Bearer {self.token}')
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertIn(envelope.id, body['ticket_ids'])
        self.assertEqual(body['execution_mode'], 'local')

        done = self.client.post(
            f'/api/devtools/runner/jobs/{body["job_id"]}/complete/',
            data={
                'status': 'done',
                'mark_results': [{'key': 'e_1', 'outcome': 'placed', 'sha': 'def456'}],
            },
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(done.status_code, 200, done.content)
        row = ExtensionVerdict.objects.get(build=build, entry_id='e_1')
        self.assertEqual(row.decision, ExtensionVerdict.Decision.PLACED)
