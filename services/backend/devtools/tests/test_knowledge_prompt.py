"""KB v1, injection surface 1: the extraction prompts
(docs/private/VERTICALS_TO_KNOWLEDGE_PLAN.md §2.4).

All three extraction endpoints (extract-ticket, extract-tickets, extract-single-ticket) must
carry the blessed intent block in their SYSTEM prompt, add nothing at all when the KB is
empty, and never leak an unblessed entry. The `_Fake*` trio below is what makes that
assertable: it captures the `system=` kwarg the real Anthropic client would have been given.

Surface 2 was the preview build brief and went with the feature (2026-09-20) — see the note
where its class stood. Surface 3 (the runner claim) is test_knowledge_claim.
"""

import json as _json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from llm_core import vendor_complete

from ..factories import mkproject
from ..harness.knowledge import _entry
from ..knowledge import KB_HEADING
from ..models import DevToolsConversation, DevToolsMessage, ProjectKnowledge

# ───────────── injection surface 1: chat → ticket extraction ─────────────────
_ONE_TICKET = _json.dumps(
    {'what_to_do': 'do it', 'acceptance_criteria': ['works'], 'prerequisites': [], 'notes': ''}
)
_TICKET_LIST = _json.dumps(
    [
        {
            'local_id': None,
            'what_to_do': 'do it',
            'acceptance_criteria': ['works'],
            'prerequisites': [],
            'notes': '',
        }
    ]
)
_SINGLE = _json.dumps(
    {
        'is_duplicate': False,
        'title': 'T',
        'what_to_do': 'do it',
        'acceptance_criteria': ['works'],
        'prerequisites': [],
        'notes': '',
    }
)


class ExtractionInjectionTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('maintainer', 'f@t.com', 'pw')
        # The extraction endpoints resolve the project through access_q (workspace
        # membership), so a bare Project row is unreachable — hence factories.mkproject.
        self.project = mkproject(name='P', owner=self.user)
        self.conv = DevToolsConversation.objects.create(
            title='chat',
            owner=self.user,
            project=self.project,
        )
        self.conv_id = str(self.conv.id)
        DevToolsMessage.objects.create(
            conversation=self.conv,
            role='user',
            content='we should add alerts',
            timestamp=timezone.now(),
        )
        self.client = Client()
        self.client.force_login(self.user)

    def _systems(self, url, body, payload):
        sink = []

        def answer(provider, model, api_key, prompt, *, system='', **kw):
            sink.append(system)
            return vendor_complete.CompletionResult(payload, model)

        with (
            patch('devtools.api._resolve_anthropic_key', return_value='sk-test'),
            patch.object(vendor_complete, 'complete', side_effect=answer),
        ):
            resp = self.client.post(url, data=_json.dumps(body), content_type='application/json')
        self.assertEqual(resp.status_code, 200, resp.content[:300])
        return sink

    def _cases(self):
        pid = self.project.id
        return [
            (
                f'/api/devtools/chat/extract-ticket/?project_id={pid}',
                {'conversation_id': self.conv_id},
                _ONE_TICKET,
            ),
            (
                f'/api/devtools/chat/extract-tickets/?project_id={pid}',
                {'conversation_id': self.conv_id},
                _TICKET_LIST,
            ),
            (
                f'/api/devtools/chat/extract-single-ticket/?project_id={pid}',
                {'conversation_id': self.conv_id, 'conversation_text': 'we should add alerts'},
                _SINGLE,
            ),
        ]

    def test_blessed_intent_reaches_every_extraction_prompt(self):
        _entry(self.project, self.user, 'Users are retail investors in India.')
        for url, body, payload in self._cases():
            with self.subTest(url=url):
                systems = self._systems(url, body, payload)
                self.assertTrue(systems)
                self.assertIn(KB_HEADING, systems[0])
                self.assertIn('Users are retail investors in India.', systems[0])

    def test_an_empty_kb_adds_nothing_to_any_extraction_prompt(self):
        for url, body, payload in self._cases():
            with self.subTest(url=url):
                systems = self._systems(url, body, payload)
                self.assertNotIn(KB_HEADING, systems[0])
                self.assertNotIn('Product intent', systems[0])

    def test_unblessed_entries_never_reach_the_prompt(self):
        _entry(self.project, self.user, 'draft idea', status=ProjectKnowledge.Status.PROPOSED)
        systems = self._systems(*self._cases()[0])
        self.assertNotIn('draft idea', systems[0])


# ───────────── injection surface 2: removed with the preview feature ────────
# `PreviewBriefInjectionTest` stood here. Its VEHICLE — `devtools.preview._brief_notes` /
# `_brief_digest`, the UX-preview BUILD BRIEF — was deleted with the feature on 2026-09-20,
# so the tests went with it. The two CLAIMS they rode on are not preview's and are still
# pinned, on the surface that ships today:
#
#   the intent block lands AFTER the primary instruction, headed exactly once
#     → services/runner/tests/test_knowledge_injection.py
#       TestWorkerPromptCarriesTheBlock.test_intent_lands_before_the_ticket
#       + .test_not_double_headered + .test_block_is_injected_verbatim
#
#   an empty KB leaves the prompt byte-identical
#     → same file, TestBackCompatByteIdentical.test_absent_knowledge_prompt_is_byte_identical
#       (a literal string equality, stronger than the brief's), and
#       ExtractionInjectionTest.test_an_empty_kb_adds_nothing_to_any_extraction_prompt above.
