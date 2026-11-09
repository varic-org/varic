"""A turn's FILE OUTPUT rides the assistant message through the attachments store and is
served as a download — cloud twin of orchestrator.tests.test_chat_turn_output
(GENERAL_CHAT_SPLIT_PLAN Phase 4, D3a — R412 proposal; parity §5 of the plan).

DB-GATED: Django TestCases needing the Postgres `db` host.
Run: infra/scripts/backend_tests.sh devtools.tests.test_chat_turn_output

Reuses test_attachments' AttachmentChatBase (fake Anthropic client). The store call is the
contract: `chat_output.persist_turn_output(project, message, name, media_type, data)` returns
`{'id', 'kind': 'file', 'name', 'size', 'url'}`, the transcript shows it on the ASSISTANT
message (metadata only), and the url answers with `Content-Disposition: attachment` — the
existing serve route (`api/attachments.py`), which already refuses non-members.
"""

from ..models import DevToolsMessage
from .test_attachments import AttachmentChatBase

CSV = b'id,name\n1,a\n2,b\n'


class TurnOutputTest(AttachmentChatBase):
    def _assistant(self):
        resp = self._chat([], message='export users as csv')
        self.assertEqual(resp.status_code, 200, resp.content[:300])
        cid = resp.json()['conversation_id']
        return cid, DevToolsMessage.objects.get(
            conversation_id=cid, role=DevToolsMessage.Role.ASSISTANT
        )

    def _persist(self, message):
        from .. import chat_output

        return chat_output.persist_turn_output(self.project, message, 'users.csv', 'text/csv', CSV)

    def _messages(self, cid):
        return self.client.get(
            f'/api/devtools/conversations/{cid}/messages/?project_id={self.project.id}'
        ).json()['messages']

    def test_the_file_rides_the_assistant_message_as_a_download_ref(self):
        cid, message = self._assistant()
        ref = self._persist(message)
        after = [m for m in self._messages(cid) if m['id'] == str(message.id)][0]
        [att] = after['attachments']
        self.assertEqual(
            (att['id'], att['kind'], att['name'], att['size']),
            (ref['id'], 'file', 'users.csv', len(CSV)),
        )
        self.assertNotIn('data', att)
        self.assertEqual(ref['url'], att['url'])

    def test_the_download_is_served_as_an_attachment_with_the_bytes(self):
        _cid, message = self._assistant()
        ref = self._persist(message)
        got = self.client.get(ref['url'])
        self.assertEqual(got.status_code, 200)
        self.assertTrue(
            got['Content-Disposition'].startswith('attachment;'), got['Content-Disposition']
        )
        self.assertIn('users.csv', got['Content-Disposition'])
        self.assertEqual(got.content, CSV)


class WorkspaceTurnOutputTest(AttachmentChatBase):
    """The workspace AI Chat (no project) can hand back a file too: it is offered the
    turn-output and database tools -- never the code tools -- and the file is stored with
    no project and served from the workspace."""

    def test_a_workspace_chat_writes_a_file_and_it_downloads(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from .test_chat_usage_rounds import _Round, _usage

        seen = []
        write = SimpleNamespace(
            type='tool_use',
            id='t1',
            name='write_output',
            input={'name': 'users.csv', 'media_type': 'text/csv', 'content': CSV.decode()},
        )

        def stream(**kw):
            seen.append(kw)
            if len(seen) == 1:
                return _Round([write], '', 'tool_use', _usage(10, 5, 0, 0))
            text = SimpleNamespace(type='text', text='Here it is.')
            return _Round([text], 'Here it is.', 'end_turn', _usage(10, 5, 0, 0))

        client = SimpleNamespace(messages=SimpleNamespace(stream=stream, create=stream))
        with (
            patch('devtools.chat_workspace.claude_key', return_value='test-key'),
            patch('llm_core.vendor_http.anthropic_client', return_value=client),
        ):
            resp = self.client.post(
                f'/api/devtools/workspaces/{self.project.workspace_id}/chat/stream/',
                {'message': 'export users as csv', 'model': 'claude-haiku-4-5-20251001'},
                content_type='application/json',
            )
            self.assertEqual(resp.status_code, 200, b'' if resp.streaming else resp.content)
            body = b''.join(resp.streaming_content).decode()
        offered = [t['name'] for t in seen[0]['tools']]
        self.assertIn('write_output', offered)
        self.assertIn('query_database', offered)
        self.assertNotIn('read_file', offered)
        message = DevToolsMessage.objects.get(role=DevToolsMessage.Role.ASSISTANT)
        self.assertIsNone(message.conversation.project_id)
        [ref] = message.sources['files']
        self.assertIn(ref['url'], body)
        self.assertNotIn('project_id', ref['url'])
        got = self.client.get(ref['url'])
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.content, CSV)
