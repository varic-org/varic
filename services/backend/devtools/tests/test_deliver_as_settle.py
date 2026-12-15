"""Push under a different name: what a `deliver` result may settle. The runner echoes the
`deliver_as` it was claimed with, so a result for another claim never settles, clears or
marks the rename now pending; a ticket never runs while the rename is with the runner; and a
pattern that could not be saved says so.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_deliver_as_settle
"""

from django.test import tag
from ninja.errors import HttpError

from ..api import delivery
from ..models import RunJob, RunSession
from .test_deliver_as_rules import NEW, OLD, _Rename
from .test_delivery_truth import PR

Y = 'feat/UF-9-newer'


@tag('desktop')
class ALateResultNeverSettlesANewerRenameTests(_Rename):
    def setUp(self):
        super().setUp()
        RunSession.objects.filter(id=self.stream.id).update(
            merge_state='delivering', deliver_as=Y, deliver_as_template='{type}/{slug}'
        )

    def assertYStillPending(self):
        self.stream.refresh_from_db()
        self.assertEqual(
            (self.stream.merge_state, self.stream.deliver_as, self.stream.base_branch),
            ('delivering', Y, OLD),
        )

    def test_a_late_delivered_result_for_another_name_leaves_it_alone(self):
        self.result(outcome='delivered', pr_url=PR, delivered_as=NEW, deliver_as=NEW)
        self.assertYStillPending()
        self.assertEqual(self.row('S1-001')['delivery_state'], 'failed')

    def test_a_late_failure_for_another_name_marks_nothing_tried(self):
        self.result(outcome='failed', failure_kind='branch_refused', note='no', deliver_as=NEW)
        self.assertYStillPending()
        job = RunJob.objects.get(id=self.failed.id)
        self.assertEqual((job.delivery_failure_kind, job.delivery_tried_name), ('', ''))

    def test_a_late_delivered_result_for_the_current_branch_still_delivers(self):
        self.result(outcome='delivered', pr_url=PR, delivered_as=OLD, deliver_as='')
        self.assertYStillPending()
        self.assertEqual(self.row('S1-001')['delivery_state'], 'delivered')

    def test_the_matching_echo_settles(self):
        self.result(outcome='delivered', pr_url=PR, delivered_as=Y, deliver_as=Y)
        self.stream.refresh_from_db()
        self.assertEqual((self.stream.merge_state, self.stream.base_branch), ('idle', Y))

    def test_a_runner_that_sends_no_echo_settles_as_before(self):
        self.result(outcome='delivered', pr_url=PR, delivered_as=Y)
        self.stream.refresh_from_db()
        self.assertEqual((self.stream.merge_state, self.stream.base_branch), ('idle', Y))


@tag('desktop')
class NoTicketRunsDuringARenameTests(_Rename):
    def claim_job(self):
        return self.runner('get', '/api/devtools/runner/next-job-v2/', caps='user-branch')

    def test_a_queued_ticket_is_not_claimed_while_the_workstream_is_being_renamed(self):
        self.ticket('S1-002', status='queued')
        RunSession.objects.filter(id=self.stream.id).update(
            merge_state='delivering', deliver_as=NEW
        )
        self.assertEqual(self.claim_job().status_code, 204)
        RunSession.objects.filter(id=self.stream.id).update(merge_state='idle', deliver_as='')
        self.assertEqual(self.claim_job().status_code, 200)

    def test_the_rename_is_not_queued_over_a_run_that_started_after_the_check(self):
        self.job(self.ticket('S1-002', status='in_progress'), 'running')
        with self.assertRaises(HttpError):
            delivery.queue(self.stream, NEW)
        self.stream.refresh_from_db()
        self.assertEqual(self.stream.merge_state, 'idle')


@tag('desktop')
class APatternThatCannotBeSavedSaysSoTests(_Rename):
    def test_a_pattern_no_longer_valid_leaves_a_sentence(self):
        RunSession.objects.filter(id=self.stream.id).update(
            merge_state='delivering', deliver_as=NEW, deliver_as_template='{type}/{tikcet}'
        )
        self.result(outcome='delivered', pr_url=PR, delivered_as=NEW, deliver_as=NEW)
        self.stream.refresh_from_db()
        self.assertEqual(self.stream.base_branch, NEW)
        self.assertEqual(self.stream.merge_note, delivery.PATTERN_NOT_SAVED)
        self.project.workspace.refresh_from_db()
        self.assertEqual(self.project.workspace.branch_template, '')
