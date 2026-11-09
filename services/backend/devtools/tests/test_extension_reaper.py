"""The 24h extension TTL reaper: a Build nobody ran to completion fails LOUDLY.

Gap A of the local-execution un-gate (2026-08-29): an accepted build's envelope ticket
sits 'queued' waiting for the project's own varic-runner, and if that runner is off —
laptop closed, service dead — NOTHING noticed. The panel showed "pending" forever.
`reap_stale_extension_builds` is what notices. Its predicate is PENDING LEDGER ROWS on
a past-TTL build (settling them is the idempotency marker), over tickets still
'queued' OR parked 'ready' (the retry cap parks there); the queued→ready flip is a
CAS so a claim landing mid-sweep wins and keeps its marks; the reason copy is chosen
per (ever-claimed × execution-mode) so a cloud customer is never told to check
varic-runner and a lease-expired build is never called "unclaimed".

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_reaper
"""

import os
from datetime import timedelta
from unittest import mock

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.utils import timezone

from agentbuilder.models import NodeRun, WorkflowRun, WorkflowRunCallback
from devtools.models import DevToolsTicket, ExtensionBuild, ExtensionVerdict, Project, Run, RunJob
from devtools.tasks.extension import (
    EXTENSION_UNCLAIMED_TTL,
    REASON_CLOUD_ABANDONED,
    REASON_CLOUD_UNCLAIMED,
    REASON_LOCAL_ABANDONED,
    REASON_LOCAL_UNCLAIMED,
    _reap_one,
    reap_stale_extension_builds,
)
from devtools.tests.test_extension_arc import ArcTestCase, entry, packet


class ReaperTestCase(ArcTestCase):
    def _stale_build(self):
        build = self.build_with(
            packet([entry('e_1', ['t_1']), entry('e_2', ['t_2'])], ['t_1', 't_2'])
        )
        ExtensionBuild.objects.filter(pk=build.pk).update(
            created_at=timezone.now() - EXTENSION_UNCLAIMED_TTL - timedelta(minutes=1)
        )
        return build

    def _decisions(self, build):
        return {
            r.entry_id: (r.decision, r.outcome_reason)
            for r in ExtensionVerdict.objects.filter(build=build)
        }

    def _go_local(self):
        Project.objects.filter(pk=self.project.pk).update(
            execution_mode=Project.ExecutionMode.LOCAL
        )

    def _claim_once(self, ticket):
        """The trace an expired claim leaves behind: one RunJob row for the ticket."""
        run = Run.objects.create(owner=self.user, project=self.project, status=Run.Status.QUEUED)
        RunJob.objects.create(
            run=run,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.QUEUED,
        )


