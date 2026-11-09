"""The outer arc after EVIDENCE_THROUGH_PLAN (2026-08-27): no resolver, no bands, no
silent skips — every mark rides ONE evidence objective and a per-mark ledger.

What these tests pin, each a decision that would otherwise silently rot:

  * the QUEUE step writes one PENDING ledger row per mark BEFORE anything else — the
    birth of the ledger is what makes "silently dropped" structurally impossible;
  * the whole build ships as ONE envelope ticket (`EXT-<build_id>`), QUEUED on the
    build's stream, whose objective is the marks' raw evidence and the standing rules
    (one commit per mark, the `Varic-Mark` trailer, the could_not_place line);
  * NOTHING GATES A MARK. Region ink — the old class C, the one that used to fail — rides
    the envelope like everything else;
  * infrastructure failures RAISE (the workflow node goes red); outcome shortfalls are
    ledger states, never a red herring and never a green lie;
  * a re-entered build spends nothing: the claim is CAS, the envelope mint idempotent.

There is no model anywhere in this suite BECAUSE THERE IS NO MODEL IN THE ARC — the
coding agent that resolves the marks runs on the runner's clock, not here. The gate that
proves resolution works is EVIDENCE_THROUGH_PLAN §9's real-model replay, never this file.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_arc
"""

import os
from unittest import mock

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase

from devtools.extension import arc as extension_arc
from devtools.extension import ingest as extension_ingest
from devtools.extension import stream as extension_stream
from devtools.factories import give_github
from devtools.models import (
    DevToolsTicket,
    ExtensionBuild,
    ExtensionVerdict,
    Project,
    Workspace,
    WorkspaceMembership,
)

ORIGIN = 'https://app.customer.com'


def target(tid, **over):
    base = {
        'target_id': tid,
        'selectors': {'css': f'div.{tid}', 'css_stable': f'div.{tid}'},
        'identity': {'tag': 'button', 'attributes': {}},
        'text': {'own': f'Upgrade {tid}', 'full': f'Upgrade {tid}'},
        'geometry': {'rect': {'x': 1, 'y': 2, 'w': 30, 'h': 10}},
        'matched_rules': [],
        'crop_asset_id': f'a_{tid}',
    }
    base.update(over)
    return base


def packet(entries, targets, *, capabilities=('devtools_diff', 'recapture', 'region'), assets=None):
    return {
        'schema': {'envelope': 1, 'client': '0.3.2'},
        'v': 1,
        'capabilities': list(capabilities),
        'build_id': 'bld_01',
        'idempotency_key': 'bld_01',
        'site': {'origin': ORIGIN, 'branch': 'main'},
        'page': {'url': f'{ORIGIN}/pricing', 'path': '/pricing'},
        'assets': assets
        if assets is not None
        else [{'asset_id': f'a_{t}', 'role': 'crop'} for t in targets],
        'targets': {tid: target(tid) for tid in targets},
        'entries': entries,
    }


def entry(entry_id, target_ids, *, note='tighter', mode='pick', intent=None):
    return {
        'entry_id': entry_id,
        'mode': mode,
        'note': note,
        'targets': list(target_ids),
        'intent': intent
        or {
            'kind': 'style_diff',
            'declarations': [{'property': 'padding', 'before': '16px', 'value': '24px'}],
            'units': 'css-px',
        },
    }


class ArcTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='designer')
        self.workspace = Workspace.objects.create(name='w', slug='w', created_by=self.user)
        WorkspaceMembership.objects.create(
            workspace=self.workspace, user=self.user, status=WorkspaceMembership.Status.ACTIVE
        )
        self.project = Project.objects.create(
            harness_id='claude',
            owner=self.user,
            name='p',
            github_repo='octo/hello',
            workspace=self.workspace,
        )
        give_github(self.project, 'ghp_x')

    def build_row(self, body):
        """The build row as the INGEST would have written it, unqueued. Split out of
        `build_with` so a test can drive ONE step and read what it returned."""
        return ExtensionBuild.objects.create(
            project=self.project,
            created_by=self.user,
            build_id=body['build_id'],
            idempotency_key=body['idempotency_key'],
            origin=ORIGIN,
            page_url=body['page']['url'],
            page_path=body['page']['path'],
            packet=body,
            packet_bytes=len(str(body)),
            # THE INGEST'S OWN ROUTES, not a hand-written copy of them: for an entry whose
            # id is missing or not a string, what the ingest reports and what the packet
            # parser produces are two different names (`extension_ingest.entry_ref`), and
            # a fixture that writes the ids itself can never see it.
            routes=extension_ingest.split_routes(body),
        )

    def build_with(self, body):
        """Run the whole arc on `body`. No mocks: there is no resolver to fake."""
        build = self.build_row(body)
        extension_arc.run_build(build)
        build.refresh_from_db()
        return build

    def envelope_of(self, build):
        return DevToolsTicket.objects.get(id=f'EXT-{build.build_id}')


class QueueMintsTheLedgerTests(ArcTestCase):
    def _mixed_build(self):
        """One mark that was easy for the old resolver, one it always refused (ink)."""
        body = packet(
            [
                entry('e_1', ['t_1']),
                entry('e_2', ['t_2', 't_3'], mode='region', intent={'kind': 'ink'}),
            ],
            ['t_1', 't_2', 't_3'],
        )
        return self.build_with(body)

    def test_every_mark_gets_a_pending_ledger_row(self):
        build = self._mixed_build()
        rows = list(ExtensionVerdict.objects.filter(build=build).order_by('id'))
        self.assertEqual([r.entry_id for r in rows], ['e_1', 'e_2'])
        self.assertEqual(
            {r.decision for r in rows},
            {ExtensionVerdict.Decision.PENDING},
            'a mark was born in some state other than pending',
        )
        self.assertEqual({r.route_path for r in rows}, {'/pricing'})

    def test_the_whole_build_is_one_envelope_ticket(self):
        build = self._mixed_build()
        ticket = self.envelope_of(build)
        self.assertEqual(ticket.status, DevToolsTicket.Status.QUEUED)
        self.assertEqual(ticket.type, 'fix')
        self.assertEqual(ticket.stream_id, build.stream_id)
        self.assertEqual(build.stream.base_branch, f'runner/feat/pricing-s{build.stream_id}')
        self.assertFalse(build.stream.auto_close)
        # Every ledger row points at THE envelope — the id the completion payload names.
        rows = ExtensionVerdict.objects.filter(build=build)
        self.assertEqual({r.ticket_id for r in rows}, {ticket.id})

    def test_no_mark_is_gated_by_its_evidence(self):
        """The reported build: 4 marks, 3 'skips'. Ink — the old automatic class C —
        now rides the objective like everything else. There is no skip state left for a
        new mark to be born into."""
        build = self._mixed_build()
        ink = ExtensionVerdict.objects.get(build=build, entry_id='e_2')
        self.assertEqual(ink.decision, ExtensionVerdict.Decision.PENDING)
        self.assertEqual(ink.ticket_id, f'EXT-{build.build_id}')
        what = self.envelope_of(build).what_to_do
        self.assertIn('MARK 2 of 2', what)
        self.assertNotIn('Skipped', build.pr_body)
        self.assertNotIn('class C', build.pr_body)

    def test_the_objective_carries_evidence_and_rules_not_a_verdict(self):
        build = self._mixed_build()
        what = self.envelope_of(build).what_to_do
        self.assertIn('MARK 1 of 2', what)
        self.assertIn('Varic-Mark: e_1', what)
        self.assertIn('Varic-Mark: e_2', what)
        self.assertIn('ONE COMMIT PER MARK', what)
        self.assertIn('VARIC-MARK-RESULT:', what)
        # No WHERE verdict anywhere — the agent finds the code (§9's structural assert).
        self.assertNotIn('WHERE:', what)

    def test_the_build_finishes_done_with_every_mark_still_pending(self):
        """Outcome shortfalls are ledger states. A build whose run has not reported is a
        DONE build waiting on the runner — never a red herring, never a green lie."""
        build = self._mixed_build()
        self.assertEqual(build.status, ExtensionBuild.Status.DONE)
        self.assertEqual(build.failure_reason, '')
        self.assertIn('awaiting the run', build.pr_body)

    def test_requeue_spends_nothing(self):
        build = self._mixed_build()
        rows = ExtensionVerdict.objects.filter(build=build).count()
        tickets = DevToolsTicket.objects.count()
        # A second run_build finds the claim taken and does nothing.
        extension_arc.run_build(build)
        # A re-entered queue_step (a workflow resume) re-reads, re-mints nothing.
        extension_arc.queue_step(build)
        self.assertEqual(ExtensionVerdict.objects.filter(build=build).count(), rows)
        self.assertEqual(DevToolsTicket.objects.count(), tickets)


