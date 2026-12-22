"""R560, the reads beside the chat routes: deleted chats.

infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_privacy_2
"""

from django.test import tag
from django.utils import timezone

from ..models import DevToolsAttachment
from .test_chat_privacy import API, _Two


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
