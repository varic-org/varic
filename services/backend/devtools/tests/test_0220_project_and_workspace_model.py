"""Migrations 0220 + 0221 on a database that holds harnesses: each project and workspace keeps
the model its harness wrote with, then the harness table and its columns go.

    infra/scripts/backend_tests.sh devtools.tests.test_0220_project_and_workspace_model
"""

from django.contrib.auth.models import User
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, tag

from devtools.factories import mkproject_at
from devtools.model_catalog_gen import model_for_tier

BEFORE = [('devtools', '0219_drop_project_knowledge')]
AFTER = [('devtools', '0221_drop_harnesses')]


@tag('desktop')
class ProjectAndWorkspaceModel(TransactionTestCase):
    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(target)
        return executor.loader.project_state(target).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_each_keeps_the_model_its_harness_wrote_with(self):
        apps = self.migrate(BEFORE)
        Harness = apps.get_model('devtools', 'DevToolsHarness')
        user = User.objects.create_user('own', 'own@t.com', 'pw')
        row = {'worker_model': 'claude-sonnet-5-5', 'review_model': 'claude-opus-5-5'}
        Harness.objects.get_or_create(pk='codex', defaults={'name': 'ChatGPT', 'is_builtin': True,
                                                            **row})  # fmt: skip
        mine = Harness.objects.create(pk='abc', name='Mine', owner_id=user.pk,
                                      worker_model='endpoint/qwen3:8b', review_model='x')  # fmt: skip
        own = mkproject_at(BEFORE[0], name='Own', owner=user, harness_id=mine.pk)
        Workspace = apps.get_model('devtools', 'Workspace')
        ws = Workspace.objects.get(pk=own.workspace_id)
        Workspace.objects.filter(pk=ws.pk).update(harness_id='codex')
        inherits = mkproject_at(BEFORE[0], name='Inherits', owner=user)
        other = User.objects.create_user('two', 'two@t.com', 'pw')
        pinned = mkproject_at(BEFORE[0], name='Pinned', owner=other, provider_pin='google')
        bare = mkproject_at(BEFORE[0], name='Bare', owner=User.objects.create_user('3', '3@t.c'))

        apps = self.migrate(AFTER)

        Project = apps.get_model('devtools', 'Project')
        model = {p.pk: p.model for p in Project.objects.all()}
        self.assertEqual(model[own.pk], 'endpoint/qwen3:8b')
        self.assertEqual(model[inherits.pk], model_for_tier('mid', 'openai'))
        self.assertEqual(model[pinned.pk], model_for_tier('mid', 'google'))
        self.assertEqual(model[bare.pk], '')
        self.assertEqual(
            apps.get_model('devtools', 'Workspace').objects.get(pk=ws.pk).model,
            model_for_tier('mid', 'openai'),
        )
        self.assertNotIn('devtools_devtoolsharness', connection.introspection.table_names())
