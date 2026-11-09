import json as _json

from django.contrib.auth.models import User
from django.test import TestCase, tag

from ..factories import mkproject
from ..models import (
    DevToolsTicket,
    Run,
    RunJob,
    RunnerToken,
    RunSession,
)


@tag('desktop')
class ClaimRecallTagFieldsTest(TestCase):
    """NextJobOut.stream_name + NextJobOut.domain_tag (plan §2.5).

    PR 1 shipped the runner's recall-tag successor with stream_slug='' because the claim
    payload carried nothing stream-shaped — base_branch is `runner/stream-<id>`, an id, and
    TicketRow.stream_id is an id too. These two fields are what make that plumbing live.
    Additive/defaulted, so NO CONTRACT_VERSION bump (the ticket_titles precedent).
    """

    def setUp(self):
        self.user = User.objects.create_user('cr_user', 'cr@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.token = RunnerToken.objects.create(project=self.project).token

    def _stream(self, name):
        return RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name=name,
            auto_close=False,
            status=RunSession.Status.ACTIVE,
            merge_state=RunSession.MergeState.IDLE,
        )

    def _make_ticket(self, tid, stream=None, domain_tag=''):
        return DevToolsTicket.objects.create(
            id=tid,
            type='feature',
            status='queued',
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            domain_tag=domain_tag,
            owner=self.user,
            project=self.project,
            stream=stream,
        )

    def _claim(self, path):
        return self.client.get(path, HTTP_AUTHORIZATION=f'Bearer {self.token}')

    def test_v2_claim_carries_the_streams_name(self):
        stream = self._stream('Checkout redesign')
        self._make_ticket(f'S{stream.id}-001', stream=stream)
        resp = self._claim('/api/devtools/runner/next-job-v2/')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['stream_name'], 'Checkout redesign')

    def test_general_lane_claim_has_blank_stream_name(self):
        self._make_ticket(f'G{self.project.id}-001')
        resp = self._claim('/api/devtools/runner/next-job-v2/')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['stream_name'], '')

    def test_v1_claim_carries_stream_name_for_a_single_lane_batch(self):
        stream = self._stream('Billing')
        self._make_ticket(f'S{stream.id}-001', stream=stream)
        self._make_ticket(f'S{stream.id}-002', stream=stream)
        resp = self._claim('/api/devtools/runner/next-job/')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['stream_name'], 'Billing')

    def test_v1_mixed_lane_batch_reports_no_stream_name(self):
        """v1 drains every queued ticket regardless of lane. A name true for only part of
        the batch would make the runner tag another lane's lessons — emit '' instead."""
        stream = self._stream('Billing')
        self._make_ticket(f'S{stream.id}-001', stream=stream)
        self._make_ticket(f'G{self.project.id}-001')
        resp = self._claim('/api/devtools/runner/next-job/')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(len(resp.json()['ticket_ids']), 2)
        self.assertEqual(resp.json()['stream_name'], '')

    def test_claim_carries_a_previously_stamped_domain_tag(self):
        stream = self._stream('Billing')
        self._make_ticket(f'S{stream.id}-001', stream=stream, domain_tag='backend')
        resp = self._claim('/api/devtools/runner/next-job-v2/')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['domain_tag'], 'backend')

    def test_untagged_ticket_claims_with_blank_domain_tag(self):
        self._make_ticket(f'G{self.project.id}-001')
        resp = self._claim('/api/devtools/runner/next-job-v2/')
        self.assertEqual(resp.json()['domain_tag'], '')

    def test_the_new_fields_do_not_bump_the_contract_version(self):
        from ..api import CONTRACT_VERSION

        self._make_ticket(f'G{self.project.id}-001')
        resp = self._claim('/api/devtools/runner/next-job-v2/')
        self.assertEqual(resp.json()['contract_version'], CONTRACT_VERSION)


