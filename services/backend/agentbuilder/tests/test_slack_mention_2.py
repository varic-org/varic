"""Slack adapter, part 2: ONE mention must start ONE run.

Split from `test_slack_mention.py` (406 lines) rather than appended to it — the 500-line
ceiling is a hard wall under `services/backend/` and the rulebook's split convention for a
Django test module is the numeric suffix. Same harness as part 1: a project + a Slack
Connection, `SlackClient` and `run_workflow_task` patched, nothing leaves the process.

Run: infra/scripts/backend_tests.sh agentbuilder.tests.test_slack_mention_2
"""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from devtools.factories import workspace_for
from devtools.models import Project

from ..models import Connection, WorkflowDefinition


class OneMentionStartsOneRunTests(TestCase):
    """`process_slack_mention` fires EVERY active definition in the project whose trigger
    node says `slack.mention`, so a project holding two of them turns one @varic into two
    runs. A real project did: the seeded "varic in Slack" default, plus a second
    definition pointed at Slack.

    The active-run lock (tasks.py) cannot catch this — it queries WorkflowRun rows before
    the dispatch, and both runs are dispatched inside the same call, before either row
    exists. Both also carry the SAME `trigger_payload`, so both answer in one Slack thread
    and each can raise its own approval buttons.
    """

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(
            workspace=workspace_for(self.user), name='p', owner=self.user
        )
        self.conn = Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='slack',
            name='ws',
            public_config={'team_id': 'T1', 'channels': ['C1']},
        )
        self.conn.secret_config = {'bot_token': 'xoxb-1'}
        self.conn.save()
        # No manual workflow here either: process_slack_mention materializes the defaults,
        # and "varic in Slack" is the one that fires.

    def _event(self):
        return {
            'team_id': 'T1',
            'channel': 'C1',
            'ts': '9',
            'user': 'U1',
            'text': '@varic fix the login bug',
            'event_id': 'Ev1',
        }

    def _second_slack_definition(self, name='Debug a report (pointed at Slack)'):
        """A second active definition claiming `slack.mention` — the reported setup."""
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name=name,
            nodes=[
                {'id': 'n1', 'type': 'trigger', 'config': {'cfg': {'trigger': 'slack.mention'}}}
            ],
            edges=[],
            is_active=True,
        )

    def _mention(self):
        """One app_mention through the task; returns the patched `run_workflow_task`.

        The patched `SlackClient` is parked on `self.slack` so a test can also read what was
        POSTED — the notice lives on the same call and would otherwise need a second harness.
        """
        from ..tasks import process_slack_mention

        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.tasks.run_workflow_task') as run,
        ):
            C.return_value.replies.return_value = []
            self.slack = C
            self.outcome = process_slack_mention(self._event())
        return run

    def _posted(self):
        """Everything the task said in the thread on the last `_mention()`."""
        return [c[0][1] for c in self.slack.return_value.post_message.call_args_list]

    def _fired(self, run):
        return [c[0][0] for c in run.delay.call_args_list]

    def test_one_mention_starts_one_run(self):
        """THE REPRO. Two definitions claim slack.mention; one mention must still be one run."""
        second = self._second_slack_definition()
        run = self._mention()
        fired = self._fired(run)
        names = dict(WorkflowDefinition.objects.filter(id__in=fired).values_list('id', 'name'))
        self.assertEqual(
            len(fired),
            1,
            f'{len(fired)} runs started for ONE mention, expected 1 — fired '
            f'{[names.get(i, i) for i in fired]} (the extra definition is #{second.id})',
        )

    def test_the_only_slack_definition_still_fires(self):
        """The over-correction guard: with exactly one claimant it must still fire, and it
        must be the seeded "varic in Slack" default — not nothing, not something else."""
        from ..default_workflows import SLACK_MENTION_KEY

        run = self._mention()
        run.delay.assert_called_once()
        fired = WorkflowDefinition.objects.get(pk=self._fired(run)[0])
        self.assertEqual(fired.seed_key, SLACK_MENTION_KEY)

    def test_a_manual_trigger_default_is_not_fired_by_a_mention(self):
        """ "Debug a report" ships with a `manual` trigger. Built from the real seed, not a
        hand-rolled stand-in, so the day its trigger changes this test is what notices."""
        from ..api_workflow import _trigger_key
        from ..default_workflows import DEBUG_LANE_KEY, DEBUG_TRIGGER, ensure_default_workflows

        debug = next(
            d for d in ensure_default_workflows(self.project) if d.seed_key == DEBUG_LANE_KEY
        )
        self.assertEqual(_trigger_key(debug), DEBUG_TRIGGER)  # the shipped shape, pinned
        self.assertTrue(debug.is_active)  # active, so only the trigger key can be excluding it
        self.assertNotIn(debug.id, self._fired(self._mention()))

    def test_every_run_a_mention_starts_lands_in_the_SAME_thread(self):
        """Why more than one run is incoherent rather than merely wasteful.

        Every definition is dispatched with the one composed `trigger_payload`, so each run
        posts into the same channel and the same `thread_ts` — two answers, two approval
        button sets, one thread, and no way for a person to tell which reply belongs to
        which run. The active-run lock keys on exactly this (channel, thread_ts) tuple and
        is written in the singular.

        Stays true after a fix: one payload is still one thread.
        """
        self._second_slack_definition()
        run = self._mention()
        payloads = [c[0][1] for c in run.delay.call_args_list]
        self.assertTrue(payloads)
        threads = {(p['channel'], p['thread_ts']) for p in payloads}
        self.assertEqual(
            threads,
            {('C1', '9')},
            'the runs a mention starts must all address the one thread it came from',
        )
        self.assertEqual(len(threads), 1, f'{len(payloads)} runs, {len(threads)} threads')

    # ---- the winner is CHOSEN, and the thread is told what was skipped -----------------

    def _default_pointed_at_slack(self, seed_key='debug_report', name='Debug a report'):
        """A `kind=default` row claiming slack.mention — the reported case (the picker
        offers slack.mention for any workflow and the API just stamps `customized`).

        Created BEFORE the seeds materialize, so it holds the LOWER id and the id tiebreak
        cannot be what saves us. `customized=True` is what the API sets, and it is what stops
        the seed resync from quietly reverting the trigger under the test.
        """
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name=name,
            kind=WorkflowDefinition.Kind.DEFAULT,
            seed_key=seed_key,
            customized=True,
            nodes=[
                {'id': 'n1', 'type': 'trigger', 'config': {'cfg': {'trigger': 'slack.mention'}}}
            ],
            edges=[],
            is_active=True,
        )

    def _seeded_slack(self):
        from ..default_workflows import SLACK_MENTION_KEY

        return WorkflowDefinition.objects.get(project=self.project, seed_key=SLACK_MENTION_KEY)

    def _seeded_slack_off(self):
        """Materialize the defaults and deactivate "varic in Slack", so a later mention has no
        Slack seed among its claimants. `ensure_default_workflows` re-materializes but does not
        re-activate, which is what makes this stick through the mention."""
        from ..default_workflows import ensure_default_workflows

        ensure_default_workflows(self.project)
        d = self._seeded_slack()
        d.is_active = False
        d.save(update_fields=['is_active'])
        return d

    def test_the_slack_workflow_beats_a_workflow_a_person_built(self):
        """A mention comes in through Slack, so the workflow built for Slack answers it — even
        against hand-built workflows, the strongest thing it could be up against.

        BRACKETED on purpose: one human row is created before the seed materializes and one
        after, so the seed holds neither the lowest nor the highest id, and is neither the
        oldest nor the newest row. No ordering fallback in either direction can be what picks
        it — only "the Slack workflow answers Slack" can.
        """
        from ..default_workflows import ensure_default_workflows

        older = self._second_slack_definition(name='My older Slack handler')
        ensure_default_workflows(self.project)
        seeded = self._seeded_slack()
        newer = self._second_slack_definition(name='My newer Slack handler')
        self.assertLess(older.id, seeded.id, 'one hand-built row must sit BELOW the seed')
        self.assertLess(seeded.id, newer.id, 'and one ABOVE it')
        self.assertLess(older.created_at, seeded.created_at)
        self.assertLess(seeded.created_at, newer.created_at)
        fired = self._fired(self._mention())
        self.assertEqual(fired, [seeded.id], f'the Slack door went to #{fired} instead')

    def test_the_purpose_built_slack_seed_beats_another_default(self):
        """The reported case: two `kind=default` rows claim the mention. "varic in Slack"
        is the one built for it, and it wins even holding the HIGHER id."""
        debug = self._default_pointed_at_slack()
        fired = self._fired(self._mention())
        seeded = self._seeded_slack()
        self.assertLess(debug.id, seeded.id, 'lowest-id alone must not be able to decide this')
        self.assertEqual(fired, [seeded.id])

    def test_the_thread_is_told_which_ran_and_which_was_skipped(self):
        """Named on both sides, in the words of the Workflows list — "one was skipped" leaves
        a person with nothing to go and fix."""
        skipped = self._second_slack_definition(name='My Slack handler')
        run = self._mention()
        winner = self._seeded_slack()
        notices = self._posted()
        self.assertEqual(len(notices), 1, f'expected exactly one notice, got {notices}')
        self.assertIn(winner.name, notices[0])
        self.assertIn(skipped.name, notices[0])
        self.assertEqual(self._fired(run), [winner.id])
        self.assertIn(f'skipped [{skipped.id}]', self.outcome)  # the celery log diagnoses it

    def test_the_normal_path_says_nothing(self):
        """One claimant is not a conflict. A notice on every mention would be noise in every
        conversation the product has."""
        self._mention()
        self.assertEqual(self._posted(), [])

    def test_a_failed_notice_never_costs_the_run_that_started(self):
        """Slack is down, or we were never invited to the channel. The notice is best-effort;
        the run it describes has already been dispatched and must stay dispatched."""
        from ..slack import SlackError
        from ..tasks import process_slack_mention

        self._second_slack_definition(name='My Slack handler')
        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.tasks.run_workflow_task') as run,
        ):
            C.return_value.replies.return_value = []
            C.return_value.post_message.side_effect = SlackError('not_in_channel')
            out = process_slack_mention(self._event())
        winner = self._seeded_slack()
        run.delay.assert_called_once()
        self.assertEqual(run.delay.call_args[0][0], winner.id)
        self.assertTrue(out.startswith(f'fired {winner.id}'), out)

    def test_with_no_slack_seed_the_older_hand_built_workflow_wins(self):
        """The last tie-break, and the only tier left when two hand-built Slack workflows are
        all there is. Lowest id — deliberately not `created_at`, which two rows written in the
        same request can share to the microsecond. The FIRST one someone made keeps the door;
        adding a second never silently steals it."""
        first = self._second_slack_definition(name='Handler A')
        second = self._second_slack_definition(name='Handler B')
        self._seeded_slack_off()
        self.assertLess(first.id, second.id)
        self.assertEqual(self._fired(self._mention()), [first.id])

    def test_with_no_slack_seed_claiming_the_workflow_a_person_built_wins(self):
        """Tier 1 decides nothing here, and the tiers under it still have to be right.

        The Slack seed is DEACTIVATED, so the claimants are a repointed `kind=default` row and
        a hand-built one — the case a project lands in when its Slack workflows are all its
        own. The human's wins even though the default holds the lower id and the older
        `created_at`, so `kind == user` is doing the work and lowest-id is not.
        """
        debug = self._default_pointed_at_slack()
        mine = self._second_slack_definition(name='My Slack handler')
        self._seeded_slack_off()
        self.assertLess(debug.id, mine.id)
        self.assertLess(debug.created_at, mine.created_at)
        self.assertEqual(self._fired(self._mention()), [mine.id])

    def test_a_workspace_with_two_projects_says_why_it_started_nothing(self):
        """The workflow lane is a project's, and the workspace's Slack serves both projects:
        a mention names no repo, so it starts nothing. It says so in the thread, never drops
        the mention in silence."""
        Project.objects.create(workspace=self.project.workspace, name='p2', owner=self.user)
        with patch('agentbuilder.api_workflow._slack_dedup_seen', return_value=False):
            run = self._mention()
        self.assertEqual(self.outcome, 'no project')
        self.assertEqual(self._fired(run), [])
        self.assertEqual(len(self._posted()), 1)
        self.assertIn("can't tell which project", self._posted()[0])
