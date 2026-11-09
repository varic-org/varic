"""A refusal inside a repeat body fails the run, visibly.

`_run_body` caught EVERY body exception into `{'error': str(exc)[:140]}` — its own
docstring called that a "KNOWN honest-status gap". It is not a status nuance when
what got swallowed is a REFUSAL: the classify or agent node inside the loop says
"this project is set up for OpenAI, running me would spend a credential it was not
set up with", and the run answers by marking the node DONE, the run SUCCEEDED, and
filing the sentence as a truncated string inside a results array nobody reads. The
wrong-vendor spend is caught and then hidden by the same loop.

What did NOT change: an ordinary exception from ONE item is still that item's
`error` entry. One malformed row must not throw away the other 499 rows' work. The
distinction is the point — a refusal is about the whole run and can only repeat.

Run: infra/scripts/backend_tests.sh agentbuilder.tests.test_loop_refusal_visible
"""

from django.contrib.auth import get_user_model
from django.test import TestCase

from agentbuilder.contracts import NodeSpec
from agentbuilder.models import NodeRun, WorkflowRun
from agentbuilder.nodes import build_node_registry
from agentbuilder.rb_loop import LoopExec, _run_body
from agentbuilder.rb_nodes import QueryExec
from agentbuilder.transforms import TransformExec
from agentbuilder.workflow import run_workflow
from agentbuilder.workflow.executor import NodeFailure
from devtools.models import Project

_REFUSAL = (
    'This project is set up for OpenAI, and only Anthropic can run cloud workflow '
    'classify steps — it would spend a credential this project was not set up with.'
)


class _RefusingNode:
    """Stands in for the classify/agent node on a wrong-vendor project."""

    spec = NodeSpec(type='refuse')

    def run(self, ctx):
        raise NodeFailure(_REFUSAL, kind='agent')


class _FlakyNode:
    """An ordinary per-item failure — a malformed row, not a refusal.

    A STAND-IN, and that is exactly why it was not enough on its own. `ValueError` is a
    class production never raises from a body node: every real malformed-row failure in
    `transforms.py` is a `NodeFailure(kind='infra')`. A guard written only against this
    node passes while a repeat over 500 rows aborts at row 7. The tests below use the
    real exception; this one stays to pin the plain-exception path beside it."""

    spec = NodeSpec(type='flaky')

    def run(self, ctx):
        raise ValueError('row 3 has no body')


# The body of a real repeat: shape each row's list, no model call. `pick` is used
# because both of its per-row failures are NodeFailure(kind='infra') — the class the
# refusal gate also raises, which is the whole reason this needs discriminating.
_PICK = {
    'id': 'inner',
    'type': 'transform',
    'config': {'op': 'pick', 'by': 'title', 'input': '{{ L }}'},
}
_REGISTRY = {'transform': TransformExec()}


class RunBodyTests(TestCase):
    """The seam itself, with no run rows in the way."""

    def test_a_refusal_propagates_out_of_the_body(self):
        body = [{'id': 'inner', 'type': 'refuse', 'config': {}}]
        with self.assertRaises(NodeFailure) as raised:
            _run_body(body, [], {'refuse': _RefusingNode()}, 'L', {'n': 1})
        self.assertIn('OpenAI', str(raised.exception))
        self.assertEqual(raised.exception.error_kind, 'agent')

    def test_an_ordinary_item_failure_is_still_that_items_error(self):
        body = [{'id': 'inner', 'type': 'flaky', 'config': {}}]
        results = _run_body(body, [], {'flaky': _FlakyNode()}, 'L', {'n': 1})
        self.assertEqual(results['inner'], {'error': 'row 3 has no body'})

    def test_a_row_whose_upstream_produced_nothing_is_that_rows_error(self):
        """THE REAL EXCEPTION, not a stand-in. `transforms._items_of` raises
        NodeFailure(kind='infra') when one item's input holds no list — the single
        most common malformed-row failure there is — and re-raising every NodeFailure
        turned it into an aborted run."""
        results = _run_body([_PICK], [], _REGISTRY, 'L', {'rows': None})
        self.assertIn('error', results['inner'])
        self.assertIn('needs a list', results['inner']['error'])

    def test_a_bad_item_inside_one_row_is_that_rows_error(self):
        """The indexed per-item failure (`_op_pick`): it names item 1 of THIS row, so
        it cannot be about the run."""
        results = _run_body([_PICK], [], _REGISTRY, 'L', {'rows': [{'title': 'a'}, 'oops']})
        self.assertIn('item 1 is a str', results['inner']['error'])

    def test_a_database_step_with_no_connection_is_a_refusal_not_a_row_error(self):
        """R251: `kind='infra'` like a bad row, but about the step's config — it repeats
        on every item, so it fails the loop instead of filing a string per row."""
        body = [{'id': 'inner', 'type': 'query', 'config': {'query': 'select 1'}}]
        registry = {'query': QueryExec(lambda cid: None)}
        with self.assertRaises(NodeFailure) as raised:
            _run_body(body, [], registry, 'L', {'n': 1})
        self.assertIn('no database connection', str(raised.exception))

    def test_a_good_row_still_runs_the_transform(self):
        """The control: the discrimination must not turn every transform into an error."""
        results = _run_body([_PICK], [], _REGISTRY, 'L', {'rows': [{'title': 'a'}]})
        self.assertEqual(results['inner']['items'], [{'title': 'a'}])


