"""agentbuilder 0023 moves every live project's integration Connection to its workspace, so
the one Integrations page left (the workspace's) lists it and nothing hidden acts ahead of it.
A workspace then holds ONE GitHub and ONE Slack row (R617): the most recently updated usable
row stays, and a workflow node that named a removed row is pointed at it. A soft-deleted
project's rows are purged, a moved GitHub row keeps no project's `repo`, and named resources
(MCP sources, databases) all stay.

Run:
    infra/scripts/backend_tests.sh agentbuilder.tests.test_connection_workspace_only_migration
    infra/scripts/backend_tests_sqlite.sh agentbuilder.tests.test_connection_workspace_only_migration
"""

import json
from datetime import timedelta

from django.contrib.auth.models import User
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, tag
from django.utils import timezone

from credentials_core import Verdict, stamps
from devtools.crypto import encrypt
from devtools.factories import mkproject_at, workspace_at
from devtools.models import Project

BEFORE = [('agentbuilder', '0022_skill_workspace')]
AFTER = [('agentbuilder', '0023_connection_workspace_only')]
#: The devtools tables as they stand under BEFORE.
TABLES = ('devtools', '0216_drop_lessons')


@tag('desktop')
class ConnectionWorkspaceOnlyMigration(TransactionTestCase):
    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(target)
        # The table as 0023 leaves it: later migrations add columns the live model carries.
        state = executor.loader.project_state(AFTER).apps
        self.C = state.get_model('agentbuilder', 'Connection')
        self.W = state.get_model('agentbuilder', 'WorkflowDefinition')
        self.Run = state.get_model('agentbuilder', 'WorkflowRun')

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def row(self, project=None, workspace=None, integration='github', age=0, expired=False, **kw):
        public = kw.pop('public_config', {})
        if expired:
            public = {**public, **stamps(Verdict(False, None, 'gone', expired=True), 'now')}
        row = self.C.objects.create(
            owner_id=self.user.id, project_id=project and project.pk, integration=integration,
            workspace_id=workspace and workspace.pk,
            name=kw.pop('name', integration), public_config=public, **kw,
        )  # fmt: skip
        self.C.objects.filter(pk=row.pk).update(updated_at=timezone.now() - timedelta(days=age))
        return row

    def test_project_rows_move_to_the_workspace_and_doubles_resolve(self):
        self.migrate(BEFORE)
        self.user = User.objects.create_user('own', 'own@t.com', 'pw')
        ws = workspace_at(TABLES, self.user)
        one = mkproject_at(TABLES, name='One', owner=self.user)
        two = mkproject_at(TABLES, name='Two', owner=self.user)
        old_github = self.row(project=one, age=3, public_config={'repo': 'acme/one'})
        new_github = self.row(project=two, age=1, public_config={'repo': 'acme/two'})
        live_t1 = self.row(project=one, integration='slack', age=5, public_config={'team_id': 'T1'})
        dead_t1 = self.row(
            project=two, integration='slack', age=1, expired=True, public_config={'team_id': 'T1'}
        )
        other_team = self.row(workspace=ws, integration='slack', public_config={'team_id': 'T2'})
        docs = self.row(project=one, integration='mcp', name='Docs')
        wiki = self.row(project=two, integration='mcp', name='Wiki')
        db = self.row(project=one, integration='database', name='prod-db')
        nowhere = mkproject_at(TABLES, name='Nowhere', owner=self.user, workspace_id=None)
        lost = self.row(project=nowhere, integration='mcp', name='Lost')
        own_ai = self.row(project=one, integration='anthropic')

        with self.assertLogs('varic.agentbuilder', 'WARNING') as said:
            self.migrate(AFTER)
        self.assertIn('removed 1 integration rows of projects in no workspace', said.output[0])

        moved = self.C.objects.exclude(pk=own_ai.pk)
        self.assertFalse(moved.filter(project__isnull=False).exists())
        self.assertEqual(set(moved.values_list('workspace_id', flat=True)), {ws.id})
        kept = set(moved.values_list('pk', flat=True))
        self.assertEqual(kept, {new_github.pk, other_team.pk, docs.pk, wiki.pk, db.pk})
        self.assertNotIn(old_github.pk, kept)  # one GitHub per workspace: the older goes
        self.assertNotIn(live_t1.pk, kept)  # one Slack team per workspace: the most recent stays
        self.assertNotIn(dead_t1.pk, kept)  # newer, but Slack has ended that grant
        self.assertNotIn(lost.pk, kept)  # its project has no workspace to land on
        self.assertNotIn('repo', self.C.objects.get(pk=new_github.pk).public_config)
        own_ai.refresh_from_db()
        self.assertEqual(own_ai.project_id, one.pk)  # an AI account stays the project's own

    def test_a_soft_deleted_projects_rows_are_purged_not_moved(self):
        self.migrate(BEFORE)
        self.user = User.objects.create_user('own', 'own@t.com', 'pw')
        gone = mkproject_at(TABLES, name='Gone', owner=self.user)
        Project.objects.filter(pk=gone.pk).update(deleted_at=timezone.now())
        github = self.row(project=gone)
        docs = self.row(project=gone, integration='mcp', name='Docs')

        self.migrate(AFTER)

        self.assertFalse(self.C.objects.filter(pk__in=[github.pk, docs.pk]).exists())

    def test_a_node_naming_a_removed_row_points_at_the_kept_one(self):
        self.migrate(BEFORE)
        self.user = User.objects.create_user('own', 'own@t.com', 'pw')
        one = mkproject_at(TABLES, name='One', owner=self.user)
        two = mkproject_at(TABLES, name='Two', owner=self.user)
        old = self.row(project=one, age=5)
        new = self.row(project=two, age=1)
        db = self.row(project=one, integration='database', name='prod-db')
        wf = self.W.objects.create(
            owner_id=self.user.pk, project_id=one.pk, name='wf',
            nodes=[
                {'id': 'a', 'config': {'integration': 'github', 'connection': str(old.pk)}},
                {'id': 'b', 'config': {'cfg': {'connection': old.pk}}},
                {'id': 'c', 'config': {'integration': 'database', 'connection': str(db.pk)}},
            ],
        )  # fmt: skip

        self.migrate(AFTER)

        wf.refresh_from_db()
        self.assertEqual(wf.nodes[0]['config']['connection'], str(new.pk))
        self.assertEqual(wf.nodes[1]['config']['cfg']['connection'], new.pk)
        self.assertEqual(wf.nodes[2]['config']['connection'], str(db.pk))

    def test_a_run_that_can_still_resume_replays_the_kept_row(self):
        self.migrate(BEFORE)
        self.user = User.objects.create_user('own', 'own@t.com', 'pw')
        one = mkproject_at(TABLES, name='One', owner=self.user)
        two = mkproject_at(TABLES, name='Two', owner=self.user)
        old = self.row(project=one, age=5)
        new = self.row(project=two, age=1)
        node = {'id': 'r', 'type': 'action', 'config': {'cfg': {'connection': str(old.pk)}}}
        runs = {
            status: self.Run.objects.create(
                owner_id=self.user.id,
                project_id=one.pk,
                status=status,
                spec={'nodes': [node], 'edges': []},
            )  # fmt: skip
            for status in ('awaiting_approval', 'running', 'done')
        }

        self.migrate(AFTER)

        said = {s: r.__class__.objects.get(pk=r.pk).spec['nodes'][0]['config']['cfg']['connection']
                for s, r in runs.items()}  # fmt: skip
        self.assertEqual(said['awaiting_approval'], str(new.pk))
        self.assertEqual(said['running'], str(new.pk))
        self.assertEqual(said['done'], str(old.pk))  # history stays as it ran

    def test_one_github_row_per_workspace_whatever_the_tokens(self):
        self.migrate(BEFORE)
        self.user = User.objects.create_user('own', 'own@t.com', 'pw')
        one = mkproject_at(TABLES, name='One', owner=self.user)
        two = mkproject_at(TABLES, name='Two', owner=self.user)
        three = mkproject_at(TABLES, name='Three', owner=self.user)

        def github(project, token, age):
            row = self.row(project=project, age=age)
            enc = encrypt(json.dumps({'token': token}))
            self.C.objects.filter(pk=row.pk).update(secret_config_enc=enc)
            return row

        work = github(one, 'ghu_work', age=1)
        github(two, 'ghu_personal', age=2)
        github(three, 'ghu_work', age=5)

        self.migrate(AFTER)

        kept = set(self.C.objects.filter(integration='github').values_list('pk', flat=True))
        self.assertEqual(kept, {work.pk})