@tag('desktop')
class ClaimAuditBodyTest(TestCase):
    """NextJobOut.audit_body — the control plane's own PR description reaching the runner.

    CHROME_EXTENSION_ARCHITECTURE §3.3 ships v1 with no automated verification, so the
    extension arc's composed body IS the audit. Before this field it stopped at the build
    row: the runner composed the GitHub body from ticket ids alone. Additive/defaulted —
    an ordinary ticket must still claim with '' (byte-identical PR bodies everywhere else).
    """

    def setUp(self):
        self.user = User.objects.create_user('ab_user', 'ab@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.token = RunnerToken.objects.create(project=self.project).token

    def _stream(self, name='Ext'):
        return RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name=name,
            auto_close=False,
            status=RunSession.Status.ACTIVE,
            merge_state=RunSession.MergeState.IDLE,
        )

    def _ticket(self, tid, stream=None):
        return DevToolsTicket.objects.create(
            id=tid,
            type='feature',
            status='queued',
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
            stream=stream,
        )

    def _build(self, stream, body):
        from ..models import ExtensionBuild

        return ExtensionBuild.objects.create(
            project=self.project,
            build_id=f'bld_{stream.id}',
            idempotency_key=f'idem_{stream.id}',
            origin='https://shop.example',
            stream=stream,
            packet={},
            pr_body=body,
        )

    def _claim(self, path='/api/devtools/runner/next-job-v2/'):
        return self.client.get(path, HTTP_AUTHORIZATION=f'Bearer {self.token}')

    def test_extension_originated_claim_carries_the_audit_body(self):
        stream = self._stream()
        self._build(stream, 'Marked up in the browser on **https://shop.example/pricing**')
        self._ticket(f'S{stream.id}-001', stream=stream)
        resp = self._claim()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertIn('shop.example/pricing', resp.json()['audit_body'])

    def test_ordinary_ticket_claims_with_no_audit_body(self):
        # The regression that matters: every non-extension PR body must be unchanged.
        self._ticket(f'G{self.project.id}-001')
        resp = self._claim()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['audit_body'], '')

    def test_a_stream_with_no_extension_build_claims_blank(self):
        stream = self._stream('Hand-made lane')
        self._ticket(f'S{stream.id}-001', stream=stream)
        self.assertEqual(self._claim().json()['audit_body'], '')

    def test_v1_mixed_lane_batch_attaches_no_audit_body(self):
        """v1 drains every queued ticket regardless of lane. One build's audit text
        describing another lane's diff is worse than no text at all."""
        stream = self._stream()
        self._build(stream, 'audit surface')
        self._ticket(f'S{stream.id}-001', stream=stream)
        self._ticket(f'G{self.project.id}-001')
        resp = self._claim('/api/devtools/runner/next-job/')
        self.assertEqual(len(resp.json()['ticket_ids']), 2)
        self.assertEqual(resp.json()['audit_body'], '')

    def test_audit_body_does_not_bump_the_contract_version(self):
        from ..api import CONTRACT_VERSION

        self._ticket(f'G{self.project.id}-001')
        self.assertEqual(self._claim().json()['contract_version'], CONTRACT_VERSION)


