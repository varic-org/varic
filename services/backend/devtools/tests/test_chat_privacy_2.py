"""R560, the reads beside the chat routes: extraction, deleted chats, Build from a plan.

infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_privacy_2
"""

import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import Client, tag
from django.utils import timezone

from llm_core import vendor_complete

from ..factories import mkproject, workspace_for
from ..models import DevToolsAttachment, DevToolsExtractedTicket, DevToolsPlan, DevToolsTicket
from .test_chat_privacy import API, _Two
from .test_knowledge_prompt import _SINGLE

SECRET = 'ann-only highlighted secret'
TITLE = 'Ann private converted title'


@tag('desktop')
class ExtractSingleTicketReadsOnlyTheReadableChatTests(_Two):
    def _private(self):
        conv = self._chat(self.ann, self.project)
        conv.messages.update(highlighted=True, content=SECRET)
        DevToolsExtractedTicket.objects.create(
            title=TITLE,
            what_to_do='x',
            status=DevToolsExtractedTicket.Status.CONVERTED,
            created_from_conversation_id=str(conv.id),
        )
        return conv

    def _system(self, client, project, conv_id):
        sink = []

        def answer(provider, model, api_key, prompt, *, system='', **kw):
            sink.append(system)
            return vendor_complete.CompletionResult(_SINGLE, model)

        with (
            patch('devtools.api._resolve_anthropic_key', return_value='sk-test'),
            patch.object(vendor_complete, 'complete', side_effect=answer),
        ):
            resp = client.post(
                f'{API}/chat/extract-single-ticket/?project_id={project.id}',
                data=json.dumps({'conversation_id': conv_id, 'conversation_text': 'add alerts'}),
                content_type='application/json',
            )
        self.assertEqual(resp.status_code, 200, resp.content[:300])
        return sink[0]

    def test_the_author_gets_her_highlights_and_converted_titles(self):
        conv = self._private()
        system = self._system(self.a, self.project, str(conv.id))
        self.assertIn(SECRET, system)
        self.assertIn(TITLE, system)

    def test_another_member_naming_a_private_chat_gets_nothing_of_it(self):
        conv = self._private()
        system = self._system(self.b, self.project, str(conv.id))
        self.assertNotIn(SECRET, system)
        self.assertNotIn(TITLE, system)

    def test_a_chat_of_another_workspace_is_refused(self):
        conv = self._private()
        eve = User.objects.create_user('eve', 'e@t.com', 'pw')
        workspace_for(eve)
        theirs = mkproject(name='E', owner=eve, execution_mode='cloud')
        c = Client()
        c.force_login(eve)
        system = self._system(c, theirs, str(conv.id))
        self.assertNotIn(SECRET, system)
        self.assertNotIn(TITLE, system)


@tag('desktop')
class DeletedChatsAreGoneTests(_Two):
    def test_a_shared_chat_its_author_deleted_is_not_read_or_copied(self):
        conv = self._chat(self.ann, visibility='shared')
        self.assertEqual(self._ws(self.b, 'get', conv, 'messages/').status_code, 200)
        conv.is_deleted = True
        conv.deleted_at = timezone.now()
        conv.save()
        self.assertEqual(self._ws(self.b, 'get', conv, 'messages/').status_code, 404)
        self.assertEqual(self._ws(self.b, 'post', conv, 'copy/').status_code, 404)
        self.assertEqual(self._ws(self.a, 'get', conv, 'messages/').status_code, 404)

    def test_an_attachment_of_a_deleted_projects_chat_is_not_served(self):
        conv = self._chat(self.ann, self.project, visibility='shared')
        att = DevToolsAttachment.objects.create(
            project=self.project,
            conversation=conv,
            message=conv.messages.first(),
            name='a.txt',
            data=b'secret',
            size=6,
        )
        url = f'{API}/attachments/{att.id}/'
        self.assertEqual(self.a.get(url).status_code, 200)
        self.project.deleted_at = timezone.now()
        self.project.save(update_fields=['deleted_at'])
        self.assertEqual(self.a.get(url).status_code, 404)


@tag('desktop')
class BuildFromAPlanIsTheAuthorsTests(_Two):
    def _batch(self, client, conv, plan):
        return client.post(
            f'{API}/tickets/batch/?project_id={self.project.id}',
            data=json.dumps(
                {
                    'conversation_id': str(conv.id),
                    'plan_id': plan.message_id,
                    'tickets': [
                        {
                            'what_to_do': 'w',
                            'acceptance_criteria': [],
                            'prerequisites': [],
                            'notes': '',
                        }
                    ],
                }
            ),
            content_type='application/json',
        )

    def _plan(self, conv):
        msg = conv.messages.get(role='assistant')
        return DevToolsPlan.objects.create(
            project=self.project, conversation=conv, message_id=str(msg.id), title='p', content='c'
        )

    def test_another_member_cannot_build_a_private_or_shared_plan(self):
        for visibility, status in (('private', 404), ('shared', 403)):
            conv = self._chat(self.ann, self.project, visibility=visibility)
            plan = self._plan(conv)
            resp = self._batch(self.b, conv, plan)
            self.assertEqual(resp.status_code, status, (visibility, resp.content))
            plan.refresh_from_db()
            self.assertIsNone(plan.built_at, visibility)
        self.assertFalse(DevToolsTicket.objects.exists())

    def test_the_author_builds_her_plan(self):
        conv = self._chat(self.ann, self.project)
        plan = self._plan(conv)
        resp = self._batch(self.a, conv, plan)
        self.assertEqual(resp.status_code, 200, resp.content)
        plan.refresh_from_db()
        self.assertIsNotNone(plan.built_at)
