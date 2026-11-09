"""The Pointer steps, used as steps — reuse, retired nodes, and a hand-built graph.

Split from `test_extension_workflow` on the 500-line ceiling. That file pins the SHIPPED
graph; this one pins that the steps survive being rearranged — and that graphs saved in
the resolver era, which still hold `resolve_marks` (and even `ask_questions`), keep
running with those nodes as passthroughs rather than failing the whole run.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_workflow_reuse
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from agentbuilder.default_workflows import POINTER_TRIGGER
from agentbuilder.models import NodeRun, WorkflowRun
from devtools.models import DevToolsTicket, ExtensionBuild, ExtensionQuestion, ExtensionVerdict
from devtools.tests.test_extension_workflow import PointerWorkflowTestCase


class StepsAreIndependentlyReusableTests(PointerWorkflowTestCase):
    def test_queue_runs_alone_and_the_ledger_is_still_written(self):
        """A workflow that only wants the work QUEUED — no report, no wait — must be able
        to stop there, with the ledger and the envelope intact."""
        d = self.definition
        d.nodes = [n for n in d.nodes if n['id'] in ('start', 'queue')]
        d.edges = [{'source': 'start', 'target': 'queue'}]
        d.save(update_fields=['nodes', 'edges'])
        build = self.make_build()

        run = self.run_graph(build, definition=d)

        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(NodeRun.objects.get(run=run, node_id='queue').outputs['queued'], 1)
        self.assertTrue(ExtensionVerdict.objects.filter(build=build).exists())
        self.assertTrue(DevToolsTicket.objects.filter(id=f'EXT-{build.build_id}').exists())

    def test_the_resolver_node_is_gone_from_the_shipped_graph(self):
        """EVIDENCE_THROUGH_PLAN §2. Pinned as an ABSENCE because the failure mode is it
        quietly coming back: the seed is re-materialized on every list call, and a node
        re-added to the template would ship a second, weaker judge to every project."""
        ids = [n['id'] for n in self.definition.nodes]
        types = [n['type'] for n in self.definition.nodes]
        self.assertNotIn('resolve', ids)
        self.assertNotIn('resolve_marks', types)
        self.assertNotIn('ask', ids)
        self.assertNotIn('ask_questions', types)
        edges = {(e['source'], e['target']) for e in self.definition.edges}
        self.assertIn(('start', 'queue'), edges)
        self.assertIn(('queue', 'report'), edges)

    def test_a_resolver_era_saved_graph_still_runs(self):
        """The reason `resolve_marks` stays in the registry as a passthrough — the exact
        `ask_questions` precedent. A customer's `customized` copy of the old five-node
        graph must keep working, with the retired nodes doing nothing and the build
        flowing through them to the steps that still exist."""
        d = self.definition
        d.nodes = [
            {'id': 'start', 'type': 'trigger', 'config': {'cfg': {'trigger': POINTER_TRIGGER}}},
            {'id': 'resolve', 'type': 'resolve_marks', 'config': {'cfg': {}}},
            {'id': 'queue', 'type': 'queue_changes', 'config': {'cfg': {}}},
            {'id': 'ask', 'type': 'ask_questions', 'config': {'cfg': {}}},
            {'id': 'report', 'type': 'report_build', 'config': {'cfg': {}}},
        ]
        d.edges = [
            {'source': 'start', 'target': 'resolve'},
            {'source': 'resolve', 'target': 'queue'},
            {'source': 'queue', 'target': 'ask'},
            {'source': 'ask', 'target': 'report'},
        ]
        d.customized = True
        d.save(update_fields=['nodes', 'edges', 'customized'])
        build = self.make_build()

        run = self.run_graph(build, definition=d)

        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        for node_id in ('resolve', 'ask'):
            self.assertEqual(
                NodeRun.objects.get(run=run, node_id=node_id).status, NodeRun.Status.DONE
            )
        self.assertEqual(
            NodeRun.objects.get(run=run, node_id='report').outputs['status'],
            ExtensionBuild.Status.DONE,
        )
        # The retired nodes did NOTHING: no question, no second ticket.
        self.assertFalse(ExtensionQuestion.objects.exists())
        self.assertEqual(DevToolsTicket.objects.count(), 1)
        # And the build still flowed through them into the ledger.
        self.assertTrue(ExtensionVerdict.objects.filter(build=build).exists())


class HandBuiltGraphTests(PointerWorkflowTestCase):
    """A user assembling these from the palette gets NO configuration help, so the steps
    have to work chained and unconfigured."""

    def test_the_shipped_graph_configures_nothing(self):
        for node in self.definition.nodes:
            if node['type'] == 'trigger':
                continue
            self.assertEqual(
                node['config'].get('cfg'), {}, f'{node["id"]} carries config a user would not'
            )

    def test_chained_steps_run_with_no_config_at_all(self):
        """Exactly what dragging the steps out of the palette and connecting them
        produces: the trigger payload carries `build_id` and every step passes it on."""
        d = self.definition
        d.nodes = [
            {'id': 'start', 'type': 'trigger', 'config': {'cfg': {'trigger': POINTER_TRIGGER}}},
            {'id': 'n1', 'type': 'queue_changes', 'config': {'cfg': {}}},
            {'id': 'n2', 'type': 'report_build', 'config': {'cfg': {}}},
        ]
        d.edges = [
            {'source': 'start', 'target': 'n1'},
            {'source': 'n1', 'target': 'n2'},
        ]
        d.customized = True
        d.save(update_fields=['nodes', 'edges', 'customized'])
        build = self.make_build()

        run = self.run_graph(build, definition=d)

        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(NodeRun.objects.get(run=run, node_id='n1').outputs['queued'], 1)
        self.assertEqual(
            NodeRun.objects.get(run=run, node_id='n2').outputs['status'],
            ExtensionBuild.Status.DONE,
        )

    def test_a_step_with_nothing_upstream_says_so_instead_of_guessing(self):
        d = self.definition
        d.nodes = [
            {'id': 'start', 'type': 'trigger', 'config': {'cfg': {'trigger': POINTER_TRIGGER}}},
            {'id': 'lonely', 'type': 'queue_changes', 'config': {'cfg': {}}},
        ]
        d.edges = []  # dropped on the canvas and never connected
        d.customized = True
        d.save(update_fields=['nodes', 'edges', 'customized'])

        run = self.run_graph(self.make_build(), definition=d)

        node = NodeRun.objects.get(run=run, node_id='lonely')
        self.assertEqual(node.status, NodeRun.Status.FAILED)
        self.assertIn('which build', node.error.lower())

    def test_an_explicit_build_id_still_wins(self):
        """A graph that names a build — a re-run, or two builds fanned through one lane —
        must not be overridden by whatever happens to be upstream."""
        d = self.definition
        nodes = [dict(n) for n in d.nodes]
        nodes[1] = {
            **nodes[1],
            'config': {**nodes[1]['config'], 'cfg': {'build_id': 'bld_01'}},
        }
        d.nodes = nodes
        d.save(update_fields=['nodes'])
        build = self.make_build()

        run = self.run_graph(build, definition=d)

        # The SHIPPED graph ends in `await_tickets`, so the run is legitimately parked
        # here; play the runner to keep the end-to-end claim.
        self.deliver(build, pr_url='https://github.com/o/r/pull/1')
        run.refresh_from_db()

        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(
            NodeRun.objects.get(run=run, node_id='queue').outputs['build_id'], 'bld_01'
        )