class InfraFailureTests(ArcTestCase):
    """§4's status semantics: an infrastructure failure RAISES so the workflow node goes
    red; the celery fallback catches it and finishes the build FAILED with the reason."""

    def test_queue_step_raises_when_the_envelope_cannot_be_minted(self):
        build = self.build_row(packet([entry('e_1', ['t_1'])], ['t_1']))
        extension_arc.claim(build)
        with mock.patch.object(
            extension_stream, 'mint_envelope', side_effect=RuntimeError('no workstream for you')
        ):
            with self.assertRaises(RuntimeError):
                extension_arc.queue_step(build)
        build.refresh_from_db()
        self.assertIn('could not queue', build.failure_reason)
        # The ledger rows were still written FIRST — the marks are recorded, retryable.
        self.assertEqual(ExtensionVerdict.objects.filter(build=build).count(), 1)

    def test_run_build_turns_the_raise_into_a_failed_build(self):
        build = self.build_row(packet([entry('e_1', ['t_1'])], ['t_1']))
        with mock.patch.object(
            extension_stream, 'mint_envelope', side_effect=RuntimeError('no workstream for you')
        ):
            extension_arc.run_build(build)
        build.refresh_from_db()
        self.assertEqual(build.status, ExtensionBuild.Status.FAILED)
        self.assertIn('could not queue', build.failure_reason)
        self.assertIn('did not finish', build.pr_body)

    def test_a_mark_whose_payload_defeats_the_renderer_never_fails_the_build(self):
        """Per-mark oddities are never infrastructure. The block degrades, the build
        ships, and the mark's trailer key is still in the objective."""
        body = packet([entry('e_1', ['t_1'])], ['t_1'])
        build = self.build_row(body)
        from devtools.extension import objective as extension_objective

        with mock.patch.object(
            extension_objective, '_block', side_effect=RuntimeError('unrenderable mark')
        ):
            extension_arc.run_build(build)
        build.refresh_from_db()
        self.assertEqual(build.status, ExtensionBuild.Status.DONE)
        self.assertIn('Varic-Mark: e_1', self.envelope_of(build).what_to_do)


class ClaimTests(ArcTestCase):
    def test_the_claim_is_a_cas_so_a_second_run_is_refused(self):
        build = self.build_row(packet([entry('e_1', ['t_1'])], ['t_1']))
        self.assertTrue(extension_arc.claim(build))
        self.assertFalse(extension_arc.claim(build))


class ReportStepTests(ArcTestCase):
    def test_the_status_derives_from_the_recorded_reason(self):
        build = self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))
        self.assertEqual(build.status, ExtensionBuild.Status.DONE)
        build.failure_reason = 'something whole-build went wrong'
        build.save(update_fields=['failure_reason'])
        out = extension_arc.report_step(build)
        self.assertEqual(out['status'], ExtensionBuild.Status.FAILED)

    def test_the_audit_note_lands_on_the_envelope_ticket(self):
        build = self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))
        notes = self.envelope_of(build).notes
        self.assertIn('PULL REQUEST DESCRIPTION (Varic extension build)', notes)
        self.assertIn('mark(s)', notes)
