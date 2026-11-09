"""The review gate's run-wide RESCAN, and what it is allowed to call a finding (cloud).

Twin of orchestrator/tests/test_workflow_gate_rescan.py. When nothing review-shaped
arrives on the gate's wire it rescans every node output on the run — a scan with no
provenance, over outputs that hold the run's INPUT as well as its product. A fetched PR
comment (`list_review_comments` publishes id/user/path/line/body/html_url) is
finding-SHAPED, so a fix run turned its own 3 comments into 3 review cards for a PR the
target could not name (the fetch publishes `pr_number`, not `number`) — and approving one
raised "no PR to post it to", after a human had already read every card.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase

from agentbuilder.contracts import NodeContext
from agentbuilder.findings import collect_findings
from agentbuilder.models import NodeRun, WorkflowRun
from agentbuilder.run_builder import GateExec, approve_definition_gate
from agentbuilder.workflow.executor import NodeFailure, PauseSignal
from devtools.models import Project

# EXACTLY what github_client.list_review_comments returns, per comment.
_COMMENTS = [
    {
        'id': 900 + n,
        'user': 'reviewer',
        'path': f'src/mod{n}.py',
        'line': 10 + n,
        'body': f'this branch never runs when x is empty ({n})',
        'html_url': f'https://github.com/o/r/pull/8#discussion_r{900 + n}',
    }
    for n in range(3)
]

_FETCH_OUT = {
    'comments': _COMMENTS,
    'count': 3,
    'repo': 'o/r',
    'pr_number': 8,
    'head_branch': 'feat/thing',
}
_CLASSIFY_OUT = {
    'groups': {'invalid': [_COMMENTS[0]], 'code': _COMMENTS[1:]},
    'group_order': ['code', 'invalid'],
}
_LAUNCH_OUT = {'ticket_id': 12, 'run_status': 'done', 'branch': 'codeagent/12'}
_FIX_RUN_OUTPUTS = [_FETCH_OUT, _CLASSIFY_OUT, _LAUNCH_OUT]


class RescanRecognisesProducts(TestCase):
    def test_fetched_pr_comments_are_never_findings(self):
        """The discriminator is PROVENANCE, not shape: nothing in a fix run MARKED these
        as its product, and no shape test can tell a comment about src/mod0.py:10 from a
        finding about src/mod0.py:10."""
        found, _target = collect_findings(_FIX_RUN_OUTPUTS, from_run=True)
        self.assertIsNone(found, f'PR comments were mistaken for findings: {found}')

    def test_the_rescan_still_finds_what_a_reviewing_step_published(self):
        lens_out = {'findings': [{'path': 'src/mod0.py', 'line': 10, 'body': 'real defect'}]}
        refuted_out = {'file': 'b.py', 'summary': 'checked', 'verdict': 'CONFIRMED'}
        found, target = collect_findings(
            [*_FIX_RUN_OUTPUTS, {'repo': 'o/r', 'number': 8}, lens_out, refuted_out],
            from_run=True,
        )
        self.assertEqual([f.get('summary') or f.get('body') for f in found], ['checked'])
        self.assertEqual((target['repo'], target['number']), ('o/r', 8))

    def test_a_lens_published_finding_survives_the_rescan_alone(self):
        found, _ = collect_findings(
            [*_FIX_RUN_OUTPUTS, {'findings': [{'path': 'a.py', 'line': 1, 'body': 'boom'}]}],
            from_run=True,
        )
        self.assertEqual([f['body'] for f in found], ['boom'])


class _GateBase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(name='varic', owner=self.user, github_repo='o/r')
        self.run = WorkflowRun.objects.create(
            owner=self.user, project=self.project, spec={'nodes': [], 'edges': []}
        )

    def _gate(self, inp, run=None):
        ctx = NodeContext(
            node_id='gate', node_type='gate', config={'input': inp}, inputs={}, run=run
        )
        return GateExec(project=self.project).run(ctx)


class GateOnAFixRun(_GateBase):
    """The same thing one layer up: the real GateExec, reading real NodeRun rows."""

    def setUp(self):
        super().setUp()
        for node_id, node_type, out in (
            ('fetch', 'action', _FETCH_OUT),
            ('classify', 'llm', _CLASSIFY_OUT),
            ('fix', 'launch_run', _LAUNCH_OUT),
        ):
            NodeRun.objects.create(
                run=self.run,
                node_id=node_id,
                node_type=node_type,
                status=NodeRun.Status.DONE,
                outputs=out,
            )

    def test_the_gate_parks_no_review_card_for_a_fetched_comment(self):
        with self.assertRaises(PauseSignal) as cm:
            self._gate({'ok': True, 'note': 'nothing review-shaped here'}, run=self.run)
        kinds = {p.get('kind') for p in cm.exception.proposals}
        self.assertNotIn('review_finding', kinds, cm.exception.proposals)
        self.assertEqual(len(cm.exception.proposals), 1)


class ReviewGateWithNoPR(_GateBase):
    """A review card is a promise: approve it and this goes on the PR. With no repo+number
    the promise cannot be kept, and it used to be discovered only at APPROVAL."""

    def test_findings_with_no_pr_target_fail_the_node(self):
        with self.assertRaises(NodeFailure) as cm:
            self._gate({'findings': [{'path': 'a.py', 'line': 2, 'body': 'boom'}], 'repo': 'o/r'})
        self.assertIn('no PR', str(cm.exception))
        self.assertIn('1 finding', str(cm.exception))

    def test_a_real_target_still_parks(self):
        with self.assertRaises(PauseSignal) as cm:
            self._gate(
                {
                    'findings': [{'path': 'a.py', 'line': 2, 'body': 'boom'}],
                    'repo': 'o/r',
                    'number': 8,
                }
            )
        self.assertEqual([p['kind'] for p in cm.exception.proposals], ['review_finding'])
        self.assertEqual(cm.exception.proposals[0]['params'], {'repo': 'o/r', 'number': 8})

    def test_a_clean_review_is_still_a_result_not_a_failure(self):
        out = self._gate({'findings': [], 'repo': 'o/r', 'number': 8})
        self.assertEqual(out['proposals'], [])
        self.assertIn('no issues', out['note'])


class TheApprovalTimeBackstopStays(TestCase):
    """The gate now refuses to park a card it cannot post — but the check at APPROVAL is
    not redundant: a run parked before that check existed, or whose upstream outputs were
    rewritten since, must still refuse rather than settle the gate DONE having posted
    nothing. (Moved here from the cloud-degradation family, whose
    test_cloud_degradation_gate sibling now pins the early refusal.)"""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(name='varic', owner=self.user, github_repo='o/r')
        self.run = WorkflowRun.objects.create(
            owner=self.user,
            project=self.project,
            spec={'nodes': [], 'edges': []},
            status=WorkflowRun.Status.AWAITING_APPROVAL,
        )
        NodeRun.objects.create(
            run=self.run,
            node_id='gate',
            node_type='gate',
            status=NodeRun.Status.AWAITING_APPROVAL,
            outputs={
                'proposals': [
                    {
                        'kind': 'review_finding',
                        'path': 'a.py',
                        'line': 2,
                        'body': 'boom',
                        'params': {},  # the target the gate would have carried — gone
                    }
                ]
            },
        )

    def test_approving_findings_with_no_recoverable_target_refuses(self):
        with self.assertRaises(NodeFailure) as cm:
            approve_definition_gate(self.run, 'gate', approved_indices=[0], project=self.project)
        self.assertIn('no PR to post it to', str(cm.exception))
        self.assertIn('approve again', str(cm.exception))
        # Nothing settled, so nothing can be double-posted when they approve again.
        self.assertEqual(
            self.run.node_runs.get(node_id='gate').status, NodeRun.Status.AWAITING_APPROVAL
        )
