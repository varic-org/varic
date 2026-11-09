"""0166 is reversible with member passes in the table (the desktop upgrade gate rolls back the
last three devtools migrations): the reverse drops them, and their usage, before `host_work`
is NOT NULL again; job tokens survive both ways.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_member_pass_migration
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_member_pass_migration
"""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, tag
from django.utils import timezone

BEFORE = [('devtools', '0169_workspace_ai_settings')]
AFTER = [('devtools', '0170_member_llm_pass')]


@tag('desktop')
class MemberPassMigration(TransactionTestCase):
    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(target)
        return executor.loader.project_state(target).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_down_and_up_with_a_member_pass_present(self):
        apps = self.migrate(AFTER)
        User = apps.get_model('auth', 'User')
        Workspace = apps.get_model('devtools', 'Workspace')
        HostWork = apps.get_model('devtools', 'HostWork')
        Token = apps.get_model('devtools', 'JobLlmToken')
        Usage = apps.get_model('devtools', 'LlmProxyUsage')
        user = User.objects.create(username='m')
        ws = Workspace.objects.create(name='W', slug='w', created_by=user)
        work = HostWork.objects.create(workspace=ws, kind='setup')
        later = timezone.now() + timezone.timedelta(hours=1)
        common = {'workspace': ws, 'expires_at': later, 'spend_cap_usd': 25, 'vendors': []}
        job = Token.objects.create(token_hash='j', prefix='vjt_', host_work=work, **common)
        member = Token.objects.create(
            token_hash='m', prefix='vmp_', kind='member', user=user, **common
        )
        Usage.objects.create(
            token=member, workspace=ws, vendor='anthropic', path='v1/messages', status=200
        )

        apps = self.migrate(BEFORE)
        self.assertEqual(
            list(apps.get_model('devtools', 'JobLlmToken').objects.values_list('pk', flat=True)),
            [job.pk],
        )
        self.assertFalse(apps.get_model('devtools', 'LlmProxyUsage').objects.exists())

        apps = self.migrate(AFTER)
        self.assertEqual(apps.get_model('devtools', 'JobLlmToken').objects.get().kind, 'job')
