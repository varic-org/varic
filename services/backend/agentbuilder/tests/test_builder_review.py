"""Builder path: a `review` agent fed a PR diff → structured findings → per-finding
gate → approve posts ONE GitHub review. The LLM review and the GitHub call are
patched so the test is hermetic (no key, no network)."""

import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from devtools.factories import builtin_harness, workspace_for
from devtools.models import Project

from ..models import Connection, Skill, WorkflowDefinition, WorkflowRun
from ..review import Finding, ReviewResult
from ..run_builder import approve_definition_gate, run_definition

_DIFF = '--- a/v.py\n+++ b/v.py\n@@ -1,2 +1,3 @@\n a\n b\n+c\n'

_REVIEW = ReviewResult(
    summary='2 issues',
    findings=[
        Finding(body='IDOR', path='v.py', line=3, severity='critical'),  # inline (line in diff)
        Finding(body='no test', severity='warning'),  # summary (no line)
    ],
)


class _Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create(username='dev')
        self.project = Project.objects.create(
            name='varic',
            owner=self.user,
            github_repo='o/r',
            harness=builtin_harness('claude'),
            workspace=workspace_for(self.user),
        )
        # keys/connections the executors look up (values are dummies; calls are patched)
        Connection.objects.create(
            project=self.project,
            owner=self.user,
            integration='anthropic',
            name='a',
            secret_config={'api_key': 'x'},
        )
        Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='github',
            name='g',
            secret_config={'token': 'ghp_x'},
        )
        # A step reviews because its SKILL declares it returns findings — not because a
        # `diff` key happened to arrive (BLOCKER-0). These fixtures used to lean on the
        # sniff: `skills: '[]'` plus a diff was enough. Selecting a declaring skill is
        # what a real graph does, so the fixture now does it too.
        self.lens = Skill.objects.create(
            project=self.project,
            owner=self.user,
            name='Lens',
            body='review it',
            returns=['findings[]', 'file', 'line:number', 'severity:critical|warning|info'],
        )

    def _definition(self):
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='review-wf',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                {
                    'id': 'review',
                    'type': 'agent',
                    'config': {'cfg': {'skills': json.dumps([self.lens.id])}},
                },
                {'id': 'gate', 'type': 'gate', 'config': {'cfg': {}}},
            ],
            edges=[
                {'source': 'start', 'target': 'review'},
                {'source': 'review', 'target': 'gate'},
            ],
        )

    def _paused(self):
        d = self._definition()
        with patch('agentbuilder.run_builder._review_diff', return_value=_REVIEW):
            run = run_definition(
                d,
                owner=self.user,
                project=self.project,
                trigger_payload={'diff': _DIFF, 'repo': 'o/r', 'number': 42},
            )
        return run


class GateProposalTests(_Base):
    def test_review_pauses_with_one_proposal_per_finding(self):
        run = self._paused()
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        gate = run.node_runs.get(node_id='gate')
        proposals = gate.outputs['proposals']
        self.assertEqual(len(proposals), 2)
        self.assertTrue(all(p['kind'] == 'review_finding' for p in proposals))
        self.assertEqual(proposals[0]['severity'], 'critical')
        self.assertEqual((proposals[0]['path'], proposals[0]['line']), ('v.py', 3))
        self.assertIn('v.py:3', proposals[0]['summary'])


class ApproveReviewTests(_Base):
    def test_approving_posts_one_review_inline_plus_summary(self):
        run = self._paused()
        with patch(
            'agentbuilder.integrations.github.GitHubClient.create_review',
            return_value={'id': 1, 'state': 'CHANGES_REQUESTED'},
        ) as cr:
            run = approve_definition_gate(
                run, 'gate', approved_indices=[0, 1], project=self.project
            )
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        cr.assert_called_once()
        _, kwargs = cr.call_args
        self.assertEqual(kwargs['event'], 'REQUEST_CHANGES')  # critical present
        self.assertEqual(len(kwargs['comments']), 1)  # only the in-diff finding
        self.assertEqual(kwargs['comments'][0]['path'], 'v.py')
        self.assertIn('no test', kwargs['body'])  # off-diff finding → summary

    def test_verdict_override(self):
        run = self._paused()
        with patch(
            'agentbuilder.integrations.github.GitHubClient.create_review', return_value={'id': 1}
        ) as cr:
            approve_definition_gate(
                run, 'gate', approved_indices=[0, 1], project=self.project, verdict='approve'
            )
        self.assertEqual(cr.call_args.kwargs['event'], 'APPROVE')

    def test_rejecting_all_posts_nothing_and_settles_rejected(self):
        run = self._paused()
        with patch('agentbuilder.integrations.github.GitHubClient.create_review') as cr:
            run = approve_definition_gate(run, 'gate', approved_indices=[], project=self.project)
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.REJECTED)
        cr.assert_not_called()

    def test_subset_reviews_only_approved(self):
        run = self._paused()
        with patch(
            'agentbuilder.integrations.github.GitHubClient.create_review', return_value={'id': 1}
        ) as cr:
            approve_definition_gate(run, 'gate', approved_indices=[1], project=self.project)
        # index 1 = the no-line 'no test' finding → summary only, no inline comments
        self.assertFalse(cr.call_args.kwargs['comments'])  # None/[] at the connector boundary
        self.assertIn('no test', cr.call_args.kwargs['body'])