class ExtensionReaperTests(ReaperTestCase):
    def test_an_unclaimed_build_past_ttl_settles_every_mark_visibly(self):
        build = self._stale_build()
        with self.assertLogs('varic.devtools', level='WARNING'):
            reap_stale_extension_builds()
        self.assertEqual(
            self._decisions(build),
            {
                'e_1': (ExtensionVerdict.Decision.NO_OUTCOME, REASON_CLOUD_UNCLAIMED),
                'e_2': (ExtensionVerdict.Decision.NO_OUTCOME, REASON_CLOUD_UNCLAIMED),
            },
            'a mark stayed invisibly pending after the TTL',
        )
        ticket = self.envelope_of(build)
        self.assertEqual(
            ticket.status,
            DevToolsTicket.Status.READY,
            'the envelope stayed claimable after its build was settled',
        )

    def test_a_claimed_build_is_untouched(self):
        build = self._stale_build()
        ticket = self.envelope_of(build)
        ticket.status = DevToolsTicket.Status.IN_PROGRESS
        ticket.save(update_fields=['status', 'updated_at'])
        reap_stale_extension_builds()
        decisions = {d for d, _ in self._decisions(build).values()}
        self.assertEqual(decisions, {ExtensionVerdict.Decision.PENDING})

    def test_a_build_younger_than_the_ttl_is_untouched(self):
        build = self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))
        reap_stale_extension_builds()
        decisions = {d for d, _ in self._decisions(build).values()}
        self.assertEqual(decisions, {ExtensionVerdict.Decision.PENDING})
        self.assertEqual(self.envelope_of(build).status, DevToolsTicket.Status.QUEUED)

    def test_reaping_twice_changes_nothing_more(self):
        build = self._stale_build()
        self.assertIn('1', reap_stale_extension_builds())
        second = reap_stale_extension_builds()
        self.assertIn('0', second, f'the reaper found work twice: {second}')
        self.assertEqual(self.envelope_of(build).status, DevToolsTicket.Status.READY)

    def test_the_pending_workflow_callback_is_expired_too(self):
        """The Pointer launch path is live, and its 2h reaper DEFERS to this one for
        queued local EXT tickets — so this reaper must also be the one that expires
        the callback, or the workflow parks forever."""
        build = self._stale_build()
        ticket = self.envelope_of(build)
        wf = WorkflowRun.objects.create(
            owner=self.user, project=self.project, status=WorkflowRun.Status.AWAITING_APPROVAL
        )
        NodeRun.objects.create(
            run=wf,
            node_id='deliver',
            node_type='launch_run',
            status=NodeRun.Status.AWAITING_APPROVAL,
        )
        cb = WorkflowRunCallback.objects.create(workflow_run=wf, node_id='deliver', ticket=ticket)

        reap_stale_extension_builds()

        cb.refresh_from_db()
        wf.refresh_from_db()
        self.assertEqual(
            cb.state, WorkflowRunCallback.State.EXPIRED, 'an orphaned pending callback'
        )
        self.assertEqual(wf.status, WorkflowRun.Status.FAILED)
        self.assertEqual(wf.error, REASON_CLOUD_UNCLAIMED)


