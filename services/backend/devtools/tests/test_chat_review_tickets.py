""" "Draft fix tickets" drafts the FIXES for a review's findings, not the work under review.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_review_tickets
    infra/scripts/backend_tests.sh devtools.tests.test_chat_review_tickets

A review lives in a workstream chat, which is where the feature itself was discussed. The
app sends the review's message id (`review_id`) with the extraction; the server must make
that review the authoritative source, or the tickets drafted are for work already built.
The real `/chat/extract-tickets/` route; only the model is replaced, and it remembers the
system prompt it was handed.
"""

from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, tag

from llm_core import vendor_complete

from .. import plans as plans_mod
from ..chat_review_harness import fence
from ..factories import give_anthropic, mkproject
from ..models import DevToolsConversation, DevToolsMessage

REVIEW = fence(1, ['app/pricing.py'])
OPENS = '=== THE REVIEW (authoritative) ==='


@tag('desktop')
class DraftFixTickets(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('owner@example.com', password='x')
        self.client.force_login(self.user)
        self.project = mkproject(owner=self.user, name='P', github_repo='octo/hello')
        give_anthropic(self.project, 'sk-ant-api03-FAKE-review-tickets', validated=True)
        self.conversation = self.talk(self.project)
        self.review = self.say(self.conversation, 'assistant', REVIEW)
        self.prompts = []
        patcher = patch.object(vendor_complete, 'complete', side_effect=self.answer)
        patcher.start()
        self.addCleanup(patcher.stop)

    def talk(self, project):
        conversation = DevToolsConversation.objects.create(
            owner=self.user, project=project, model='claude-sonnet-4-6'
        )
        self.say(conversation, 'user', 'Build the checkout tax change.')
        return conversation

    def say(self, conversation, role, content):
        return DevToolsMessage.objects.create(conversation=conversation, role=role, content=content)

    def answer(self, provider, model, api_key, prompt, *, system='', **kw):
        self.prompts.append(system)
        return vendor_complete.CompletionResult('[{"what_to_do": "Fix the tax"}]', model)

    def draft(self, **body):
        res = self.client.post(
            f'/api/devtools/chat/extract-tickets/?project_id={self.project.id}',
            {'conversation_id': str(self.conversation.id), **body},
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        return self.prompts[-1]

    def test_draft_fix_tickets_drafts_the_findings_not_the_work_under_review(self):
        plain = self.draft()
        prompt = self.draft(review_id=str(self.review.id))
        self.assertTrue(prompt.startswith(OPENS), prompt[:80])
        self.assertIn('1. [bug] app/pricing.py: TAX is 5.', prompt)
        self.assertNotIn('varic-review', prompt)
        self.assertNotIn('files_reviewed', prompt)
        # Everything after the review is the ordinary extraction prompt, untouched.
        self.assertTrue(prompt.endswith(plain))

    def test_a_message_from_another_conversation_seeds_nothing(self):
        plain = self.draft()
        elsewhere = self.say(self.talk(self.project), 'assistant', REVIEW)
        typed = self.say(self.conversation, 'user', REVIEW)
        for review_id in (str(elsewhere.id), str(typed.id), 'not-an-id', '999999'):
            with self.subTest(review_id=review_id):
                self.assertEqual(self.draft(review_id=review_id), plain)

    def test_a_reply_that_is_not_a_review_seeds_nothing(self):
        plain = self.draft()
        twice = REVIEW + '\n\n' + REVIEW.split('## Not reviewed')[1]
        for name, content in (
            ('an ordinary answer', 'Sure, tax is in app/pricing.py.'),
            ('two blocks', twice),
        ):
            with self.subTest(name):
                reply = self.say(self.conversation, 'assistant', content)
                self.assertEqual(self.draft(review_id=str(reply.id)), plain)

    def test_a_plan_and_a_review_never_both_win(self):
        plan_message = self.say(self.conversation, 'assistant', 'the plan turn')
        plans_mod.create_plan(
            self.project,
            self.conversation,
            message_id=str(plan_message.id),
            title='T',
            content='THE APPROVED PLAN',
        )
        prompt = self.draft(plan_id=str(plan_message.id), review_id=str(self.review.id))
        self.assertTrue(prompt.startswith('=== THE PLAN (authoritative) ==='), prompt[:80])
        self.assertNotIn(OPENS, prompt)
