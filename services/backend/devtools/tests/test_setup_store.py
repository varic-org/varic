"""The one address for "is a setup run going" and "may this be written down".

Two callers share every rule in `devtools/setup_store.py`: `POST /setup/record/`, where a
person is watching, and `POST /host/work/<id>/result/`, where a box reports what it did while
nobody was. Before this module the three write refusals lived only in the route, so the
unattended path would have recorded an unverified run, a runbook with no end check, and a
password in a command — all three of which the route has refused since R370.

The claim is the other half. A double press used to start two containers, because the route
read the row and then wrote it; the claim here is one conditional UPDATE, so the second press
loses on the database rather than on timing.

Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_store
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from .. import setup_store
from ..models import Project, ProjectSetupRecipe, Workspace, WorkspaceMembership

RunState = ProjectSetupRecipe.RunState


def _plan(**over):
    plan = {
        'commands': [{'argv': ['npm', 'ci'], 'verdict': 'run', 'exit_code': 0}],
        'end_check': [{'kind': 'http_ok', 'url': 'http://localhost:3000/'}],
    }
    plan.update(over)
    return plan


class SetupStoreTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('owner', 'owner@example.com', 'pw')
        workspace = Workspace.objects.create(name='w', slug='w', created_by=self.user)
        WorkspaceMembership.objects.create(
            workspace=workspace, user=self.user, status=WorkspaceMembership.Status.ACTIVE
        )
        self.project = Project.objects.create(name='acme', owner=self.user, workspace=workspace)

    def _row(self):
        return ProjectSetupRecipe.objects.get(project=self.project)

    # -- the claim ---------------------------------------------------------------------------
    def test_a_first_claim_makes_the_row_and_takes_it(self):
        self.assertTrue(setup_store.claim(self.project, origin='manual'))
        row = self._row()
        self.assertEqual(row.run_state, RunState.RUNNING)
        self.assertEqual(row.run_origin, 'manual')
        self.assertIsNotNone(row.run_started_at)
        self.assertIsNotNone(row.run_lease_expires_at)

    def test_a_second_claim_while_running_loses(self):
        """THE bug this exists for: a double press used to start two containers."""
        self.assertTrue(setup_store.claim(self.project))
        self.assertFalse(setup_store.claim(self.project))
        self.assertEqual(self._row().run_state, RunState.RUNNING)

    def test_releasing_lets_the_next_one_through(self):
        setup_store.claim(self.project)
        setup_store.release(self.project, state=RunState.FAILED, reason='it did not come up')
        row = self._row()
        self.assertEqual(row.run_state, RunState.FAILED)
        self.assertEqual(row.run_reason, 'it did not come up')
        self.assertIsNotNone(row.run_ended_at)
        self.assertIsNone(row.run_lease_expires_at)
        self.assertTrue(setup_store.claim(self.project))

    def test_the_lease_outlives_the_run_that_holds_it(self):
        """A lease shorter than the box's own wall would reclaim a run that is still going.

        Read off `host_agent.work`, not a number copied here: the box is what enforces the
        wall, and a copy would drift silently in exactly the direction that breaks this.
        """
        from host_agent.work import WALL_S

        self.assertGreater(setup_store.RUN_LEASE_S, WALL_S)

    def test_the_box_lease_expires_before_the_project_row_does(self):
        """A box that stopped answering must be reclaimed while its row is still held --
        the other order leaves the row free and the box still believing it owns the work."""
        from .. import host_work

        self.assertLess(host_work.LEASE_S, setup_store.RUN_LEASE_S)

    def _expire(self):
        ProjectSetupRecipe.objects.filter(project=self.project).update(
            run_lease_expires_at=timezone.now() - timedelta(seconds=1)
        )

    def test_an_expired_lease_is_claimable(self):
        """THE bug this pins: a worker killed at the hard limit never releases.

        Without this, that project answered "already running" FOREVER, with a spinner over a
        run that did not exist and no way for anyone to start another.
        """
        setup_store.claim(self.project)
        self._expire()
        self.assertTrue(setup_store.claim(self.project))
        row = self._row()
        self.assertEqual(row.run_state, RunState.RUNNING)
        self.assertGreater(row.run_lease_expires_at, timezone.now())

    def test_a_status_read_fails_a_run_whose_lease_ran_out(self):
        """The lazy sweeper: the page heals on its next poll, no beat task needed."""
        setup_store.claim(self.project)
        self._expire()
        extras = setup_store.status_extras(self._row())
        self.assertFalse(extras['running'])
        self.assertEqual(extras['last_attempt']['state'], 'failed')
        self.assertEqual(extras['last_attempt']['reason'], setup_store.TIMED_OUT)
        row = self._row()
        self.assertEqual(row.run_state, RunState.FAILED)
        self.assertEqual(row.run_reason, setup_store.TIMED_OUT)
        self.assertIsNone(row.run_lease_expires_at)

    def test_a_live_lease_is_left_alone_by_the_sweeper(self):
        setup_store.claim(self.project)
        self.assertTrue(setup_store.status_extras(self._row())['running'])
        self.assertEqual(self._row().run_state, RunState.RUNNING)

    # -- what /setup/status/ reads off the row -----------------------------------------------
    def test_a_project_that_never_ran_says_nothing_about_a_run(self):
        extras = setup_store.status_extras(None)
        self.assertFalse(extras['running'])
        self.assertNotIn('running_origin', extras)
        self.assertNotIn('last_attempt', extras)

    def test_a_claimed_row_reports_the_run_the_way_local_does(self):
        setup_store.claim(self.project, origin='manual')
        extras = setup_store.status_extras(self._row())
        self.assertTrue(extras['running'])
        self.assertEqual(extras['running_origin'], 'manual')
        self.assertEqual(extras['running_kind'], 'capture')
        self.assertTrue(extras['running_since'])

    def test_a_finished_row_reports_the_last_attempt(self):
        setup_store.claim(self.project)
        setup_store.release(self.project, state=RunState.FAILED, reason='no dev server')
        extras = setup_store.status_extras(self._row())
        self.assertFalse(extras['running'])
        self.assertEqual(extras['last_attempt']['state'], 'failed')
        self.assertEqual(extras['last_attempt']['reason'], 'no dev server')
        self.assertTrue(extras['last_attempt']['at'])
        self.assertFalse(extras['last_attempt']['blocked'])

    def test_a_blocked_attempt_says_so_rather_than_reading_as_a_failure(self):
        setup_store.claim(self.project)
        setup_store.release(
            self.project, state=RunState.FAILED, reason='needs DATABASE_URL', blocked=True
        )
        self.assertTrue(setup_store.status_extras(self._row())['last_attempt']['blocked'])

    def test_release_keeps_the_runs_own_answer(self):
        setup_store.claim(self.project)
        setup_store.release(
            self.project,
            state=RunState.FAILED,
            reason='needs DATABASE_URL',
            detail={'blocked_by': 'needs DATABASE_URL', 'credential': 'project'},
        )
        self.assertEqual(self._row().run_detail['credential'], 'project')
        # And the next claim starts clean.
        setup_store.claim(self.project)
        self.assertEqual(self._row().run_detail, {})

    # -- the write refusals, now shared ------------------------------------------------------
    def test_an_empty_runbook_is_refused(self):
        """The local route had this guard; the proxy bypassed it and this writer had none."""
        with self.assertRaises(setup_store.SetupRefused) as caught:
            setup_store.record(self.project, runbook='  \n', plan=_plan(), verified=True)
        self.assertIn('no runbook', str(caught.exception))
        self.assertFalse(ProjectSetupRecipe.objects.filter(project=self.project).exists())

    def test_a_run_that_did_not_finish_is_refused(self):
        with self.assertRaises(setup_store.SetupRefused) as caught:
            setup_store.record(self.project, runbook='# r', plan=_plan(), verified=False)
        self.assertIn('only records a setup it has seen work', str(caught.exception))
        self.assertFalse(ProjectSetupRecipe.objects.filter(project=self.project).exists())

    def test_a_plan_with_nothing_defining_success_is_refused(self):
        with self.assertRaises(setup_store.SetupRefused) as caught:
            setup_store.record(self.project, runbook='# r', plan=_plan(end_check=[]), verified=True)
        self.assertIn('nothing in it defines what working means', str(caught.exception))

    def test_a_secret_in_a_command_refuses_the_whole_write(self):
        plan = _plan(commands=[{'argv': ['psql', 'postgres://u:hunter2@db/app']}])
        with self.assertRaises(setup_store.SetupRefused) as caught:
            setup_store.record(self.project, runbook='# r', plan=plan, verified=True)
        self.assertIn('must never record', str(caught.exception))
        self.assertFalse(ProjectSetupRecipe.objects.filter(project=self.project).exists())

    def test_a_secret_quoted_in_the_runbook_refuses_too(self):
        with self.assertRaises(setup_store.SetupRefused):
            setup_store.record(
                self.project,
                runbook='Run `psql postgres://u:hunter2@db/app`\n',
                plan=_plan(),
                verified=True,
            )

    # -- the write itself --------------------------------------------------------------------
    def test_a_verified_run_lands_whole(self):
        before = timezone.now()
        setup_store.record(
            self.project, runbook='# How to run acme', plan=_plan(), verified=True, by=self.user
        )
        row = self._row()
        self.assertEqual(row.runbook, '# How to run acme')
        self.assertEqual(row.plan['commands'][0]['argv'], ['npm', 'ci'])
        self.assertEqual(row.verified_status, ProjectSetupRecipe.VerifiedStatus.OK)
        self.assertGreaterEqual(row.verified_at, before)
        self.assertEqual(row.verified_machine, {'where': 'cage'})
        self.assertEqual(row.verified_by, self.user)

    def test_the_worker_records_where_it_ran(self):
        where = {'where': 'cage', 'image': 'node:22', 'runtime': 'podman', 'note': 'x86'}
        setup_store.record(self.project, runbook='# r', plan=_plan(), verified=True, machine=where)
        self.assertEqual(self._row().verified_machine, where)

    def test_a_partial_run_is_recorded_but_never_verified(self):
        setup_store.record(
            self.project, runbook='# half', plan=_plan(), verified=False, partial=True
        )
        self.assertEqual(self._row().verified_status, ProjectSetupRecipe.VerifiedStatus.NEVER)

    def test_recording_does_not_touch_the_run_columns(self):
        """Record and release are separate acts. A route call must not close a task's run."""
        setup_store.claim(self.project)
        setup_store.record(self.project, runbook='# r', plan=_plan(), verified=True)
        self.assertEqual(self._row().run_state, RunState.RUNNING)