class LoopRefusalRunTests(TestCase):
    """End to end: what the user sees in the run panel."""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='loopdev', password='pw')
        self.project = Project.objects.create(name='varic', owner=self.user, github_repo='o/r')

    def _run(self, body_type, body_node):
        body = [{'id': 'inner', 'type': body_type, 'config': {}}]
        nodes = [
            {'id': 'start', 'type': 'trigger', 'config': {}},
            {'id': 'L', 'type': 'loop', 'config': {'input': [{'n': 1}, {'n': 2}]}},
        ]
        edges = [{'source': 'start', 'target': 'L'}]
        registry = {
            **build_node_registry(),
            'loop': LoopExec({'L': (body, [])}, {body_type: body_node}),
        }
        return run_workflow(
            owner=self.user,
            project=self.project,
            nodes=nodes,
            edges=edges,
            node_registry=registry,
            trigger_payload={},
        )

    def test_a_refusal_in_the_body_fails_the_run_and_keeps_its_words(self):
        run = self._run('refuse', _RefusingNode())
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        loop_run = run.node_runs.get(node_id='L')
        self.assertEqual(loop_run.status, NodeRun.Status.FAILED)
        self.assertIn('OpenAI', loop_run.error)
        # The taxonomy is what makes the run panel badge this a MODEL problem with a
        # remedy line, instead of a blank failure.
        self.assertEqual((loop_run.outputs or {}).get('error', {}).get('kind'), 'agent')

    def test_one_bad_row_still_does_not_fail_the_run(self):
        run = self._run('flaky', _FlakyNode())
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        loop_run = run.node_runs.get(node_id='L')
        self.assertEqual(loop_run.status, NodeRun.Status.DONE)
        self.assertEqual(loop_run.outputs['iterations'], 2)

    def test_one_malformed_row_does_not_throw_away_the_others(self):
        """End to end, with the real transform: row 2 is malformed and rows 1 and 3
        still ran. Re-raising every NodeFailure aborted the whole run at row 2 and
        filed nothing for the rows that had already succeeded."""
        rows = [{'rows': [{'title': 'a'}]}, {'rows': None}, {'rows': [{'title': 'c'}]}]
        nodes = [
            {'id': 'start', 'type': 'trigger', 'config': {}},
            {'id': 'L', 'type': 'loop', 'config': {'input': rows}},
        ]
        registry = {
            **build_node_registry(),
            'loop': LoopExec({'L': ([_PICK], [])}, _REGISTRY),
        }
        run = run_workflow(
            owner=self.user,
            project=self.project,
            nodes=nodes,
            edges=[{'source': 'start', 'target': 'L'}],
            node_registry=registry,
            trigger_payload={},
        )
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        results = run.node_runs.get(node_id='L').outputs['results']
        self.assertEqual([r['index'] for r in results], [0, 1, 2])
        self.assertEqual(results[0]['nodes']['inner']['items'], [{'title': 'a'}])
        self.assertIn('needs a list', results[1]['nodes']['inner']['error'])
        self.assertEqual(results[2]['nodes']['inner']['items'], [{'title': 'c'}])