class ReaperRaceTests(ReaperTestCase):
    def test_a_claim_landing_mid_sweep_wins(self):
        """The headline race the CAS exists for: laptop reopens near the 24h boundary,
        the runner claims the envelope between the sweep's queryset read and its write.
        The old plain save() wrote 'ready' over 'in_progress' and settled marks a run
        was actively executing. Driven with a stale snapshot: the ticket instance still
        says 'queued' while the row says 'in_progress'."""
        build = self._stale_build()
        stale = DevToolsTicket.objects.select_related('project').get(pk=self.envelope_of(build).pk)
        DevToolsTicket.objects.filter(pk=stale.pk).update(status=DevToolsTicket.Status.IN_PROGRESS)

        self.assertFalse(_reap_one(stale, build))

        decisions = {d for d, _ in self._decisions(build).values()}
        self.assertEqual(decisions, {ExtensionVerdict.Decision.PENDING}, 'a live run was settled')
        self.assertEqual(
            self.envelope_of(build).status,
            DevToolsTicket.Status.IN_PROGRESS,
            "the claimed ticket was clobbered back out of the runner's hands",
        )

    def test_a_ready_envelope_claimed_mid_sweep_wins_too(self):
        """MEDIUM-D: the READY branch had no CAS of its own — ready→queued→in_progress
        can land mid-sweep (run_ticket is a live path), and settling off the sweep's
        stale snapshot stamped a LIVE run's pending marks NO_OUTCOME. One CAS over
        both statuses guards both branches now."""
        self._go_local()
        build = self._stale_build()
        ticket = self.envelope_of(build)
        self._claim_once(ticket)
        DevToolsTicket.objects.filter(pk=ticket.pk).update(status=DevToolsTicket.Status.READY)
        stale = DevToolsTicket.objects.select_related('project').get(pk=ticket.pk)
        DevToolsTicket.objects.filter(pk=ticket.pk).update(status=DevToolsTicket.Status.IN_PROGRESS)

        self.assertFalse(_reap_one(stale, build))

        decisions = {d for d, _ in self._decisions(build).values()}
        self.assertEqual(decisions, {ExtensionVerdict.Decision.PENDING}, 'a live run was settled')
        self.assertEqual(self.envelope_of(build).status, DevToolsTicket.Status.IN_PROGRESS)

    def test_a_capped_ready_envelope_still_settles_loudly(self):
        """HIGH-3.3: the retry cap parks a wedged EXT ticket at 'ready' — a queued-only
        predicate would then skip it FOREVER, pending marks and all. The pending-rows
        predicate picks it up; the ticket stays 'ready' (no flip)."""
        self._go_local()
        build = self._stale_build()
        ticket = self.envelope_of(build)
        self._claim_once(ticket)
        DevToolsTicket.objects.filter(pk=ticket.pk).update(status=DevToolsTicket.Status.READY)

        reap_stale_extension_builds()

        self.assertEqual(
            self._decisions(build),
            {
                'e_1': (ExtensionVerdict.Decision.NO_OUTCOME, REASON_LOCAL_ABANDONED),
                'e_2': (ExtensionVerdict.Decision.NO_OUTCOME, REASON_LOCAL_ABANDONED),
            },
            'a capped build stayed invisibly pending',
        )
        self.assertEqual(self.envelope_of(build).status, DevToolsTicket.Status.READY)

    def test_a_failed_settle_is_retried_on_the_next_sweep(self):
        """MEDIUM-4: the flip and the settle are one transaction — a settle that raises
        rolls the flip back, so the pending rows (the predicate) still select the build
        next sweep instead of a half-done build being skipped forever."""
        build = self._stale_build()
        with mock.patch(
            'devtools.extension.verdicts.record_mark_results', side_effect=RuntimeError('boom')
        ):
            reap_stale_extension_builds()
        decisions = {d for d, _ in self._decisions(build).values()}
        self.assertEqual(decisions, {ExtensionVerdict.Decision.PENDING})
        self.assertEqual(
            self.envelope_of(build).status,
            DevToolsTicket.Status.QUEUED,
            'the flip survived a rolled-back settle — the build would be skipped forever',
        )

        reap_stale_extension_builds()
        decisions = {d for d, _ in self._decisions(build).values()}
        self.assertEqual(decisions, {ExtensionVerdict.Decision.NO_OUTCOME}, 'never retried')


class ReasonCopyTests(ReaperTestCase):
    """MEDIUM-5: the sentence is chosen per (ever-claimed × execution-mode). A cloud
    customer must never be told to check varic-runner; a build a runner STARTED must
    never be called unclaimed."""

    def _reason_of(self, build):
        reasons = {r for _, r in self._decisions(build).values()}
        self.assertEqual(len(reasons), 1, f'mixed reasons on one build: {reasons}')
        return reasons.pop()

    def test_local_and_never_claimed_names_the_offline_runner(self):
        self._go_local()
        build = self._stale_build()
        reap_stale_extension_builds()
        self.assertEqual(self._reason_of(build), REASON_LOCAL_UNCLAIMED)
        self.assertIn('varic-runner', REASON_LOCAL_UNCLAIMED)

    def test_local_and_claimed_says_started_but_unfinished(self):
        self._go_local()
        build = self._stale_build()
        self._claim_once(self.envelope_of(build))
        reap_stale_extension_builds()
        self.assertEqual(self._reason_of(build), REASON_LOCAL_ABANDONED)

    def test_cloud_copy_never_mentions_varic_runner(self):
        build = self._stale_build()
        self._claim_once(self.envelope_of(build))
        reap_stale_extension_builds()
        self.assertEqual(self._reason_of(build), REASON_CLOUD_ABANDONED)
        self.assertNotIn('varic-runner', REASON_CLOUD_ABANDONED)
        self.assertNotIn('varic-runner', REASON_CLOUD_UNCLAIMED)
