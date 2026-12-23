"""agentbuilder 0032 deletes the built-in workflows and fails what was still running on them.

A live run of a built-in workflow, and a live run parked on a removed step, each end failed
with its own reason; a finished run of a built-in workflow stays, with no workflow; a person's
own workflow keeps every step that still exists and loses the removed ones with their links;
its live run on a step that stays is untouched; and the ticket-wait reaper's beat row is gone.

Run:
    infra/scripts/backend_tests.sh agentbuilder.tests.test_0032_workflows_without_defaults
    infra/scripts/backend_tests_sqlite.sh agentbuilder.tests.test_0032_workflows_without_defaults
"""

from django.contrib.auth.models import User
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, tag

from devtools.factories import mkproject_at

BEFORE = [('agentbuilder', '0031_workflows_without_slack')]
AFTER = [('agentbuilder', '0032_workflows_without_defaults')]
#: The devtools tables as they stand under BEFORE.
TABLES = ('devtools', '0216_drop_lessons')
REAPER = 'agentbuilder.tasks.reap_stale_launch_callbacks'
ENDED = 'This workflow was removed in an update, so the run could not finish.'
STEP_GONE = 'A step of this run was removed in an update, so the run could not finish.'


def _node(node_id, kind, **cfg):
    return {'id': node_id, 'type': kind, 'config': {'label': node_id, 'cfg': cfg}}


def _edge(source, target):
    return {'source': source, 'target': target, 'branch': None}


@tag('desktop')
class WorkflowsWithoutDefaults(TransactionTestCase):
    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(target)
        return executor.loader.project_state(target).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_built_in_workflows_go_and_their_live_runs_fail(self):
        apps = self.migrate(BEFORE)
        Definition = apps.get_model('agentbuilder', 'WorkflowDefinition')
        Run = apps.get_model('agentbuilder', 'WorkflowRun')
        Node = apps.get_model('agentbuilder', 'NodeRun')
        Interval = apps.get_model('django_celery_beat', 'IntervalSchedule')
        Task = apps.get_model('django_celery_beat', 'PeriodicTask')
        user = User.objects.create_user('own', 'own@t.com', 'pw')
        own = {'owner_id': user.pk, 'project_id': mkproject_at(TABLES, name='One', owner=user).pk}

        built_in = Definition.objects.create(
            **own, name='Review PR', kind='default', seed_key='pr_review'
        )
        mine = Definition.objects.create(**own, name='Mine')
        live = Run.objects.create(**own, definition=built_in, status='awaiting_approval')
        gate = Node.objects.create(
            run=live, node_id='gate', node_type='gate', status='awaiting_approval'
        )
        done = Run.objects.create(**own, definition=built_in, status='done')
        waiting = Run.objects.create(**own, definition=mine, status='awaiting_approval')
        Node.objects.create(
            run=waiting, node_id='fix', node_type='launch_run', status='awaiting_approval'
        )
        untouched = Run.objects.create(**own, definition=mine, status='awaiting_approval')
        Node.objects.create(
            run=untouched, node_id='gate', node_type='gate', status='awaiting_approval'
        )
        every = Interval.objects.create(every=10, period='minutes')
        Task.objects.create(name='reap launches', task=REAPER, interval=every)

        apps = self.migrate(AFTER)
        Definition = apps.get_model('agentbuilder', 'WorkflowDefinition')
        Run = apps.get_model('agentbuilder', 'WorkflowRun')
        Node = apps.get_model('agentbuilder', 'NodeRun')

        self.assertEqual(list(Definition.objects.values_list('name', flat=True)), ['Mine'])
        runs = {r.pk: r for r in Run.objects.all()}
        self.assertEqual(
            (runs[live.pk].status, runs[live.pk].error, runs[live.pk].definition_id),
            ('failed', ENDED, None),
        )
        self.assertEqual(Node.objects.get(pk=gate.pk).status, 'failed')
        self.assertEqual((runs[done.pk].status, runs[done.pk].definition_id), ('done', None))
        self.assertEqual(
            (runs[waiting.pk].status, runs[waiting.pk].error, runs[waiting.pk].definition_id),
            ('failed', STEP_GONE, mine.pk),
        )
        self.assertEqual(runs[untouched.pk].status, 'awaiting_approval')
        self.assertFalse(
            apps.get_model('django_celery_beat', 'PeriodicTask').objects.filter(task=REAPER)
        )

    def test_a_workflow_that_stays_loses_its_removed_steps(self):
        apps = self.migrate(BEFORE)
        Definition = apps.get_model('agentbuilder', 'WorkflowDefinition')
        Run = apps.get_model('agentbuilder', 'WorkflowRun')
        Node = apps.get_model('agentbuilder', 'NodeRun')
        user = User.objects.create_user('own', 'own@t.com', 'pw')
        own = {'owner_id': user.pk, 'project_id': mkproject_at(TABLES, name='One', owner=user).pk}

        land = _node('land', 'action', integration='github', capability='land_fix')
        mine = Definition.objects.create(
            **own,
            name='Mine',
            nodes=[
                _node('start', 'trigger'),
                _node('read', 'read', integration='github', capability='pr.diff'),
                _node('fix', 'launch_run'),
                _node('wait', 'await_tickets'),
                _node('split', 'branch'),
                land,
                _node('post', 'action', integration='github', capability='post_comment'),
            ],
            edges=[
                _edge('start', 'read'),
                _edge('read', 'fix'),
                _edge('fix', 'wait'),
                _edge('wait', 'split'),
                _edge('split', 'land'),
                _edge('land', 'post'),
            ],
        )
        plain_nodes = [_node('start', 'trigger'), _node('gate', 'gate')]
        plain = Definition.objects.create(
            **own, name='Plain', nodes=plain_nodes, edges=[_edge('start', 'gate')]
        )
        landing = Run.objects.create(
            **own,
            definition=mine,
            status='running',
            spec={'nodes': [{'id': 'land', 'type': 'action', 'config': land['config']['cfg']}]},
        )
        Node.objects.create(run=landing, node_id='land', node_type='action', status='running')
        posting = Run.objects.create(
            **own,
            definition=mine,
            status='running',
            spec={
                'nodes': [
                    {'id': 'post', 'type': 'action', 'config': {'capability': 'post_comment'}}
                ]
            },
        )
        Node.objects.create(run=posting, node_id='post', node_type='action', status='running')
        ahead = Run.objects.create(
            **own,
            definition=mine,
            status='awaiting_approval',
            spec={'nodes': [{'id': 'gate', 'type': 'gate'}, {'id': 'fix', 'type': 'launch_run'}]},
        )
        Node.objects.create(run=ahead, node_id='gate', node_type='gate', status='awaiting_approval')

        apps = self.migrate(AFTER)
        Definition = apps.get_model('agentbuilder', 'WorkflowDefinition')
        Run = apps.get_model('agentbuilder', 'WorkflowRun')

        kept = Definition.objects.get(pk=mine.pk)
        self.assertEqual([n['id'] for n in kept.nodes], ['start', 'read', 'post'])
        self.assertEqual(kept.edges, [_edge('start', 'read')])
        same = Definition.objects.get(pk=plain.pk)
        self.assertEqual((same.nodes, same.edges), (plain_nodes, [_edge('start', 'gate')]))
        runs = {r.pk: r for r in Run.objects.all()}
        self.assertEqual((runs[landing.pk].status, runs[landing.pk].error), ('failed', STEP_GONE))
        self.assertEqual((runs[ahead.pk].status, runs[ahead.pk].error), ('failed', STEP_GONE))
        self.assertEqual(runs[posting.pk].status, 'running')
