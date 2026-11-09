"""The fix gate's staging branch is READ off the ticket, never rebuilt from its id.

When the launch node published a branch the gate uses it. When it could NOT — the coding
run failed, or pushed nothing, so the output carries `branch: 'failure'` — the gate used
to recompute `codeagent/<ticket-id>`. That name is a guess: a compare against a ref that
does not exist comes back with no files, so the gate rendered a "no changes" fix card and
a human approved a diff nobody could see (R120 — success-shaped emptiness). And once a
project names its own branches the guess is wrong even for runs that succeeded.

Twin of orchestrator/tests/test_workflow_staging_branch.py.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase

from devtools.models import DevToolsTicket

from ..contracts import NodeContext
from ..fixtures import project_for
from ..models import Connection, NodeRun, WorkflowRun
from ..run_builder import GateExec
from ..workflow.executor import NodeFailure
from ..workflow.gate import PauseSignal

_COMMENTS = [
    {'id': 101, 'user': 'rev', 'path': 'a.py', 'line': 3, 'body': 'null check', 'html_url': 'c1'}
]
_FETCH_OUT = {
    'comments': _COMMENTS,
    'count': 1,
    'repo': 'o/r',
    'pr_number': 8,
    'head_branch': 'feature-x',
}
_COMPARE = {
    'files': [{'filename': 'a.py', 'additions': 2, 'deletions': 1, 'patch': '@@\n+fixed'}],
    'commits': [{'sha': 'abcdef123456', 'commit': {'message': 'fix: null check'}}],
}

# Deliberately NOT derivable from the ticket id — the whole point of the suite.
_PUSHED_BRANCH = 'octocat/fix-the-null-deref'


class _Client:
    def __init__(self):
        self.calls = []

    def compare(self, repo, base, head):
        self.calls.append((repo, base, head))
        return _COMPARE


class _Connector:
    def __init__(self, client):
        self.client = client


class FixGateStagingBranch(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='varic', github_repo='o/r')
        Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='github',
            name='g',
            secret_config={'token': 'ghp_x'},
        )
        self.run = WorkflowRun.objects.create(
            owner=self.user, project=self.project, spec={'nodes': [], 'edges': []}
        )
        NodeRun.objects.create(
            run=self.run,
            node_id='fetch',
            node_type='action',
            status=NodeRun.Status.DONE,
            outputs=_FETCH_OUT,
        )
        self.ticket = DevToolsTicket.objects.create(
            id=f'WF-{self.run.id}-1',
            agent='general',
            type='feature',
            status=DevToolsTicket.Status.IN_PROGRESS,
            what_to_do='fix the comments',
            acceptance_criteria=[],
            owner=self.user,
            project=self.project,
        )
        self.client_ = _Client()

    def _gate(self, inp):
        ctx = NodeContext(
            node_id='gate', node_type='gate', config={'input': inp}, inputs={}, run=self.run
        )
        gate = GateExec(project=self.project, github=lambda cid=None: _Connector(self.client_))
        return gate.run(ctx)

    def _failed_launch_out(self):
        """What tasks.resume_workflow_from_run publishes for a coding run that failed:
        no branch to route on, so the gate has to go and look one up."""
        return {'ticket_id': self.ticket.id, 'run_status': 'failed', 'branch': 'failure'}

    def test_the_gate_compares_the_branch_the_ticket_recorded(self):
        self.ticket.runner_branch = _PUSHED_BRANCH
        self.ticket.save(update_fields=['runner_branch'])
        with self.assertRaises(PauseSignal) as cm:
            self._gate(self._failed_launch_out())
        p = cm.exception.proposals[0]
        self.assertEqual(p['kind'], 'fix_diff')
        self.assertEqual(p['staging_branch'], _PUSHED_BRANCH)
        self.assertEqual(p['params']['staging_branch'], _PUSHED_BRANCH)
        self.assertEqual(self.client_.calls, [('o/r', 'feature-x', _PUSHED_BRANCH)])

    def test_no_recorded_branch_fails_the_node_instead_of_showing_an_empty_diff(self):
        self.assertEqual(self.ticket.runner_branch, '')
        with self.assertRaises(NodeFailure) as cm:
            self._gate(self._failed_launch_out())
        self.assertIn(self.ticket.id, str(cm.exception))
        self.assertEqual(self.client_.calls, [])  # nothing was compared against a guess

    def test_a_published_branch_still_wins_without_a_lookup(self):
        self.ticket.runner_branch = 'never/read-this'
        self.ticket.save(update_fields=['runner_branch'])
        with self.assertRaises(PauseSignal) as cm:
            self._gate({'ticket_id': self.ticket.id, 'run_status': 'done', 'branch': 'from/launch'})
        self.assertEqual(cm.exception.proposals[0]['staging_branch'], 'from/launch')
        self.assertEqual(self.client_.calls, [('o/r', 'feature-x', 'from/launch')])
