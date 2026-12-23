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

This sibling: the two explicit ACTION nodes, `post_review` and `post_comment` — the twins of
the gate path and the last places the R12 defect stayed live after #381. Each did its own
`Connection.objects.filter(...).first()` and answered a miss with a GREEN `{'posted': False}`,
so a project holding its credentials in ProjectCredential posted nothing and reported success.
"""

from unittest.mock import patch

from ..cloud_degradation_harness import _DIFF, _Base
from ..models import NodeRun, WorkflowDefinition, WorkflowRun
from ..run_builder import approve_definition_gate


class PostReviewActionDegradesHonestlyTests(_Base):
    """The `post_review` ACTION node — the explicit twin of the gate path, and the LAST
    place the R12 defect was still live after #381.

    It did its own `Connection.objects.filter(...).first()` and, finding none, returned
    `{'posted': False, 'note': ...}` — a GREEN DONE node for a WRITE that never happened.
    A project that supplied GitHub credentials at CREATION time keeps them in
    ProjectCredential and has no Connection row at all, so the common case posted nothing
    and reported success. The local twin already raised."""

    def _action_wf(self, cfg=None):
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='post-wf',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                {
                    'id': 'post',
                    'type': 'action',
                    'config': {
                        'cfg': dict(
                            {'integration': 'github', 'capability': 'post_review'}, **(cfg or {})
                        )
                    },
                },
            ],
            edges=[{'source': 'start', 'target': 'post'}],
        )

    _PAYLOAD = {
        'repo': 'o/r',
        'number': 42,
        'diff': _DIFF,
        'findings': [{'body': 'IDOR', 'path': 'v.py', 'line': 3, 'severity': 'critical'}],
    }

    def _post(self, payload=None, cfg=None):
        with patch(
            'agentbuilder.integrations.github.GitHubClient.create_review',
            return_value={'html_url': 'https://github.com/o/r/pull/42#r1'},
        ) as cr:
            run = self._run(self._action_wf(cfg), self._PAYLOAD if payload is None else payload)
        return run, cr

    def test_no_github_access_fails_instead_of_a_green_unposted_node(self):
        run, cr = self._post()
        node = run.node_runs.get(node_id='post')
        self.assertEqual(node.status, NodeRun.Status.FAILED)
        self.assertIn('no GitHub access', node.error)
        cr.assert_not_called()
        # and the badge the run panel renders is present
        self.assertEqual(node.outputs['error']['kind'], 'infra')

    def test_posts_via_the_projects_own_credential_when_there_is_no_connection(self):
        """THE fix: no Connection row, credentials in ProjectCredential — this used to be
        the silent `{'posted': False}` green node."""
        self._credential()
        run, cr = self._post()
        node = run.node_runs.get(node_id='post')
        self.assertEqual(node.status, NodeRun.Status.DONE, node.error)
        cr.assert_called_once()
        self.assertIs(node.outputs['posted'], True)

    def test_missing_pr_target_fails(self):
        self._credential()
        run, cr = self._post(payload={'diff': _DIFF, 'findings': self._PAYLOAD['findings']})
        node = run.node_runs.get(node_id='post')
        self.assertEqual(node.status, NodeRun.Status.FAILED)
        self.assertIn('no repo or PR number', node.error)
        cr.assert_not_called()

    def test_an_action_that_names_nothing_to_do_fails(self):
        self._credential()
        run, cr = self._post(cfg={'capability': ''})
        node = run.node_runs.get(node_id='post')
        self.assertEqual(node.status, NodeRun.Status.FAILED)
        self.assertIn('this action step is not set up', node.error)
        cr.assert_not_called()

    def test_repo_falls_back_to_the_projects_own_repo(self):
        """Cloud's `project.github_repo` is PER-PROJECT, so unlike the local Store's
        machine-global one it needs no ambiguity guard."""
        self._credential()
        run, cr = self._post(
            payload={'number': 42, 'diff': _DIFF, 'findings': self._PAYLOAD['findings']}
        )
        self.assertEqual(run.node_runs.get(node_id='post').status, NodeRun.Status.DONE)
        self.assertEqual(cr.call_args[0][0], 'o/r')

    def test_zero_findings_posts_nothing_and_says_so(self):
        self._credential()
        run, cr = self._post(payload={'repo': 'o/r', 'number': 42, 'diff': _DIFF, 'findings': []})
        node = run.node_runs.get(node_id='post')
        self.assertEqual(node.status, NodeRun.Status.DONE)
        cr.assert_not_called()
        self.assertIs(node.outputs['posted'], False)
        self.assertIn('nothing was posted', node.outputs['note'].lower())

    def test_a_successful_post_reports_who_it_posted_as(self):
        """Varic or the connected account: the step says which, so nobody has to open the
        pull request to find out."""
        self._credential()
        run, _ = self._post()
        self.assertIn('posted_as', run.node_runs.get(node_id='post').outputs)


class PostCommentActionDegradesHonestlyTests(_Base):
    """The `post_comment` ACTION node — the same R12 defect as its `post_review` twin
    above, which survived the #381 sweep because that sweep only covered the review path.

    It demanded `connection` AND `repo` AND `number` all set explicitly on the node, and
    answered a miss with a GREEN `{'posted': False}`. Two ways that bit:

      * a project whose GitHub credentials were supplied at CREATION time keeps them in
        ProjectCredential and has NO Connection row, so `cid` could never be satisfied
        and the node silently posted nothing, forever, while reporting success;
      * repo/number are meant to arrive from the trigger, so a node left on its blank
        defaults — the normal state — looked configured and threw the comment away.

    R1 (docs/BUILDING_SMART_FEATURES.md): GitHub is FAKED here. This proves the
    resolution and degradation wiring only; it says nothing about a real comment landing.
    """

    def _action_wf(self, cfg=None):
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='comment-wf',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                {
                    'id': 'post',
                    'type': 'action',
                    'config': {
                        'cfg': dict(
                            {'integration': 'github', 'capability': 'post_comment'}, **(cfg or {})
                        )
                    },
                },
            ],
            edges=[{'source': 'start', 'target': 'post'}],
        )

    _PAYLOAD = {'repo': 'o/r', 'number': 42, 'text': 'Hello.'}

    def _post(self, payload=None, cfg=None):
        with patch(
            'agentbuilder.integrations.github.GitHubClient.post_pr_comment',
            return_value={'html_url': 'https://github.com/o/r/pull/42#c1'},
        ) as cc:
            run = self._run(self._action_wf(cfg), self._PAYLOAD if payload is None else payload)
        return run, cc

    def test_no_github_access_fails_instead_of_a_green_unposted_node(self):
        run, cc = self._post()
        node = run.node_runs.get(node_id='post')
        self.assertEqual(node.status, NodeRun.Status.FAILED)
        self.assertIn('no GitHub access', node.error)
        cc.assert_not_called()
        self.assertEqual(node.outputs['error']['kind'], 'infra')

    def test_posts_via_the_projects_own_credential_when_there_is_no_connection(self):
        """THE fix: credentials in ProjectCredential and no Connection row — the case
        that used to be a silent green `{'posted': False}` for every single run."""
        self._credential()
        run, cc = self._post()
        node = run.node_runs.get(node_id='post')
        self.assertEqual(node.status, NodeRun.Status.DONE, node.error)
        cc.assert_called_once()
        self.assertIs(node.outputs['posted'], True)

    def test_missing_pr_target_fails(self):
        self._credential()
        run, cc = self._post(payload={})
        node = run.node_runs.get(node_id='post')
        self.assertEqual(node.status, NodeRun.Status.FAILED)
        self.assertIn('no repo or PR/issue number', node.error)
        cc.assert_not_called()

    def test_repo_falls_back_to_the_projects_own_repo(self):
        """Blank repo is the NORMAL state for this node — it is meant to come from the
        trigger, and failing that from the project. Cloud's `github_repo` is per-project,
        so unlike local's machine-global one it needs no ambiguity guard."""
        self._credential()
        run, cc = self._post(payload={'number': 42, 'text': 'Hello.'})
        self.assertEqual(run.node_runs.get(node_id='post').status, NodeRun.Status.DONE)
        self.assertEqual(cc.call_args[0][0], 'o/r')

    def test_number_comes_from_the_trigger_payload(self):
        """A webhook trigger publishes `pr_number`, not `number`."""
        self._credential()
        run, cc = self._post(payload={'repo': 'o/r', 'pr_number': 7, 'text': 'Hello.'})
        self.assertEqual(run.node_runs.get(node_id='post').status, NodeRun.Status.DONE)
        self.assertEqual(cc.call_args[0][1], 7)

    def test_a_blank_body_with_no_text_before_it_fails_and_posts_nothing(self):
        self._credential()
        run, cc = self._post(payload={'repo': 'o/r', 'number': 42, 'rows': [{'id': 1}]})
        node = run.node_runs.get(node_id='post')
        self.assertEqual(node.status, NodeRun.Status.FAILED)
        self.assertIn('its body is empty', node.error)
        cc.assert_not_called()


