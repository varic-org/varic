"""0204 goes back with data: the re-added client ids are distinct, so their unique pairs hold.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_0204_reverse
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_0204_reverse
"""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, tag

BEFORE = [('devtools', '0203_project_drop_execution_mode')]
AFTER = [('devtools', '0204_drop_workspace_tags_and_team_pass')]


@tag('desktop')
class DropTagsReverse(TransactionTestCase):
    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(target)
        return executor.loader.project_state(target).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_two_chats_of_one_owner_go_back(self):
        apps = self.migrate(AFTER)
        owner = apps.get_model('auth', 'User').objects.create(username='me')
        ws = apps.get_model('devtools', 'Workspace').objects.create(name='Mine', slug='mine')
        Conversation = apps.get_model('devtools', 'DevToolsConversation')
        Message = apps.get_model('devtools', 'DevToolsMessage')
        for title in ('a', 'b'):
            conv = Conversation.objects.create(owner=owner, workspace=ws, title=title)
            for text in ('one', 'two'):
                Message.objects.create(conversation=conv, role='user', content=text)

        apps = self.migrate(BEFORE)
        convs = apps.get_model('devtools', 'DevToolsConversation').objects.all()
        msgs = apps.get_model('devtools', 'DevToolsMessage').objects.all()
        self.assertEqual(len({c.client_id for c in convs}), 2)
        self.assertEqual(len({m.client_id for m in msgs}), 4)
