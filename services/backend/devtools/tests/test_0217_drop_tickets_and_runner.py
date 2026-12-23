"""Migration 0217 on a database that holds ticket rows: they go with their tables, a
worker stops listing the kind, and a workstream its chat built stays.

    infra/scripts/backend_tests.sh devtools.tests.test_0217_drop_tickets_and_runner
"""

from django.contrib.auth.models import User
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, tag

from devtools.factories import mkproject_at

BEFORE = [('devtools', '0216_drop_lessons')]
AFTER = [('devtools', '0217_drop_tickets_and_runner')]


@tag('desktop')
class DropTicketsAndRunner(TransactionTestCase):
    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(target)
        return executor.loader.project_state(target).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_ticket_rows_go_and_chat_built_workstreams_stay(self):
        apps = self.migrate(BEFORE)
        get = lambda name: apps.get_model('devtools', name)  # noqa: E731
        user = User.objects.create_user('own', 'own@t.com', 'pw')
        project = mkproject_at(BEFORE[0], name='One', owner=user)
        own = {'owner_id': user.pk, 'project_id': project.pk}
        Session = get('RunSession')
        batch = Session.objects.create(**own, name='batch')
        built = Session.objects.create(**own, name='built', build_session=7)
        ticket = get('DevToolsTicket').objects.create(
            **own, id='T-1', type='feature', what_to_do='x', stream=batch
        )
        run = get('Run').objects.create(**own, session=batch)
        get('RunJob').objects.create(**own, run=run, ticket=ticket)
        get('RunnerToken').objects.create(project_id=project.pk)
        host = get('WorkerHost').objects.create(
            name='box', workspace_id=project.workspace_id, work_kinds=['setup', 'tickets']
        )
        Work = get('HostWork')
        base = {'project_id': project.pk, 'workspace_id': project.workspace_id}
        Work.objects.create(**base, kind='tickets')
        kept = Work.objects.create(**base, kind='setup')

        apps = self.migrate(AFTER)

        self.assertEqual(
            list(apps.get_model('devtools', 'RunSession').objects.values_list('pk', flat=True)),
            [built.pk],
        )
        self.assertEqual(
            list(apps.get_model('devtools', 'HostWork').objects.values_list('pk', flat=True)),
            [kept.pk],
        )
        self.assertEqual(
            apps.get_model('devtools', 'WorkerHost').objects.get(pk=host.pk).work_kinds, ['setup']
        )
        gone = {
            'devtools_devtoolsticket',
            'devtools_run',
            'devtools_runjob',
            'devtools_runnertoken',
        }
        self.assertFalse(gone & set(connection.introspection.table_names()))
