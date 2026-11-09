"""List routes cost the same number of queries for one row as for many: the conversation list
reads no transcript, the workspace list no per-row count or harness.

    infra/scripts/backend_tests.sh devtools.tests.test_list_queries
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_list_queries
"""

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase, tag
from django.test.utils import CaptureQueriesContext

from ..factories import builtin_harness, mkproject, workspace_for
from ..models import DevToolsConversation, DevToolsMessage, Workspace, WorkspaceMembership


def _queries(fn) -> int:
    with CaptureQueriesContext(connection) as ctx:
        fn()
    return len(ctx.captured_queries)


@tag('desktop')
class ConversationListTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.project = mkproject(owner=self.user, name='p')
        self.client.force_login(self.user)
        self.url = f'/api/devtools/conversations/?project_id={self.project.id}'

    def chat(self, n_messages, title='c'):
        conv = DevToolsConversation.objects.create(
            owner=self.user, workspace=self.project.workspace, project=self.project, title=title
        )
        for i in range(n_messages):
            role = 'user' if i % 2 == 0 else 'assistant'
            DevToolsMessage.objects.create(conversation=conv, role=role, content=f'{role} {i}')
        return conv

    def get(self):
        res = self.client.get(self.url)
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def test_many_chats_of_long_transcripts_cost_what_one_does(self):
        self.chat(2)
        one = _queries(self.get)
        for i in range(5):
            self.chat(30, title=f'c{i}')
        with self.assertNumQueries(one), CaptureQueriesContext(connection) as ctx:
            rows = self.get()
        self.assertEqual(len(rows), 6)
        # A transcript is never loaded to build a row: no read of the messages of the listed chats.
        loads = [q['sql'] for q in ctx.captured_queries if '"conversation_id" IN (' in q['sql']]
        self.assertEqual(loads, [])

    def test_a_row_says_the_same_as_its_transcript(self):
        conv = self.chat(0)
        DevToolsMessage.objects.create(conversation=conv, role='user', content='q' * 100)
        DevToolsMessage.objects.create(conversation=conv, role='assistant', content='first')
        DevToolsMessage.objects.create(conversation=conv, role='user', content='again')
        DevToolsMessage.objects.create(
            conversation=conv, role='assistant', content='\n  ' + 'a' * 130 + '  '
        )
        (row,) = self.get()
        self.assertEqual(row['preview'], 'q' * 80 + '…')
        self.assertEqual(row['last_agent_snippet'], 'a' * 120 + '…')
        self.assertEqual(row['message_count'], 4)
        self.assertFalse(row['unsynced'])

    def test_an_empty_chat_reads_as_one(self):
        self.chat(0)
        (row,) = self.get()
        self.assertEqual(
            (row['preview'], row['last_agent_snippet'], row['message_count']),
            ('Empty conversation', None, 0),
        )


@tag('desktop')
class WorkspaceListTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(self.user)
        self.harness = builtin_harness('claude')

    def join(self, i):
        ws = Workspace.objects.create(
            name=f'W{i}', slug=f'w{i}', created_by=self.user, harness=self.harness
        )
        WorkspaceMembership.objects.create(
            workspace=ws, user=self.user, role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )  # fmt: skip
        other = User.objects.create_user(f'o{i}', f'o{i}@example.com', 'pw')
        WorkspaceMembership.objects.create(
            workspace=ws, user=other, status=WorkspaceMembership.Status.ACTIVE
        )
        return ws

    def get(self):
        res = self.client.get('/api/devtools/workspaces/')
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def test_many_workspaces_cost_what_one_does(self):
        workspace_for(self.user)
        one = _queries(self.get)
        for i in range(4):
            self.join(i)
        with self.assertNumQueries(one):
            rows = self.get()
        self.assertEqual(len(rows), 5)
        joined = [r for r in rows if r['name'].startswith('W')]
        self.assertTrue(all(r['harness_name'] and r['member_count'] == 2 for r in joined), joined)