class ReviewTemplateRunsAsBuiltTests(_Base):
    """The builder's "Review others' PRs" template, stored as the canvas builds it and never
    opened: it reads the diff, waits at the gate, and posts the agent's words on the PR the
    trigger named — the step before the comment is the gate, which carries neither."""

    def _template(self):
        def node(node_id, kind, **cfg):
            return {'id': node_id, 'type': kind, 'config': {'label': node_id, 'cfg': cfg}}

        ids = ['n1', 'n2', 'n3', 'n4', 'n5']
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='template',
            nodes=[
                node('n1', 'trigger', trigger='pr.opened'),
                node('n2', 'read', integration='github', capability='pr.diff'),
                node('n3', 'agent', model='tier:best'),
                node('n4', 'gate'),
                node('n5', 'action', integration='github', capability='post_comment'),
            ],
            edges=[{'source': a, 'target': b} for a, b in zip(ids, ids[1:], strict=False)],
        )

    def test_it_waits_at_the_gate_then_posts_the_review(self):
        self._conn('anthropic', api_key='x')
        self._credential()
        github = 'agentbuilder.integrations.github.GitHubClient'
        with (
            patch(f'{github}.get_pr_diff', return_value=_DIFF),
            patch('agentbuilder.run_builder._run_agent', return_value='Looks right.'),
            patch(f'{github}.post_pr_comment', return_value={'html_url': 'u'}) as post,
        ):
            run = self._run(self._template(), {'pr_number': 7})
            self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL, run.error)
            post.assert_not_called()
            run = approve_definition_gate(run, 'n4', approved_indices=[0], project=self.project)
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE, run.error)
        self.assertEqual(post.call_args[0][:3], ('o/r', 7, 'Looks right.'))
