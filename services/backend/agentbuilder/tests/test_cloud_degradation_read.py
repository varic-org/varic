"""The CLOUD PR-review path degrading HONESTLY (R12/R91).

Every degradation must be VISIBLE: either a FAILED node carrying an actionable message, or a
`note` in the node's `outputs` (which the run panel renders). `ctx.trace` does NOT count —
`_node_run_row` never exposes it, and that is exactly how a completely broken cloud run showed
four green nodes and posted nothing to the PR.

Mirrors services/orchestrator/tests/test_workflow_pr_review_*.py. The local engine shipped these
fixes first (#381), so for THIS path local is authoritative and the cloud is the mirror — an
inversion of the usual rule that the backend wins. Keep the two in lockstep.

R1 (docs/BUILDING_SMART_FEATURES.md): the review model is FAKED in every test here. This proves
the plumbing and the degradation wiring. It proves NOTHING about whether a real review is any
good, and must never be quoted as if it did.

This sibling: the READ and AGENT lanes. A read that was genuinely attempted and could not
complete FAILS; an unsupported capability still passes through green on purpose; a review
agent with no key or a dead model FAILS; and the free-form Slack-lane agent deliberately
does NOT fail — it degrades with a note, because total silence in the thread after "On it"
is worse than a stub.
"""

from unittest.mock import patch

from ..cloud_degradation_harness import _CLEAN, _DIFF, _Base
from ..models import NodeRun, WorkflowDefinition, WorkflowRun


class ReadDegradesHonestlyTests(_Base):
    """A read that was genuinely ATTEMPTED and could not complete FAILS. The 'not executable
    yet' passthrough for UNSUPPORTED capabilities is a deliberate product state, asserted
    unchanged at the bottom."""

    def test_pr_diff_without_repo_or_access_fails(self):
        self.project.github_repo = ''
        self.project.save(update_fields=['github_repo'])
        run = self._run(
            self._read_wf({'integration': 'github', 'capability': 'pr.diff'}), {'pr_number': 8}
        )
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('Nothing was read', run.error)

    def test_pr_diff_without_pr_number_fails(self):
        self._conn('github', token='ghp_x')
        run = self._run(
            self._read_wf({'integration': 'github', 'capability': 'pr.diff'}), {'via': 'test-run'}
        )
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('no PR number', run.error)

    def test_empty_diff_fails(self):
        # An empty diff is not merely useless: AgentExec's review branch gates on `if diff`,
        # so '' silently demoted the whole review to a free-form agent rambling over nothing.
        self._conn('github', token='ghp_x')
        with patch('agentbuilder.integrations.github.GitHubClient.get_pr_diff', return_value='   '):
            run = self._run(
                self._read_wf({'integration': 'github', 'capability': 'pr.diff'}), {'pr_number': 8}
            )
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('empty diff', run.error)

    def test_pr_comments_without_repo_or_access_fails(self):
        self.project.github_repo = ''
        self.project.save(update_fields=['github_repo'])
        run = self._run(
            self._read_wf({'integration': 'github', 'capability': 'pr.comments'}), {'pr_number': 8}
        )
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('Nothing was read', run.error)

    def test_unsupported_capability_still_passes_through_green(self):
        # DELIBERATE product state ("not executable yet"), and the tripwire proving the change
        # did not widen past the integration != 'github' guard. test_comment_fix_classify's 'onbad' node
        # depends on exactly this.
        run = self._run(self._read_wf({'capability': 'later'}), {'x': 1})
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(run.node_runs.get(node_id='read').status, NodeRun.Status.DONE)

    def test_a_read_that_names_nothing_to_read_fails(self):
        run = self._run(self._read_wf({}), {'x': 1})
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('this read step is not set up', run.error)


class AgentReviewDegradesHonestlyTests(_Base):
    """A review that did not happen must not present as a review that found nothing."""

    def test_review_without_anthropic_key_fails(self):
        with patch('agentbuilder.run_builder._anthropic_key', return_value=None):
            run = self._run(self._review_wf(), {'diff': _DIFF, 'repo': 'o/r', 'number': 42})
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('No Anthropic key', run.error)
        self.assertIn('Nothing was posted to the PR', run.error)

    def test_review_model_error_fails(self):
        self._conn('anthropic', api_key='x')
        with patch('agentbuilder.run_builder._review_diff', side_effect=RuntimeError('overloaded')):
            run = self._run(self._review_wf(), {'diff': _DIFF, 'repo': 'o/r', 'number': 42})
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('could not review this diff', run.error)

    def test_clean_pr_notes_no_issues_on_both_review_node_and_gate(self):
        # A clean PR is a RESULT, not a no-op — without the note it is indistinguishable from
        # a step that quietly did nothing.
        self._conn('anthropic', api_key='x')
        run = self._paused(review=_CLEAN)
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertIn('no issues', run.node_runs.get(node_id='review').outputs['note'])
        gate = run.node_runs.get(node_id='gate').outputs
        self.assertEqual(gate['proposals'], [])
        self.assertIn('no issues', gate['note'])


class FreeFormAgentStillDegradesTests(_Base):
    """NARROWER THAN THE REVIEW BRANCH ON PURPOSE.

    A free-form agent node has no on_failure route of its own, so failing it would trade a
    junk reply for no reply at all. So these keep degrading; they say so in `outputs`
    instead of only in the trace."""

    def _agent_wf(self):
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='agent-wf',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                {'id': 'say', 'type': 'agent', 'config': {'cfg': {'skills': '[]'}}},
            ],
            edges=[{'source': 'start', 'target': 'say'}],
        )

    def test_free_form_model_error_continues_with_a_visible_note(self):
        self._conn('anthropic', api_key='x')
        with patch('agentbuilder.run_builder._run_agent', side_effect=RuntimeError('overloaded')):
            run = self._run(self._agent_wf(), {'text': 'hello'})
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        say = run.node_runs.get(node_id='say')
        self.assertEqual(say.status, NodeRun.Status.DONE)
        self.assertTrue(say.outputs['stub'])
        self.assertIn('could not run', say.outputs['note'])

    def test_free_form_without_key_fails_by_name(self):
        # No key for the AI it chose: a refusal is a failed step with its sentence (B5/R251),
        # never a green stub — the run's on_failure routing is how a lane stays un-silent.
        with patch('agentbuilder.run_builder._anthropic_key', return_value=None):
            run = self._run(self._agent_wf(), {'text': 'hello'})
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('No Anthropic key', run.error)
