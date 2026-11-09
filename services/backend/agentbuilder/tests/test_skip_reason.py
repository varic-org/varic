"""Why a node did not run — and that the answer survives a park/resume (cloud).

Twin of orchestrator/tests/test_workflow_skip_reason.py. A skipped node's reason is
written to BOTH its trace and its outputs (`not_reached`), because the run-detail row does
not expose the trace. On resume those outputs are replayed into the binding context, so a
reader that took them for a RESULT reported the skipped node as having decided something:

    `replygate` selected 'no branch', so the edge labelled None was not followed

when the truth is `replygate` did not run — and the branch that actually ended the path
had vanished from the sentence.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase

from agentbuilder.contracts import NodeContext, NodeSpec
from agentbuilder.models import NodeRun, WorkflowRun
from agentbuilder.nodes import build_node_registry
from agentbuilder.workflow import run_workflow
from devtools.models import Project


class _RecordNode:
    spec = NodeSpec(type='record')

    def run(self, ctx: NodeContext):
        return {'ran': ctx.node_id}


class SkipReasonSurvivesResume(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(name='varic', owner=self.user, github_repo='o/r')
        self.registry = {**build_node_registry(), 'record': _RecordNode()}

    def _graph(self):
        """The comment-fix shape: a classify branch that sends everything to the fix lane,
        so the reply lane (`replygate` -> `reply`) never runs — and a gate in the taken
        lane that parks the run between the two skips."""
        nodes = [
            {'id': 'start', 'type': 'trigger', 'config': {}},
            {'id': 'classify', 'type': 'branch', 'config': {'value': '{{ trigger.label }}'}},
            {'id': 'gate', 'type': 'gate', 'config': {'proposals': ['p1']}},
            {'id': 'fix', 'type': 'record', 'config': {}},
            {'id': 'replygate', 'type': 'record', 'config': {}},
            {'id': 'reply', 'type': 'record', 'config': {}},
            {'id': 'after', 'type': 'record', 'config': {}},
        ]
        edges = [
            {'source': 'start', 'target': 'classify'},
            {'source': 'classify', 'target': 'fix', 'branch': 'code'},
            {'source': 'classify', 'target': 'replygate', 'branch': 'invalid'},
            {'source': 'replygate', 'target': 'reply'},
            {'source': 'fix', 'target': 'gate'},
            {'source': 'gate', 'target': 'after'},
        ]
        return nodes, edges

    def _park(self):
        nodes, edges = self._graph()
        run = run_workflow(
            owner=self.user,
            project=self.project,
            nodes=nodes,
            edges=edges,
            node_registry=self.registry,
            trigger_payload={'label': 'code'},
        )
        run.refresh_from_db()
        return run

    def _resume(self, run):
        gate_nr = run.node_runs.get(node_id='gate')
        gate_nr.status = NodeRun.Status.DONE
        gate_nr.outputs = {'proposals': ['p1'], 'results': []}
        gate_nr.save()
        run = run_workflow(resume=run, node_registry=self.registry)
        run.refresh_from_db()
        return run

    def _reason(self, run, node_id):
        return (run.node_runs.get(node_id=node_id).outputs or {}).get('not_reached') or ''

    def test_the_first_segments_skip_names_the_decision(self):
        run = self._park()
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        self.assertEqual(run.node_runs.get(node_id='replygate').status, NodeRun.Status.SKIPPED)
        self.assertIn("`classify` selected 'code'", self._reason(run, 'replygate'))

    def test_a_skip_after_resume_says_the_node_did_not_run(self):
        run = self._park()
        self.assertFalse(run.node_runs.filter(node_id='reply').exists())  # the gate parked first

        run = self._resume(run)
        self.assertEqual(run.node_runs.get(node_id='reply').status, NodeRun.Status.SKIPPED)
        reason = self._reason(run, 'reply')
        self.assertIn('`replygate` did not run', reason)
        # The lie the replayed outputs used to tell: a skipped node read as a RESULT.
        head = reason.split('did not run', 1)[0]
        self.assertNotIn('selected', head)
        self.assertNotIn('was not followed', head)
        # ...and the decision that ended the path is still attributable through it.
        self.assertIn("`classify` selected 'code'", reason)

    def test_the_taken_lane_still_completes(self):
        run = self._resume(self._park())
        self.assertEqual(run.node_runs.get(node_id='fix').status, NodeRun.Status.DONE)
        self.assertEqual(run.node_runs.get(node_id='after').status, NodeRun.Status.DONE)
