"""`_translate` counts PREDECESSORS, not edges (the cloud half; twin of
orchestrator/tests/test_workflow_fanin.OnePredecessorIsCountedByNodeNotByEdgeTests).

Two rules decide what a step is handed, and between them they must cover every node:
`_translate` binds a node with ONE predecessor to that predecessor's whole output, and
the executor fans in a node with TWO OR MORE at execution time. `preds` here is built
per EDGE, so a node fed by several labelled edges from a SINGLE step counted as several
predecessors — the bind declined at 3, and the executor's fan-in (whose `in_nodes` is
deduped, see workflow/state.adjacency) declined at 1. The node fell between the two
rules and ran with NO INPUT AT ALL, on a run that reported green.

That is not a hypothetical shape: it is the shipped "Fix PR comments" default, which
draws classify -[critical]-> fix, -[major]-> fix, -[minor]-> fix. Measured on the real
seed, `"fix": "{{ classify }}"` became `"fix": "<NO INPUT>"`.

Asserted at TRANSLATE level on purpose: the binding is what broke, and an end-to-end run
of the same graph can only report "the step got None", which reads like a data problem
rather than a wiring one. No database — `_translate` is a pure function of the
definition's `nodes`/`edges`.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_translate_binding
"""

import types

from django.test import SimpleTestCase

from .. import run_builder


def _n(nid, ntype, **cfg):
    """A BUILDER-shaped node (config.cfg) — what `_translate` takes, and the shape the
    canvas and the seeds both save."""
    return {'id': nid, 'type': ntype, 'config': {'cfg': cfg}}


def _bindings(nodes, edges):
    """What `_translate` decided to hand each node, by node id (None = left unbound)."""
    tnodes, _edges = run_builder._translate(types.SimpleNamespace(nodes=nodes, edges=edges))
    return {n['id']: n['config'].get('input') for n in tnodes}


class TranslateBindsPerPredecessorTests(SimpleTestCase):
    def test_several_labelled_edges_from_ONE_source_bind_that_source(self):
        got = _bindings(
            [_n('classify', 'llm'), _n('fix', 'launch_run')],
            [
                {'source': 'classify', 'target': 'fix', 'branch': label}
                for label in ('critical', 'major', 'minor')
            ],
        )
        self.assertEqual(
            got['fix'],
            '{{ classify }}',
            'a node fed by several labelled edges from ONE step has ONE predecessor and '
            'must bind it — counting edges leaves it unbound, and the fan-in rule (which '
            'counts DISTINCT predecessors) will not pick it up either',
        )

    def test_edges_from_GENUINELY_DIFFERENT_sources_stay_unbound(self):
        """The other half of the partition, and why the fix is a dedupe rather than a
        looser `len(p) >= 1`: two real predecessors must NOT be bound here. A
        translate-time binding can name a lane that is SKIPPED, and an unresolvable ref
        is a BindingError that fails the whole run instead of leaving that lane out."""
        got = _bindings(
            [_n('a', 'read'), _n('b', 'read'), _n('sink', 'agent')],
            [{'source': 'a', 'target': 'sink'}, {'source': 'b', 'target': 'sink'}],
        )
        self.assertIsNone(
            got['sink'],
            'two DISTINCT predecessors must reach the executor unbound, so it can fan in '
            'the ones that actually produced something',
        )

    def test_an_author_set_input_still_wins_over_the_repeated_source(self):
        """The seeded launch_run has no `input` of its own, but the Slack lane's agent
        does — an explicit binding is never overridden, however many edges arrive."""
        got = _bindings(
            [_n('classify', 'llm'), _n('fix', 'launch_run', input='{{ classify.groups }}')],
            [
                {'source': 'classify', 'target': 'fix', 'branch': label}
                for label in ('critical', 'major')
            ],
        )
        self.assertEqual(got['fix'], '{{ classify.groups }}')
