"""Retry answers the failed turn's own message; it never writes the message twice (R137).

A turn whose model call fails stores the person's message and no answer. Retry sends the
same text again on the same conversation: that turn answers the stored message, so the
chat holds it once, followed by the answer.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_retry
    infra/scripts/backend_tests.sh devtools.tests.test_chat_retry
"""

from types import SimpleNamespace
from unittest.mock import patch

from django.test import tag

from .. import subscription_llm
from ..models import DevToolsConversation, DevToolsMessage
from ..subscription_harness import _OnTheSubscription, frames
from .test_chat_usage_rounds import _MODEL, _Round, _usage
from .test_chat_vendor_rounds import _Base


class _FailsOnce:
    def __init__(self):
        self.calls = 0

    def _next(self, **_kw):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError('upstream overloaded')
        text = SimpleNamespace(type='text', text='It adds.')
        return _Round([text], 'It adds.', 'end_turn', _usage(10, 3, 0, 0))

    stream = create = _next


@tag('desktop')
class RetryAnswersTheSameMessage(_Base):
    def setUp(self):
        super().setUp()
        self.project.provider_pin = ''
        self.project.save(update_fields=['provider_pin'])
        self.model = _FailsOnce()
        client = SimpleNamespace(messages=self.model)
        for p in (
            patch('devtools.api._resolve_anthropic_key', return_value='test-key'),
            patch('llm_core.vendor_http.anthropic_client', return_value=client),
        ):
            p.start()
            self.addCleanup(p.stop)

    def send(self, message, conversation_id=None):
        body = {'message': message, 'model': _MODEL, 'conversation_id': conversation_id}
        res = self._post(body)
        self.assertEqual(res.status_code, 200)
        return self._frames(res)

    def rows(self):
        return list(DevToolsMessage.objects.values_list('role', 'content'))

    def test_a_retry_after_a_failed_turn_leaves_one_user_row_and_the_answer(self):
        first = self.send('what does add do?')
        self.assertIn('error', first[-1])
        conv = DevToolsMessage.objects.get(role='user').conversation_id
        done = self.send('what does add do?', str(conv))[-1]
        self.assertTrue(done.get('done'), done)
        self.assertEqual(
            [r for r in self.rows() if r[0] != 'error'],
            [('user', 'what does add do?'), ('assistant', 'It adds.')],
        )

    def test_a_failed_first_turn_names_its_conversation_so_retry_reuses_it(self):
        failed = self.send('what does add do?')[-1]
        self.assertIn('error', failed)
        conv = failed.get('conversation_id')
        self.assertEqual(conv, str(DevToolsMessage.objects.get(role='user').conversation_id))
        done = self.send('what does add do?', conv)[-1]
        self.assertEqual(done.get('conversation_id'), conv)
        self.assertEqual(DevToolsMessage.objects.filter(role='user').count(), 1)
        self.assertEqual(DevToolsConversation.objects.count(), 1)

    def test_a_retry_whose_text_differs_only_by_surrounding_whitespace_is_the_same_message(self):
        self.send('what does add do?')
        conv = DevToolsMessage.objects.get(role='user').conversation_id
        self.send('  what does add do?\n', str(conv))
        self.assertEqual(DevToolsMessage.objects.filter(role='user').count(), 1)

    def test_the_same_text_after_an_answer_is_a_new_message(self):
        self.model.calls = 1
        self.send('again?')
        conv = DevToolsMessage.objects.get(role='user').conversation_id
        self.send('again?', str(conv))
        self.assertEqual(
            [role for role, _ in self.rows()], ['user', 'assistant', 'user', 'assistant']
        )


class RetryAfterARefusalAboveTheStream(_OnTheSubscription):
    """A first turn refused before streaming (both subscription turns taken) has still made
    its conversation and stored the message: the 429 names that conversation, so Retry posts
    there instead of starting a second chat."""

    def test_the_refusal_names_its_conversation_and_retry_reuses_it(self):
        held = [subscription_llm.reserve(), subscription_llm.reserve()]
        try:
            res = self.send('Where is the total?')
        finally:
            for slot in held:
                slot.release()
        self.assertEqual(res.status_code, 429)
        conv = str(DevToolsConversation.objects.get().id)
        self.assertEqual(res.json(), {'detail': subscription_llm.BUSY, 'conversation_id': conv})
        done = frames(self.send('Where is the total?', conversation_id=conv))[-1]
        self.assertEqual(done.get('conversation_id'), conv)
        self.assertEqual(DevToolsConversation.objects.count(), 1)
        self.assertEqual(DevToolsMessage.objects.filter(role='user').count(), 1)
