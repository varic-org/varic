"""0184 turns an agent's proactive interval (hours) into a five-field cron, and back.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_0184_agent_proactive_cron
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_0184_agent_proactive_cron
"""

from datetime import UTC, datetime

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, tag

BEFORE = [('devtools', '0183_agent_workdir')]
AFTER = [('devtools', '0184_agent_proactive_cron')]
STAMP = datetime(2026, 11, 2, 7, 30, tzinfo=UTC)


@tag('desktop')
class AgentProactiveCronMigration(TransactionTestCase):
    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(target)
        return executor.loader.project_state(target).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def schedules(self, apps):
        return dict(apps.get_model('devtools', 'Agent').objects.values_list('name', 'proactive'))

    def test_intervals_become_crons_and_come_back(self):
        Agent = self.migrate(BEFORE).get_model('devtools', 'Agent')
        for name, hours, at in (
            ('off', 0, None),
            ('hourly', 1, STAMP),
            ('four', 4, None),
            ('daily', 24, STAMP),
            ('daily-new', 24, None),
        ):
            Agent.objects.create(name=name, proactive=hours, proactive_at=at)

        apps = self.migrate(AFTER)
        self.assertEqual(
            self.schedules(apps),
            {
                'off': '',
                'hourly': '0 * * * *',
                'four': '0 */4 * * *',
                'daily': '30 7 * * *',
                'daily-new': '0 9 * * *',
            },
        )
        self.assertEqual(
            set(apps.get_model('devtools', 'Agent').objects.values_list('proactive_tz', flat=True)),
            {''},
        )
        stamped = apps.get_model('devtools', 'Agent').objects.get(name='daily').proactive_at
        self.assertEqual(stamped, STAMP)

        apps = self.migrate(BEFORE)
        self.assertEqual(
            self.schedules(apps),
            {'off': 0, 'hourly': 1, 'four': 4, 'daily': 24, 'daily-new': 24},
        )

    def test_a_custom_cron_goes_back_to_daily(self):
        apps = self.migrate(AFTER)
        apps.get_model('devtools', 'Agent').objects.create(name='mine', proactive='15 8 * * 1-5')
        apps = self.migrate(BEFORE)
        self.assertEqual(self.schedules(apps), {'mine': 24})
