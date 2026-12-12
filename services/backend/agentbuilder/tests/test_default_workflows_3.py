"""The GRAPH half of the unedited-row upgrade — the wiring, not the briefs.

Split from `test_default_workflows_2.py` at the 500-line wall, and at the seam the two
passes already have: `_upgrade_seeded_agent_steps` judges each AGENT STEP by byte-equality
with a cfg we shipped, and lives next door; `_upgrade_seeded_graph` judges the whole row by
its EDGE LIST and replaces every non-agent node wholesale. Different provenance, different
failure modes — a human who moved one wire owns the graph, a human who tuned one brief owns
that step and must survive a re-wire.

The fixtures come from the sibling rather than being copied: a second `_seeded` would be a
second definition of "what the current template materializes to", which is the one thing
these two files must agree about.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_default_workflows_3
"""

from django.contrib.auth import get_user_model
from django.test import TestCase

from ..default_workflows import (
    _SLACK_NODES,
    SLACK_MENTION_KEY,
    _nodes_for_seed,
    ensure_default_workflows,
)
from ..fixtures import project_for
from ..models import WorkflowDefinition

# NAMED, not `LEGACY_EDGES[...][0]`. These cases are specifically about the row that
# predates the ack, and indexing the newest pin silently retargeted every one of them
# the day a newer generation was added in front of it — they went on passing against the
# wrong shape until the assertions happened to disagree.
from ..seed_legacy_graphs import _SLACK_EDGES_V2 as _PRE_ACK_EDGES
from ..seed_legacy_graphs import LEGACY_EDGES, LEGACY_NODE_CONFIGS
from .test_default_workflows_2 import _cfg, _seeded, _without_switch  # noqa: F401