class CompleteJobDomainTagTest(TestCase):
    """complete_job accepts + persists the runner-computed domain_tag (§2.3).

    The control plane never computes it — the runner buckets the run's touched paths and
    reports the result. Additive/defaulted, so an old runner that omits the field must
    leave whatever tag the ticket already carries alone rather than blanking it.
    """

    def setUp(self):
        self.user = User.objects.create_user('cj_user', 'cj@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.token = RunnerToken.objects.create(project=self.project).token

    def _job(self, domain_tag=''):
        ticket = DevToolsTicket.objects.create(
            id=f'G{self.project.id}-{RunJob.objects.count() + 1:03d}',
            type='feature',
            status='in_progress',
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            domain_tag=domain_tag,
            owner=self.user,
            project=self.project,
        )
        run = Run.objects.create(owner=self.user, project=self.project, status=Run.Status.RUNNING)
        return ticket, RunJob.objects.create(
            run=run,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.RUNNING,
        )

    def _complete(self, job, **payload):
        body = {'status': 'done'}
        body.update(payload)
        return self.client.post(
            f'/api/devtools/runner/jobs/{job.id}/complete/',
            data=body,
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )

    def test_domain_tag_is_stamped_on_the_ticket(self):
        ticket, job = self._job()
        self.assertEqual(self._complete(job, domain_tag='frontend').status_code, 200)
        ticket.refresh_from_db()
        self.assertEqual(ticket.domain_tag, 'frontend')
        self.assertEqual(ticket.status, 'done')

    def test_mixed_is_just_another_value(self):
        ticket, job = self._job()
        self._complete(job, domain_tag='mixed')
        ticket.refresh_from_db()
        self.assertEqual(ticket.domain_tag, 'mixed')

    def test_a_failed_run_still_stamps_the_tag(self):
        # The run touched files either way; the tag describes the work, not the outcome.
        ticket, job = self._job()
        self.assertEqual(self._complete(job, status='failed', domain_tag='runner').status_code, 200)
        ticket.refresh_from_db()
        self.assertEqual(ticket.domain_tag, 'runner')
        self.assertEqual(ticket.status, 'blocked')

    def test_an_old_runner_omitting_the_field_never_blanks_an_existing_tag(self):
        ticket, job = self._job(domain_tag='backend')
        self.assertEqual(self._complete(job).status_code, 200)
        ticket.refresh_from_db()
        self.assertEqual(ticket.domain_tag, 'backend')

    def test_an_overlong_tag_is_truncated_to_the_column_width(self):
        ticket, job = self._job()
        self._complete(job, domain_tag='x' * 80)
        ticket.refresh_from_db()
        self.assertEqual(len(ticket.domain_tag), 30)

    def test_the_tag_reaches_the_board_row(self):
        from ..api import _ticket_to_row

        ticket, job = self._job()
        self._complete(job, domain_tag='desktop')
        ticket.refresh_from_db()
        row = _ticket_to_row(ticket)
        self.assertEqual(row.domain_tag, 'desktop')
        # §2.1: the SPA sorts by created_at instead of parsing ids, so it must be emitted.
        self.assertTrue(row.created_at)


class IntelligenceLevelTest(TestCase):
    """Per-project intelligence_level: settings PATCH/GET + claim snapshot (PR 1)."""

    def setUp(self):
        self.user = User.objects.create_user('il_user', 'il@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.token = RunnerToken.objects.create(project=self.project).token

    def test_default_is_low(self):
        self.assertEqual(self.project.intelligence_level, 'low')

    def test_patch_sets_intelligence_level(self):
        self.client.force_login(self.user)
        resp = self.client.patch(
            f'/api/devtools/projects/{self.project.id}/',
            data=_json.dumps({'intelligence_level': 'medium'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.project.refresh_from_db()
        self.assertEqual(self.project.intelligence_level, 'medium')

    def test_patch_rejects_bad_value(self):
        self.client.force_login(self.user)
        resp = self.client.patch(
            f'/api/devtools/projects/{self.project.id}/',
            data=_json.dumps({'intelligence_level': 'bogus'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 400, resp.content)
        self.project.refresh_from_db()
        self.assertEqual(self.project.intelligence_level, 'low')

    def test_get_project_returns_intelligence_level(self):
        self.client.force_login(self.user)
        self.project.intelligence_level = 'medium'
        self.project.save()
        resp = self.client.get(f'/api/devtools/projects/{self.project.id}/')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['intelligence_level'], 'medium')

    def test_claim_stamps_and_returns_level(self):
        self.project.intelligence_level = 'high'
        self.project.save()
        DevToolsTicket.objects.create(
            id='GE-001',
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
        resp = self.client.get(
            '/api/devtools/runner/next-job/',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['intelligence_level'], 'high')
        run = Run.objects.get(id=resp.json()['run_id'])
        self.assertEqual(run.intelligence_level, 'high')

    def test_claim_v2_stamps_and_returns_level(self):
        # The production runner defaults to next-job-v2, so it must stamp+return too.
        self.project.intelligence_level = 'medium'
        self.project.save()
        DevToolsTicket.objects.create(
            id='GE-002',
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
        resp = self.client.get(
            '/api/devtools/runner/next-job-v2/',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['intelligence_level'], 'medium')
        run = Run.objects.get(id=resp.json()['run_id'])
        self.assertEqual(run.intelligence_level, 'medium')
