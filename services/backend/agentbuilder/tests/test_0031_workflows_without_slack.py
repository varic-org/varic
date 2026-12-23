"""Migration 0031's graph rewrite: a Slack step is taken out with the steps around it joined.

Run: infra/scripts/backend_tests.sh agentbuilder.tests.test_0031_workflows_without_slack
"""

import importlib

from django.test import SimpleTestCase

migration = importlib.import_module('agentbuilder.migrations.0031_workflows_without_slack')


def _reply(node_id):
    cfg = {'integration': 'slack', 'capability': 'reply', 'on_failure': 'continue'}
    return {'id': node_id, 'type': 'action', 'config': {'label': 'Reply', 'cfg': cfg}}


class WorkflowsWithoutSlackTest(SimpleTestCase):
    def test_a_slack_step_is_bypassed_keeping_each_edges_own_branch(self):
        step = {'id': 'a', 'type': 'agent', 'config': {'cfg': {'on_failure': 'continue'}}}
        end = {'id': 'z', 'type': 'gate', 'config': {'cfg': {}}}
        nodes, edges = migration.without_slack_steps(
            [step, _reply('r1'), _reply('r2'), end],
            [
                {'source': 'a', 'target': 'r1', 'branch': 'failure'},
                {'source': 'a', 'target': 'r1'},
                {'source': 'r1', 'target': 'r2'},
                {'source': 'r2', 'target': 'z'},
            ],
        )
        self.assertEqual([n['id'] for n in nodes], ['a', 'z'])
        self.assertEqual(
            edges,
            [{'source': 'a', 'target': 'z', 'branch': 'failure'}, {'source': 'a', 'target': 'z'}],
        )
        self.assertEqual(nodes[0]['config']['cfg']['on_failure'], 'continue')

    def test_a_workflow_with_no_slack_step_is_left_alone(self):
        nodes = [{'id': 'a', 'type': 'action', 'config': {'cfg': {'integration': 'github'}}}]
        same, edges = migration.without_slack_steps(nodes, [])
        self.assertIs(same, nodes)
        self.assertEqual(edges, [])
