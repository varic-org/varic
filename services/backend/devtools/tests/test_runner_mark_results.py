"""complete_job carries the outcome channel (EVIDENCE_THROUGH_PLAN §4, runner→server half).

The runner's completion payload may name each extension mark's outcome
(`CompleteJobRequest.mark_results`, additive/defaulted — an old runner omits it and
nothing changes). When the completing job's run carries the build's envelope ticket
(`EXT-<build_id>`), `complete_job` settles the build's ledger through
`extension_verdicts.record_mark_results` — and anything still pending flips to the
visible `no_outcome` state, so a run that reported nothing is a surfaced bug rather
than a silent drop. A run with no extension build behind it ignores the field, and a
ledger that cannot be stamped must never break the completion itself.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_runner_mark_results
"""

import os
from unittest import mock

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from devtools.models import DevToolsTicket, ExtensionVerdict, Run, RunJob, RunnerToken
from devtools.tests.test_extension_arc import ArcTestCase, entry, packet


class MarkResultsCompletionTests(ArcTestCase):
    def setUp(self):
        super().setUp()
        self.token = RunnerToken.objects.create(project=self.project).token

    def _build(self):
        return self.build_with(
            packet([entry('e_1', ['t_1']), entry('e_2', ['t_2'])], ['t_1', 't_2'])
        )

    def _job_for(self, ticket):
        ticket.status = 'in_progress'
        ticket.save(update_fields=['status'])
        run = Run.objects.create(owner=self.user, project=self.project, status=Run.Status.RUNNING)
        return RunJob.objects.create(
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

    def _ledger(self, build):
        return {r.entry_id: r for r in ExtensionVerdict.objects.filter(build=build)}

    def test_mark_results_settle_the_ledger_and_pendings_flip_to_no_outcome(self):
        build = self._build()
        job = self._job_for(self.envelope_of(build))
        resp = self._complete(
            job,
            mark_results=[{'key': 'e_1', 'outcome': 'placed', 'sha': 'abc1234'}],
        )
        self.assertEqual(resp.status_code, 200)
        rows = self._ledger(build)
        self.assertEqual(rows['e_1'].decision, ExtensionVerdict.Decision.PLACED)
        self.assertEqual(rows['e_1'].commit_sha, 'abc1234')
        self.assertEqual(rows['e_2'].decision, ExtensionVerdict.Decision.NO_OUTCOME)

    def test_could_not_place_carries_the_agents_reason(self):
        build = self._build()
        job = self._job_for(self.envelope_of(build))
        self._complete(
            job,
            mark_results=[
                {'key': 'e_1', 'outcome': 'placed', 'sha': 'abc1234'},
                {'key': 'e_2', 'outcome': 'could_not_place', 'reason': 'text not in repo'},
            ],
        )
        rows = self._ledger(build)
        self.assertEqual(rows['e_2'].decision, ExtensionVerdict.Decision.COULD_NOT_PLACE)
        self.assertEqual(rows['e_2'].outcome_reason, 'text not in repo')

    def test_an_envelope_run_that_reported_nothing_still_surfaces_no_outcome(self):
        # The whole point of the channel: silence is a visible state, never a swallow.
        build = self._build()
        job = self._job_for(self.envelope_of(build))
        self.assertEqual(self._complete(job).status_code, 200)
        rows = self._ledger(build)
        self.assertEqual(
            {r.decision for r in rows.values()}, {ExtensionVerdict.Decision.NO_OUTCOME}
        )

    def test_a_run_with_no_extension_build_ignores_the_field(self):
        build = self._build()  # ledger exists, but the run below is unrelated to it
        ordinary = DevToolsTicket.objects.create(
            id='G-001',
            type='fix',
            status='in_progress',
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
        )
        job = self._job_for(ordinary)
        resp = self._complete(
            job, mark_results=[{'key': 'e_1', 'outcome': 'placed', 'sha': 'abc1234'}]
        )
        self.assertEqual(resp.status_code, 200)
        rows = self._ledger(build)
        # The unrelated run must not have touched the build's pending ledger.
        self.assertEqual({r.decision for r in rows.values()}, {ExtensionVerdict.Decision.PENDING})

    def test_malformed_items_are_ignored_and_the_named_ones_still_stamp(self):
        build = self._build()
        job = self._job_for(self.envelope_of(build))
        resp = self._complete(
            job,
            mark_results=[
                {'key': 'e_ghost', 'outcome': 'placed', 'sha': 'ffff'},
                {'key': 'e_1', 'outcome': 'shrugged'},
                {'key': 'e_2', 'outcome': 'placed', 'sha': 'def5678'},
            ],
        )
        self.assertEqual(resp.status_code, 200)
        rows = self._ledger(build)
        self.assertEqual(rows['e_2'].decision, ExtensionVerdict.Decision.PLACED)
        self.assertEqual(rows['e_2'].commit_sha, 'def5678')
        # e_1 was named only by a nonsense outcome → unreported → no_outcome, visibly.
        self.assertEqual(rows['e_1'].decision, ExtensionVerdict.Decision.NO_OUTCOME)

    def test_a_ledger_that_cannot_be_stamped_never_breaks_completion(self):
        build = self._build()
        job = self._job_for(self.envelope_of(build))
        with mock.patch(
            'devtools.extension.verdicts.record_mark_results', side_effect=RuntimeError('boom')
        ):
            resp = self._complete(
                job, mark_results=[{'key': 'e_1', 'outcome': 'placed', 'sha': 'abc1234'}]
            )
        self.assertEqual(resp.status_code, 200)
        job.refresh_from_db()
        self.assertEqual(job.status, RunJob.Status.DONE)

    def test_an_old_runner_payload_without_the_field_still_parses(self):
        ordinary = DevToolsTicket.objects.create(
            id='G-002',
            type='fix',
            status='in_progress',
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
        )
        job = self._job_for(ordinary)
        self.assertEqual(self._complete(job).status_code, 200)
