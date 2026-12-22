"""Migration 0031: a workflow that starts from a Slack mention is deleted, a Slack step in
any other workflow is taken out with the steps around it joined, and "Debug a report" lands
on the graph the seed ships.

Run: infra/scripts/backend_tests.sh agentbuilder.tests.test_0031_workflows_without_slack
"""

import copy
import importlib

from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.test import TestCase, tag

from devtools.models import Project

from ..debug_seed import _DEBUG_EDGES, _DEBUG_NODES, DEBUG_LANE_KEY
from ..default_workflows import ensure_default_workflows
from ..models import WorkflowDefinition, WorkflowRun

migration = importlib.import_module('agentbuilder.migrations.0031_workflows_without_slack')


def _reply(node_id):
    cfg = {'integration': 'slack', 'capability': 'reply', 'on_failure': 'continue'}
    return {'id': node_id, 'type': 'action', 'config': {'label': 'Reply', 'cfg': cfg}}


#: "Debug a report" as it was stored with its two Slack steps.
_WITH_REPLIES = [
    {'source': 'incident', 'target': 'investigate'},
    {'source': 'investigate', 'target': 'diagreply'},
    {'source': 'investigate', 'target': 'diagreply', 'branch': 'failure'},
    {'source': 'diagreply', 'target': 'debuggate'},
    {'source': 'diagreply', 'target': 'debuggate', 'branch': 'failure'},
    {'source': 'debuggate', 'target': 'debugfix'},
    {'source': 'debugfix', 'target': 'debugreply'},
    {'source': 'debugfix', 'target': 'debugreply', 'branch': 'failure'},
]


@tag('desktop')
class WorkflowsWithoutSlackTest(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('m31', 'm31@test.com', 'pw')
        self.project = Project.objects.create(owner=self.user, name='P', github_repo='o/r')

    def _wf(self, nodes, edges, **kw):
        return WorkflowDefinition.objects.create(
            owner=self.user, project=self.project, name='w', nodes=nodes, edges=edges, **kw
        )

    def test_debug_a_report_lands_on_the_shipped_graph(self):
        ensure_default_workflows(self.project)
        d = WorkflowDefinition.objects.get(project=self.project, seed_key=DEBUG_LANE_KEY)
        shipped = copy.deepcopy(d.nodes)
        nodes = copy.deepcopy(d.nodes)
        nodes[-1]['config']['cfg']['on_failure'] = 'continue'
        nodes.insert(2, _reply('diagreply'))
        nodes.append(_reply('debugreply'))
        d.nodes, d.edges = nodes, _WITH_REPLIES
        d.save(update_fields=['nodes', 'edges'])

        migration.forwards(django_apps, None)
        d.refresh_from_db()
        self.assertEqual(d.edges, _DEBUG_EDGES)
        self.assertEqual(d.nodes, shipped)
        self.assertEqual([n['id'] for n in d.nodes], [n['id'] for n in _DEBUG_NODES])

    def test_a_workflow_that_starts_from_a_mention_is_deleted_and_its_runs_stay(self):
        trigger = {'id': 't', 'type': 'trigger', 'config': {'cfg': {'trigger': 'slack.mention'}}}
        mine = self._wf([trigger], [])
        seeded = self._wf([], [], kind='default', seed_key='slack_mention')
        run = WorkflowRun.objects.create(definition=mine, owner=self.user, project=self.project)
        other = self._wf(
            [{'id': 't', 'type': 'trigger', 'config': {'cfg': {'trigger': 'cron'}}}], []
        )

        migration.forwards(django_apps, None)
        self.assertFalse(WorkflowDefinition.objects.filter(pk__in=[mine.pk, seeded.pk]).exists())
        self.assertTrue(WorkflowDefinition.objects.filter(pk=other.pk).exists())
        run.refresh_from_db()
        self.assertIsNone(run.definition_id)

    def test_a_slack_step_is_bypassed_keeping_each_edges_own_branch(self):
        step = {'id': 'a', 'type': 'agent', 'config': {'cfg': {'on_failure': 'continue'}}}
        end = {'id': 'z', 'type': 'gate', 'config': {'cfg': {}}}
        d = self._wf(
            [step, _reply('r1'), _reply('r2'), end],
            [
                {'source': 'a', 'target': 'r1', 'branch': 'failure'},
                {'source': 'a', 'target': 'r1'},
                {'source': 'r1', 'target': 'r2'},
                {'source': 'r2', 'target': 'z'},
            ],
        )
        migration.forwards(django_apps, None)
        d.refresh_from_db()
        self.assertEqual([n['id'] for n in d.nodes], ['a', 'z'])
        self.assertEqual(
            d.edges,
            [{'source': 'a', 'target': 'z', 'branch': 'failure'}, {'source': 'a', 'target': 'z'}],
        )
        self.assertEqual(d.nodes[0]['config']['cfg']['on_failure'], 'continue')

    def test_a_workflow_with_no_slack_step_is_left_alone(self):
        nodes = [{'id': 'a', 'type': 'action', 'config': {'cfg': {'integration': 'github'}}}]
        d = self._wf(nodes, [], version=3)
        migration.forwards(django_apps, None)
        d.refresh_from_db()
        self.assertEqual((d.nodes, d.version), (nodes, 3))
