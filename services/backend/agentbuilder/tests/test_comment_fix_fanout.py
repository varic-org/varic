"""R41 lane honesty: which lanes run, and what an empty or a dead one does.

An empty label's lane is SKIPPED cleanly (never a fake park) and stays skipped across
every resume segment; a classifier that cannot answer fails loudly; and a total
invalid-reply post failure (F3, `on_failure: continue`) still routes on to the fix
gate rather than killing the run before a human sees the built diff."""

from unittest.mock import patch

from devtools.models import DevToolsTicket, Run, RunJob

from ..comment_fix_harness import (
    _CLASSIFY_ALL_INVALID,
    _CLASSIFY_ALL_VALID,
    _COMPARE,
    RUNNER_BRANCH,
    _FixFlowBase,
    _gh,
)
from ..integrations.github import GitHubClient
from ..models import Connection, NodeRun, WorkflowRun
from ..run_builder import approve_definition_gate, run_definition
from ..tasks import resume_workflow_from_run


class FanOutSkipTests(_FixFlowBase):
    """Empty-side honesty: the classify step emits `branches` and the executor
    skips the empty lane — cleanly (SKIPPED nodes, run DONE), never a fake park,
    and skipped stays skipped across every resume segment."""

    def test_all_invalid_skips_the_fix_path(self):
        run = self._run(classify_raw=_CLASSIFY_ALL_INVALID)
        self.assertEqual(
            run.node_runs.get(node_id='replygate').status, NodeRun.Status.AWAITING_APPROVAL
        )
        classify_out = run.node_runs.get(node_id='classify').outputs
        self.assertEqual(classify_out['branches'], ['invalid'])
        self.assertEqual(
            classify_out['counts'], {'invalid': 2, 'critical': 0, 'major': 0, 'minor': 0}
        )
        with patch.object(GitHubClient, 'reply_to_review_comment', return_value={'id': 1}) as rc:
            run = approve_definition_gate(
                run, 'replygate', approved_indices=[0, 1], project=self.project
            )
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)  # nothing failed — not HANDLED
        self.assertEqual(rc.call_count, 2)
        self.assertEqual({c.args[2] for c in rc.call_args_list}, {101, 102})
        for nid in ('fix', 'gate', 'land', 'reply'):
            rows = run.node_runs.filter(node_id=nid)
            self.assertEqual(rows.count(), 1, nid)
            self.assertEqual(rows.get().status, NodeRun.Status.SKIPPED, nid)
        self.assertFalse(DevToolsTicket.objects.exists())  # no coding run was raised

    def test_all_valid_skips_the_reply_path(self):
        """Also the convergence case: TWO severity labels (critical + minor) both
        route into the ONE fix node — it runs once, raises one ticket."""
        run = self._run(classify_raw=_CLASSIFY_ALL_VALID)
        # the reply gate never parks — the launch is the first pause
        self.assertEqual(run.node_runs.get(node_id='fix').status, NodeRun.Status.AWAITING_APPROVAL)
        self.assertEqual(
            run.node_runs.get(node_id='classify').outputs['branches'], ['critical', 'minor']
        )
        self.assertEqual(run.node_runs.filter(node_id='fix').count(), 1)
        self.assertEqual(DevToolsTicket.objects.count(), 1)
        run, ticket, _, rc = self._complete_coding_run(run)
        rc.assert_not_called()  # replyinvalid is skipped, nothing posts on resume
        with (
            patch.object(GitHubClient, 'merge_branches', return_value={'sha': 'x'}),
            patch.object(GitHubClient, 'reply_to_review_comment', return_value={'id': 1}) as rc2,
        ):
            run = approve_definition_gate(run, 'gate', approved_indices=[0], project=self.project)
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(rc2.call_count, 2)  # both comments were addressed by the fix
        # skipped stays skipped across BOTH resume segments — exactly one row each
        for nid in ('replygate', 'replyinvalid'):
            rows = run.node_runs.filter(node_id=nid)
            self.assertEqual(rows.count(), 1, nid)
            self.assertEqual(rows.get().status, NodeRun.Status.SKIPPED, nid)

    def test_classify_without_key_fails_loudly(self):
        Connection.objects.filter(integration='anthropic').delete()
        d = self._definition()
        with _gh():
            run = run_definition(
                d, owner=self.user, project=self.project, trigger_payload={'pr_number': 8}
            )
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('Anthropic key', run.error)

    def test_classify_garbage_reply_fails_loudly(self):
        d = self._definition()
        with _gh(), patch('agentbuilder.run_builder._llm_classify_items', return_value='not json'):
            run = run_definition(
                d, owner=self.user, project=self.project, trigger_payload={'pr_number': 8}
            )
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('valid JSON', run.error)


class ReplyInvalidOnFailureTests(_FixFlowBase):
    """F3: a total invalid-reply post failure (transient GitHub outage) must NOT
    fail the run before the human reviews the already-built fix diff. replyinvalid
    carries on_failure='continue', and the fix lane is a sibling after classify,
    so continuing past the failed reply still reaches — and parks at — the fix gate."""

    def test_total_reply_failure_still_parks_the_fix_gate(self):
        run = self._parked_at_reply_gate()
        run = approve_definition_gate(run, 'replygate', approved_indices=[0], project=self.project)
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)  # launch park
        ticket = DevToolsTicket.objects.get(id=f'WF-{run.id}-1')
        ticket.status = 'in_progress'
        ticket.runner_branch = RUNNER_BRANCH
        ticket.save()
        coding = Run.objects.create(owner=self.user, project=self.project, status=Run.Status.DONE)
        RunJob.objects.create(
            run=coding,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.DONE,
        )
        # every approved invalid-reply POST fails on this resume segment
        with (
            patch.object(GitHubClient, 'compare', return_value=_COMPARE),
            patch.object(
                GitHubClient, 'reply_to_review_comment', side_effect=RuntimeError('502 from GitHub')
            ),
        ):
            resume_workflow_from_run(coding.id)
        run.refresh_from_db()
        # replyinvalid failed to post any reply...
        self.assertEqual(run.node_runs.get(node_id='replyinvalid').status, NodeRun.Status.FAILED)
        # ...but on_failure=continue routed past it, so the fix gate still parks for review
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        self.assertEqual(run.node_runs.get(node_id='gate').status, NodeRun.Status.AWAITING_APPROVAL)
