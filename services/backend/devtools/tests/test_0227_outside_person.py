"""Migrations 0227 + 0228 on a database whose usage rows carry a channel person's name, email and
id: each becomes one outside person per workspace, channel and id, linked to the member the row
counted under (else matched by email when the channel vouches), then the copied columns go.

    SQLITE_LANE_ALL=1 bash infra/scripts/backend_tests_sqlite.sh devtools.tests.test_0227_outside_person
"""

from django.contrib.auth.models import User
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, tag
from django.utils import timezone

from devtools.factories import mkproject_at

BEFORE = [('devtools', '0226_agent_posts_to')]
AFTER = [('devtools', '0228_drop_agentusage_invoker')]


@tag('desktop')
class OutsidePersonBackfill(TransactionTestCase):
    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(target)
        return executor.loader.project_state(target).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_old_rows_become_people_linked_as_they_were_counted(self):
        apps = self.migrate(BEFORE)
        owner = User.objects.create_user('own', 'own@t.com', 'pw')
        ash = User.objects.create_user('ash', 'ash@acme.io', 'pw')
        project = mkproject_at(BEFORE[0], name='P', owner=owner)
        apps.get_model('devtools', 'WorkspaceMembership').objects.create(
            workspace_id=project.workspace_id, user_id=ash.pk, status='active'
        )
        agent = apps.get_model('devtools', 'Agent').objects.create(
            project_id=project.pk, workspace_id=project.workspace_id, name='A'
        )
        Usage = apps.get_model('devtools', 'AgentUsage')

        def row(**person):
            return Usage.objects.create(agent_id=agent.pk, session=1, source='trigger',
                                        status='done', priced_by='harness',
                                        ended_at=timezone.now(), **person).pk  # fmt: skip

        counted = row(invoked_by_id=owner.pk, invoker_name='Own', invoker_ref='U1', via='slack')
        again = row(invoker_name='Own', invoker_ref='U1', via='slack')
        row(invoker_name='Owen', invoker_email='Owen@T.com', invoker_ref='U1', via='slack')
        matched = row(invoker_name='Ash', invoker_email='ASH@acme.io', invoker_ref='U2',
                      via='slack')  # fmt: skip
        hook = row(invoker_name='Bot', invoker_email='ash@acme.io', invoker_ref='b', via='webhook')
        app = row(invoked_by_id=owner.pk, invoker_name='Own', via='app')

        apps = self.migrate(AFTER)

        Usage = apps.get_model('devtools', 'AgentUsage')
        person = {u.pk: u.person for u in Usage.objects.select_related('person')}
        self.assertEqual(person[counted].pk, person[again].pk)
        self.assertEqual((person[counted].user_id, person[counted].linked_how), (owner.pk, 'auto'))
        self.assertEqual((person[counted].name, person[counted].email), ('Owen', 'owen@t.com'))
        self.assertEqual((person[matched].user_id, person[matched].vouched), (ash.pk, True))
        self.assertEqual((person[hook].user_id, person[hook].vouched), (None, False))
        self.assertIsNone(person[app])
        self.assertEqual(apps.get_model('devtools', 'OutsidePerson').objects.count(), 3)
        columns = [c.name for c in connection.introspection.get_table_description(
            connection.cursor(), 'devtools_agentusage')]  # fmt: skip
        self.assertNotIn('invoker_ref', columns)
