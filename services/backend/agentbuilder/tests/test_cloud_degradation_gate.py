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

This sibling: the review GATE — the human-facing half. Approving without GitHub access must
fail and leave the gate re-approvable rather than settling DONE having posted nothing; a
missing PR target must fail before a human is ever asked; and WHICH credential acted is
answered honestly, including a project with no credential REFUSING rather than borrowing the
varic-bot identity (R91/F9).
"""

from unittest.mock import patch

from ..cloud_degradation_harness import _DIFF, _REVIEW, _Base
from ..models import NodeRun, WorkflowRun
from ..rb_github import IDENTITY_CONNECTION
from ..run_builder import approve_definition_gate
from ..workflow.executor import NodeFailure


class ApproveReviewGateDegradesHonestlyTests(_Base):
    """`if conn:` with no else settled the gate DONE and finished the run DONE having posted
    NOTHING — a human clicked Approve and was shown success for a review that never reached
    GitHub. The post happens BEFORE the gate settles, so a refusal leaves it re-approvable."""

    def test_approving_without_github_access_fails_and_leaves_gate_reapprovable(self):
        self._conn('anthropic', api_key='x')
        run = self._paused()
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        with self.assertRaises(Exception) as ctx:
            approve_definition_gate(run, 'gate', approved_indices=[0], project=self.project)
        self.assertIn('no GitHub access', str(ctx.exception))
        # The gate staying AWAITING_APPROVAL *is* the recovery path: connect GitHub, approve
        # again. Nothing settled, so nothing can be double-posted either.
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        self.assertEqual(run.node_runs.get(node_id='gate').status, NodeRun.Status.AWAITING_APPROVAL)

    def test_no_pr_target_fails_the_gate_before_a_human_is_ever_asked(self):
        # A card promises that approving it puts the finding on the PR; this used to park
        # the cards anyway and refuse only at APPROVAL, after a human read every one.
        self._conn('anthropic', api_key='x')
        self._conn('github', token='ghp_x')
        with patch('agentbuilder.run_builder._review_diff', return_value=_REVIEW):
            run = self._run(self._review_wf(), {'diff': _DIFF})  # no repo, no number
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('no PR', run.error)

    def test_approving_zero_findings_posts_nothing_and_notes_it(self):
        self._conn('anthropic', api_key='x')
        self._conn('github', token='ghp_x')
        run = self._paused()
        with patch('agentbuilder.integrations.github.GitHubClient.create_review') as cr:
            run = approve_definition_gate(run, 'gate', approved_indices=[], project=self.project)
        cr.assert_not_called()
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.REJECTED)
        self.assertIn(
            'nothing was posted', run.node_runs.get(node_id='gate').outputs['note'].lower()
        )


class ProjectCredentialFallbackTests(_Base):
    """The definition path resolved GitHub ONLY via an agentbuilder Connection row, which is
    created by exactly two things: the manual Integrations endpoint and Slack OAuth. A project
    that supplied GitHub credentials at CREATION time has them in ProjectCredential — so it
    silently skipped the read AND silently posted nothing on approve. NO Connection row is
    created in either test below."""

    def test_read_uses_the_projects_own_credential_when_there_is_no_connection(self):
        self._credential()
        with patch('agentbuilder.integrations.github.GitHubClient.get_pr_diff', return_value=_DIFF):
            run = self._run(
                self._read_wf({'integration': 'github', 'capability': 'pr.diff'}), {'pr_number': 8}
            )
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(run.node_runs.get(node_id='read').outputs['diff'], _DIFF)

    def test_approve_posts_via_the_projects_own_credential(self):
        self._credential()
        self._conn('anthropic', api_key='x')
        run = self._paused()
        with patch(
            'agentbuilder.integrations.github.GitHubClient.create_review', return_value={'id': 1}
        ) as cr:
            approve_definition_gate(run, 'gate', approved_indices=[0], project=self.project)
        cr.assert_called_once()


class PostedAsIdentityTests(_Base):
    """R91/F9: `_github_connector`'s fallback to `_github_token` means a project with NO credential
    REFUSES rather than borrowing the varic-bot identity. A review carries a name; posting
    under one the user did not choose is worse than an error, because the wrong name is public
    before anyone notices."""

    def test_a_project_with_its_own_credential_posts_as_itself(self):
        self._credential()
        self._conn('anthropic', api_key='x')
        run = self._paused()
        with patch(
            'agentbuilder.integrations.github.GitHubClient.create_review', return_value={'id': 1}
        ):
            approve_definition_gate(run, 'gate', approved_indices=[0], project=self.project)
        run.refresh_from_db()
        # "connection", not "account": the project's own credential is a connection row
        # since Step 6b. What `posted_as` must distinguish — the project versus the shared
        # bot — is unchanged, and the sibling test below is the one that pins it.
        self.assertEqual(
            run.node_runs.get(node_id='gate').outputs['posted_as'], IDENTITY_CONNECTION
        )

    def test_a_project_with_no_credential_refuses_instead_of_borrowing_the_bot(self):
        """'account' (the default) must never silently become varic-bot."""
        self._conn('anthropic', api_key='x')
        run = self._paused()
        with (
            self.settings(VARIC_GITHUB_BOT_TOKEN='ghp_bot'),
            patch(
                'agentbuilder.integrations.github.GitHubClient.create_review',
                return_value={'id': 1},
            ) as posted,
        ):
            with self.assertRaises(NodeFailure):
                approve_definition_gate(run, 'gate', approved_indices=[0], project=self.project)
        posted.assert_not_called()
        run.refresh_from_db()
        # the gate stays approvable so the fix is connect-then-approve, not re-run
        self.assertEqual(run.node_runs.get(node_id='gate').status, NodeRun.Status.AWAITING_APPROVAL)


class BotChoiceRefusalNamesTheSettingTests(_Base):
    """A project set to post as varic-bot with no bot signed in is refused; the sentence must
    send the person to Settings → Reviews, not to "Connect GitHub" (R92)."""

    def test_the_refusal_names_the_reviews_setting(self):
        self._conn('anthropic', api_key='x')
        run = self._paused()
        self.project.review_identity = 'bot'
        self.project.save(update_fields=['review_identity'])
        with self.assertRaises(Exception) as ctx:
            approve_definition_gate(run, 'gate', approved_indices=[0], project=self.project)
        self.assertIn('Settings → Reviews', str(ctx.exception))
        self.assertNotIn('no GitHub access', str(ctx.exception))
