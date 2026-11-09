"""Tests for the workflow API schema (Seam 4).

These are deliberately light — the seam is "the shapes exist and validate". The
import + build check is the one that matters: it would catch a reintroduced
`from __future__ import annotations` (which breaks ninja's schema build on 3.13).
"""

from django.test import SimpleTestCase

from agentbuilder.schemas import (
    EdgeSchema,
    NodeSchema,
    RegistryOut,
    WorkflowDefIn,
    WorkflowRunDetail,
)


class WorkflowSchemaTests(SimpleTestCase):
    def test_def_in_validates_a_graph(self):
        payload = {
            'project_id': 1,
            'name': 'PR review',
            'nodes': [
                {'id': 'n1', 'type': 'trigger', 'integration': 'github', 'capability': 'pr.opened'},
                {'id': 'n2', 'type': 'agent', 'config': {'prompt': '{{ trigger.pr }}'}},
            ],
            'edges': [{'source': 'n1', 'target': 'n2'}],
        }
        wf = WorkflowDefIn(**payload)
        self.assertEqual(wf.name, 'PR review')
        self.assertEqual(wf.nodes[1].config['prompt'], '{{ trigger.pr }}')
        self.assertEqual(wf.edges[0].target, 'n2')
        self.assertTrue(wf.is_active)  # default

    def test_node_and_edge_optionals_default(self):
        node = NodeSchema(id='n1', type='llm')
        self.assertEqual(node.config, {})
        self.assertIsNone(node.integration)
        edge = EdgeSchema(source='a', target='b')
        self.assertIsNone(edge.branch)

    def test_registry_out_carries_queries(self):
        out = RegistryOut(triggers=[], sources=[], queries=[{'id': 'stuck'}], actions=[])
        self.assertEqual(out.queries[0]['id'], 'stuck')

    def test_run_detail_nests_node_runs(self):
        detail = WorkflowRunDetail(
            id=1,
            status='done',
            trigger_payload={},
            error='',
            node_run_count=1,
            node_runs=[
                {
                    'id': 9,
                    'node_id': 'n2',
                    'node_type': 'agent',
                    'status': 'done',
                    'inputs': {},
                    'outputs': {'verdict': 'ok'},
                    'error': '',
                }
            ],
        )
        self.assertEqual(detail.node_runs[0].outputs['verdict'], 'ok')

    def test_schema_json_schema_builds(self):
        # Smoke for the ninja/pydantic schema build — fails loudly if annotations
        # can't be resolved (the __future__ import gotcha).
        self.assertIn('properties', WorkflowDefIn.json_schema())