class TheGRAPHIsBroughtForwardToo(TestCase):
    """A cfg pin cannot carry a change that ADDS a node, and the acknowledgement is exactly
    that: `ack` is a new step ahead of the classifier, on the one edge every lane passes
    through. Without this pass it would reach projects created after it and nobody else —
    and a fix that only lands for new projects is not shipped (DEBUG_LANE §16.10).

    The provenance check is the EDGE LIST, because the edge list is what gets rewritten.
    """

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')
        ensure_default_workflows(self.project, include_deprecated=True)

    def _old_graph(self, **over):
        """The row as it stood before the ack: the shipped edge list, and the node list
        minus the step that did not exist yet."""
        d = WorkflowDefinition.objects.get(project=self.project, seed_key=SLACK_MENTION_KEY)
        old_nodes = [n for n in d.nodes if n['id'] != 'ack']
        for nid, shipped in (over.pop('configs', {}) or {}).items():
            old_nodes = [{**n, 'config': shipped[0]} if n['id'] == nid else n for n in old_nodes]
        d.nodes = over.pop('nodes', old_nodes)
        d.edges = over.pop('edges', _PRE_ACK_EDGES)
        d.customized = True
        d.save(update_fields=['nodes', 'edges', 'customized'])
        return d

    def _shaped_row(self, shape):
        """The row as the seed of that day materialized it: exactly the nodes the pinned
        shape names, each carrying the pinned config where one exists and the current one
        where the node never changed."""
        d = WorkflowDefinition.objects.get(project=self.project, seed_key=SLACK_MENTION_KEY)
        pins = LEGACY_NODE_CONFIGS[SLACK_MENTION_KEY]
        current = {n['id']: n for n in _nodes_for_seed(_SLACK_NODES, self.project)}
        want = {x for e in shape for x in (e['source'], e['target'])}
        nodes = []
        for nid in want:
            if nid in pins:
                nodes.append({'id': nid, 'type': 'action', 'config': pins[nid][-1]})
            else:
                nodes.append(current[nid])
        d.nodes, d.edges, d.customized = nodes, list(shape), True
        d.save(update_fields=['nodes', 'edges', 'customized'])
        return d

    def test_an_existing_row_gains_the_ack_first_and_keeps_the_lane_acks(self):
        d = self._old_graph()
        ensure_default_workflows(self.project, include_deprecated=True)
        d.refresh_from_db()
        self.assertEqual([e['target'] for e in d.edges if e['source'] == 'start'], ['ack'])
        self.assertEqual(
            [e.get('branch') for e in d.edges if e['source'] == 'ack'], [None, 'failure']
        )
        ids = {n['id'] for n in d.nodes}
        self.assertIn('ack', ids)
        self.assertLessEqual({'ackfix', 'ackdebug'}, ids, 'the lane acks must survive')

    def test_the_reply_steps_learn_the_button_in_the_same_pass(self):
        """`respondreply` and `dar_diagreply` are non-agent nodes, so the per-node agent
        pass cannot reach them. Their pinned old configs are what lets the graph pass
        replace them."""
        d = self._old_graph(configs=LEGACY_NODE_CONFIGS[SLACK_MENTION_KEY])
        ensure_default_workflows(self.project, include_deprecated=True)
        d.refresh_from_db()
        by_id = {n['id']: n for n in d.nodes}
        self.assertEqual(by_id['respondreply']['config']['cfg']['details_field'], 'technical')
        self.assertEqual(by_id['dar_diagreply']['config']['cfg']['details_field'], 'detail')

    def test_a_step_a_human_tuned_survives_the_rewire(self):
        """Agent nodes are carried across untouched and judged one at a time afterwards —
        a re-wire must never be a way to overwrite somebody's brief."""
        d = self._old_graph()
        mine = [
            {**n, 'config': {**n['config'], 'cfg': {**n['config']['cfg'], 'instructions': 'mine'}}}
            if n['id'] == 'respond'
            else n
            for n in d.nodes
        ]
        d.nodes = mine
        d.save(update_fields=['nodes'])
        ensure_default_workflows(self.project, include_deprecated=True)
        d.refresh_from_db()
        self.assertEqual(_cfg(d, 'respond')['instructions'], 'mine')
        self.assertIn('ack', {n['id'] for n in d.nodes}, 'the rewire still happened')

    def test_a_graph_a_human_REWIRED_is_left_entirely_alone(self):
        """One moved wire and the graph is theirs. Adding a step to a shape we no longer
        recognise is guessing, and the thing it would guess at is what runs when somebody
        is @-mentioned."""
        theirs = [e for e in _PRE_ACK_EDGES if e['source'] != 'gate']
        d = self._old_graph(edges=theirs)
        ensure_default_workflows(self.project, include_deprecated=True)
        d.refresh_from_db()
        self.assertEqual(d.edges, theirs)
        self.assertNotIn('ack', {n['id'] for n in d.nodes})

    def test_a_node_someone_REPURPOSED_stands_the_whole_pass_down(self):
        d = self._old_graph()
        d.nodes = [
            {**n, 'config': {**n['config'], 'cfg': {**n['config']['cfg'], 'body': 'ours'}}}
            if n['id'] == 'ackfix'
            else n
            for n in d.nodes
        ]
        d.save(update_fields=['nodes'])
        ensure_default_workflows(self.project, include_deprecated=True)
        d.refresh_from_db()
        self.assertNotIn('ack', {n['id'] for n in d.nodes})

    # ── every shape the card has shipped as converges here ────────────────────
    def test_EVERY_pinned_shape_upgrades_to_a_fresh_materialisation(self):
        """Not just the newest. Four wirings shipped, two of them with no debug lane at all
        — and a default workflow that means something different depending on the week you
        made the project is the thing this pass exists to end. The row is reconstructed
        FROM THE PIN (nodes named by the shape, configs from the pinned history) rather
        than from the current seed, because building the old row out of the new one is how
        a test passes while the upgrade reaches nothing."""
        fresh = WorkflowDefinition.objects.get(project=self.project, seed_key=SLACK_MENTION_KEY)
        want_nodes, want_edges = list(fresh.nodes), list(fresh.edges)
        for i, shape in enumerate(LEGACY_EDGES[SLACK_MENTION_KEY]):
            with self.subTest(shape=i, edges=len(shape)):
                d = self._shaped_row(shape)
                self.assertNotEqual(d.edges, want_edges, f'shape {i} is not actually old')
                ensure_default_workflows(self.project, include_deprecated=True)
                d.refresh_from_db()
                self.assertEqual(d.edges, want_edges, f'shape {i} did not converge')
                self.assertEqual(
                    [n['id'] for n in d.nodes], [n['id'] for n in want_nodes], f'shape {i}'
                )
                # …and running it again changes nothing
                before = (list(d.nodes), list(d.edges))
                ensure_default_workflows(self.project, include_deprecated=True)
                d.refresh_from_db()
                self.assertEqual((d.nodes, d.edges), before, f'shape {i} is not idempotent')

    def test_a_DELETED_step_stands_the_whole_pass_down(self):
        """The addition direction was guarded and the deletion direction was not, so a
        human who removed a step got it silently restored by the re-wire. Removing a step
        is as much an edit as moving a wire."""
        d = self._old_graph()
        d.nodes = [n for n in d.nodes if n['id'] != 'ackfix']
        d.save(update_fields=['nodes'])
        ensure_default_workflows(self.project, include_deprecated=True)
        d.refresh_from_db()
        self.assertNotIn('ack', {n['id'] for n in d.nodes}, 'it rewired over a deletion')
        self.assertNotIn('ackfix', {n['id'] for n in d.nodes}, 'it restored a deleted step')

    def test_a_reply_never_advertises_a_button_its_answerer_cannot_fill(self):
        """The two halves of the upgrade use different provenance: the graph pass hands the
        row the button-bearing reply, and the cfg pass leaves a human-edited answerer alone.
        Between them a row could end up promising "Show technical details" above a step that
        declares no output contract — a button that can never be drawn."""
        d = self._old_graph()
        d.nodes = [
            {
                **n,
                'config': {
                    **n['config'],
                    'cfg': {**n['config']['cfg'], 'instructions': 'mine', 'skills': '[]'},
                },
            }
            if n['id'] == 'respond'
            else n
            for n in d.nodes
        ]
        d.save(update_fields=['nodes'])
        ensure_default_workflows(self.project, include_deprecated=True)
        d.refresh_from_db()
        self.assertNotIn('details_field', _cfg(d, 'respondreply'))
        # the investigator kept its rubric, so the debug lane's button stands
        self.assertEqual(_cfg(d, 'dar_diagreply')['details_field'], 'detail')

    def test_running_it_twice_changes_nothing_and_says_nothing(self):
        self._old_graph()
        ensure_default_workflows(self.project, include_deprecated=True)
        d = WorkflowDefinition.objects.get(project=self.project, seed_key=SLACK_MENTION_KEY)
        once = (d.nodes, d.edges)
        with self.assertNoLogs('varic.agentbuilder', level='INFO'):
            ensure_default_workflows(self.project, include_deprecated=True)
        d.refresh_from_db()
        self.assertEqual((d.nodes, d.edges), once)
