"""R41 end to end: fetch -> classify -(invalid)-> replygate -> replyinvalid, and
-(critical|major|minor)-> fix -> gate(the real fix diff) -> land -> reply-addressed.

The pauses serialize — the reply gate parks first, then the launch, then the fix gate —
and approval is the ONLY path commits reach the PR branch: rejection, conflict, an empty
merge and an out-of-range approval each leave the PR untouched and never reply."""

import json
from unittest.mock import patch

from devtools.models import DevToolsTicket

from ..comment_fix_harness import _CLASSIFY_ALL_VALID, C1, _FixFlowBase
from ..integrations.github import GitHubClient, GitHubMergeConflict
from ..models import NodeRun, WorkflowRun
from ..run_builder import approve_definition_gate


class FullFlowTests(_FixFlowBase):
    """The whole seeded graph: fetch → classify ─(invalid)→ replygate → replyinvalid
    and ─(valid)→ fix → gate(fix_diff) → land → reply-addressed. Pauses serialize:
    replygate parks first, then the launch, then the fix gate."""

    def test_reply_gate_parks_first_with_proposed_replies(self):
        run = self._parked_at_reply_gate()
        gate = run.node_runs.get(node_id='replygate')
        self.assertEqual(gate.status, NodeRun.Status.AWAITING_APPROVAL)
        proposals = gate.outputs['proposals']
        self.assertEqual(len(proposals), 1)
        p = proposals[0]
        self.assertEqual(p['kind'], 'reply_proposal')
        self.assertEqual(p['capability'], 'reply_comment')
        self.assertEqual(p['comment']['id'], 102)
        self.assertEqual(p['comment']['body'], 'rename this')
        self.assertEqual(p['reply'], 'Renaming is out of scope here.')
        self.assertEqual(p['params'], {'repo': 'o/r', 'pr_number': 8, 'comment_id': 102})
        # no ticket yet — the coding run launches only after this gate settles
        self.assertFalse(DevToolsTicket.objects.exists())

    def test_reply_gate_approval_launches_fix_with_bound_objective(self):
        run = self._parked_at_reply_gate()
        run = approve_definition_gate(run, 'replygate', approved_indices=[0], project=self.project)
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        ticket = DevToolsTicket.objects.get(id=f'WF-{run.id}-1')
        # objective bound from {{ classify.groups_text.* }} — severity-ordered
        # renderings of the classified groups, no distill node
        self.assertIn('Critical:', ticket.what_to_do)
        self.assertIn('null check', ticket.what_to_do)  # the critical comment
        self.assertNotIn('rename this', ticket.what_to_do)  # the invalid one stays out
        session = ticket.stream
        self.assertEqual(session.delivery_mode, 'branch')
        self.assertEqual(session.delivery_base_branch, 'feature-x')

    def test_approved_invalid_reply_posts_before_the_fix_gate(self):
        """The invalid-path reply posts on the coding run's resume — before the fix
        gate settles, so a later fix rejection can't kill an approved reply."""
        run, _, _, rc = self._parked_at_fix_gate()
        self.assertEqual(rc.call_count, 1)
        call = rc.call_args_list[0]
        self.assertEqual(call.args[2], 102)
        self.assertEqual(call.args[3], 'Renaming is out of scope here.')
        self.assertEqual(run.node_runs.get(node_id='replyinvalid').outputs['replied'], 1)

    def test_reply_gate_zero_approvals_is_not_a_run_rejection(self):
        """Skipping every proposed reply must not kill the sibling fix path — the
        run continues to the launch park; the reply node later posts nothing."""
        run = self._parked_at_reply_gate()
        run = approve_definition_gate(run, 'replygate', approved_indices=[], project=self.project)
        run.refresh_from_db()
        self.assertEqual(
            run.status, WorkflowRun.Status.AWAITING_APPROVAL
        )  # launch park, not REJECTED
        run, _, _, rc = self._complete_coding_run(run)
        rc.assert_not_called()
        out = run.node_runs.get(node_id='replyinvalid').outputs
        self.assertEqual(out['replied'], 0)
        self.assertIn('no replies approved', out['note'])

    def test_gate_parks_with_the_real_fix_diff(self):
        run, ticket, cmp, _ = self._parked_at_fix_gate()
        # branch mode + no pr_url is a SUCCESS (no false delivery failure)
        self.assertEqual(run.node_runs.get(node_id='fix').status, NodeRun.Status.DONE)
        gate = run.node_runs.get(node_id='gate')
        self.assertEqual(gate.status, NodeRun.Status.AWAITING_APPROVAL)
        proposals = gate.outputs['proposals']
        self.assertEqual(len(proposals), 1)
        p = proposals[0]
        self.assertEqual(p['kind'], 'fix_diff')
        self.assertEqual(p['capability'], 'land_fix')
        self.assertEqual(p['blast_radius'], 'destructive')
        self.assertEqual(p['target'], {'repo': 'o/r', 'pr_number': 8, 'head_branch': 'feature-x'})
        self.assertEqual(p['staging_branch'], ticket.runner_branch)
        self.assertEqual(p['compare']['additions'], 2)
        self.assertEqual(p['compare']['deletions'], 1)
        self.assertEqual(p['compare']['files'][0]['filename'], 'a.py')
        self.assertEqual(p['compare']['commits'][0]['message'], 'fix: null check')
        self.assertFalse(p['compare']['truncated'])
        # the card shows the non-invalid groups only, label-tagged
        self.assertEqual(
            p['comments'], [{**C1, 'label': 'critical', 'reason': 'Null deref is real.'}]
        )
        # compared PR-head...staging
        cmp.assert_called_once_with('o/r', 'feature-x', ticket.runner_branch)

    def test_approval_lands_then_replies_to_valid_only(self):
        run, ticket, _, _ = self._parked_at_fix_gate()
        staging = ticket.runner_branch
        with (
            patch.object(GitHubClient, 'merge_branches', return_value={'sha': 'mergesha'}) as mb,
            patch.object(GitHubClient, 'reply_to_review_comment', return_value={'id': 1}) as rc,
        ):
            run = approve_definition_gate(run, 'gate', approved_indices=[0], project=self.project)
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        mb.assert_called_once_with(
            'o/r', 'feature-x', staging, f'Apply review fixes from {staging}'
        )
        land = run.node_runs.get(node_id='land')
        self.assertEqual(land.outputs['landed'], True)
        self.assertEqual(land.outputs['merge_sha'], 'mergesha')
        # the addressed reply goes ONLY to the valid comment (101), not the invalid one
        self.assertEqual(rc.call_count, 1)
        self.assertEqual(rc.call_args_list[0].args[2], 101)
        self.assertIn('https://github.com/o/r/pull/8', rc.call_args_list[0].args[3])
        self.assertEqual(run.node_runs.get(node_id='reply').outputs['replied'], 1)

    def test_card_orders_groups_by_option_order(self):
        """102 critical + 101 minor: the fix card lists the critical comment FIRST
        even though it was fetched second — ordering comes from the classify
        node's option order (critical → major → minor), not fetch order."""
        raw = json.dumps(
            {
                'items': [
                    {'index': 0, 'label': 'minor', 'reason': 'Cheap.'},
                    {'index': 1, 'label': 'critical', 'reason': 'Bad.'},
                ]
            }
        )
        run = self._run(classify_raw=raw)  # all valid → parks at the launch
        run, _, _, _ = self._complete_coding_run(run)
        p = run.node_runs.get(node_id='gate').outputs['proposals'][0]
        self.assertEqual([c['id'] for c in p['comments']], [102, 101])

    def test_rejection_leaves_the_pr_untouched(self):
        run, _, _, _ = self._parked_at_fix_gate()
        with (
            patch.object(GitHubClient, 'merge_branches') as mb,
            patch.object(GitHubClient, 'reply_to_review_comment') as rc,
        ):
            run = approve_definition_gate(run, 'gate', approved_indices=[], project=self.project)
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.REJECTED)
        mb.assert_not_called()
        rc.assert_not_called()
        self.assertFalse(
            run.node_runs.filter(node_id='land').exclude(status=NodeRun.Status.SKIPPED).exists()
        )

    def test_merge_conflict_fails_honestly_and_never_replies(self):
        run, _, _, _ = self._parked_at_fix_gate()
        with (
            patch.object(
                GitHubClient, 'merge_branches', side_effect=GitHubMergeConflict('conflict')
            ) as mb,
            patch.object(GitHubClient, 'reply_to_review_comment') as rc,
        ):
            run = approve_definition_gate(run, 'gate', approved_indices=[0], project=self.project)
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('re-run the workflow', run.error)
        mb.assert_called_once()
        rc.assert_not_called()
        land = run.node_runs.get(node_id='land')
        self.assertEqual(land.status, NodeRun.Status.FAILED)
        # structured error kind → the run panel shows the DELIVERY badge + remedy line
        self.assertEqual(land.outputs['error']['kind'], 'delivery')
        self.assertFalse(run.node_runs.filter(node_id='reply').exists())

    def test_empty_merge_204_fails_and_never_replies(self):
        """merge 204 = the PR head already contains staging (zero new commits) — THIS
        run landed nothing, so replying 'Addressed…' would be a lie. Node fails."""
        run, _, _, _ = self._parked_at_fix_gate()
        with (
            patch.object(
                GitHubClient, 'merge_branches', return_value={'sha': None, 'merged': False}
            ) as mb,
            patch.object(GitHubClient, 'reply_to_review_comment') as rc,
        ):
            run = approve_definition_gate(run, 'gate', approved_indices=[0], project=self.project)
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('nothing landed', run.error)
        mb.assert_called_once()
        rc.assert_not_called()
        land = run.node_runs.get(node_id='land')
        self.assertEqual(land.status, NodeRun.Status.FAILED)
        self.assertEqual(land.outputs['error']['kind'], 'delivery')
        self.assertFalse(run.node_runs.filter(node_id='reply').exists())

    def test_out_of_range_approval_never_lands(self):
        """approved_indices past the proposal list (e.g. [5]) approves NOTHING —
        the land node's guard fails the node; no merge, no replies."""
        run, _, _, _ = self._parked_at_fix_gate()
        with (
            patch.object(GitHubClient, 'merge_branches') as mb,
            patch.object(GitHubClient, 'reply_to_review_comment') as rc,
        ):
            run = approve_definition_gate(run, 'gate', approved_indices=[5], project=self.project)
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('not approved', run.error)
        mb.assert_not_called()
        rc.assert_not_called()
        self.assertEqual(run.node_runs.get(node_id='land').status, NodeRun.Status.FAILED)
        self.assertFalse(run.node_runs.filter(node_id='reply').exists())

    def test_partial_reply_failure_is_surfaced_in_outputs(self):
        """One addressed reply fails, one posts → node stays DONE (best-effort) but
        the outputs carry the REAL replied/failed split the banner renders. Uses the
        all-valid classification (two addressed comments; the reply path is skipped)."""
        run = self._run(classify_raw=_CLASSIFY_ALL_VALID)  # parks at the launch directly
        run, _, _, _ = self._complete_coding_run(run)
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        with (
            patch.object(GitHubClient, 'merge_branches', return_value={'sha': 'mergesha'}),
            patch.object(
                GitHubClient,
                'reply_to_review_comment',
                side_effect=[RuntimeError('boom'), {'id': 2}],
            ),
        ):
            run = approve_definition_gate(run, 'gate', approved_indices=[0], project=self.project)
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        out = run.node_runs.get(node_id='reply').outputs
        self.assertEqual(out['replied'], 1)
        self.assertEqual(out['failed'], 1)
        self.assertEqual(len(out['errors']), 1)
