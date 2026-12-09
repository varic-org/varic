"""A new chat is in the sidebar from its first frame, not from its answer.

Every streamed turn opens by naming its conversation, so the app lists a new chat while
the reply is still being written -- hosted, and on a box that is not this computer, as on
this one (`chat_detach.outlive`).

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_names_its_conversation
    infra/scripts/backend_tests.sh devtools.tests.test_chat_names_its_conversation
"""

import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import tag

from ..models import DevToolsConversation
from .test_chat_usage_rounds import _MODEL, _Round, _usage
from .test_chat_vendor_rounds import _Base


class _Answers:
    def _next(self, **_kw):
        text = SimpleNamespace(type='text', text='It adds.')
        return _Round([text], 'It adds.', 'end_turn', _usage(10, 3, 0, 0))

    stream = create = _next


@tag('desktop')
class ANewChatIsListedBeforeItsAnswer(_Base):
    def setUp(self):
        super().setUp()
        self.project.provider_pin = ''
        self.project.save(update_fields=['provider_pin'])
        client = SimpleNamespace(messages=_Answers())
        for p in (
            patch('devtools.api._resolve_anthropic_key', return_value='test-key'),
            patch('llm_core.vendor_http.anthropic_client', return_value=client),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_the_first_frame_names_the_new_conversation_already_listed(self):
        res = self.client.post(
            f'/api/devtools/chat/stream/?project_id={self.project.id}',
            data=json.dumps({'message': 'what does add do?', 'model': _MODEL}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200)
        body = iter(res.streaming_content)
        first = json.loads(next(body).decode()[6:])
        conv = str(DevToolsConversation.objects.get().id)
        self.assertEqual(first, {'conversation_id': conv})
        listed = self.client.get(f'/api/devtools/conversations/?project_id={self.project.id}')
        self.assertEqual([c['id'] for c in listed.json()], [conv])
        rest = b''.join(body).decode()
        frames = [json.loads(x[6:]) for x in rest.split('\n\n') if x.startswith('data: ')]
        self.assertTrue(frames[-1].get('done'), frames[-1])
        self.assertEqual([f for f in frames if set(f) == {'conversation_id'}], [])
