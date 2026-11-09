"""The cloud council convenes real personas, or says which ones it could not.

D4 of `docs/private/PROVIDER_PARITY_PLAN.md`. Two defects, one surface:

1. **Six identical stubs.** `_CLAUDE_BASE_DIR` was
   `os.path.join(os.path.dirname(__file__), '..', '..', '.claude')` — which resolves to
   `services/.claude`, a directory the 2026-06-24 monorepo regroup left behind. So
   `_load_agent_prompt` hit `except OSError` for every persona and every one of them was
   sent `'You are {persona}. Evaluate the decision from your perspective.'`. Six voices
   with the same brief answer alike, and the synthesis then reports "where the voices
   disagree". **The council had not had a real persona prompt since the regroup, on
   Claude included** — and nothing said so, which is why it survived.
2. **A pinned project was told to buy an Anthropic key.** `_resolve_anthropic_key` reads
   `ProjectCredential.anthropic_key` and the box's env var only, so a fully-credentialed
   Google project read as "no key" and got *"No Anthropic API key set for this project"* —
   the wrong instruction, and one the frontend flattens to "Dev Consul request failed.
   Please try again." (`streamingApi.ts:283` discards the body on any non-2xx), so the
   user gets an error that can never succeed by trying again.

The assertion that matters for (1) is not that a file is read: it is that the SIX SYSTEM
PROMPTS ARE DIFFERENT FROM EACH OTHER. A council whose voices are interchangeable is not
degraded, it is absent — and the old code's stub differed only in the persona's name,
which is exactly the shape a naive "did we load something" check would have passed.

DB-GATED: Django TestCases needing the Postgres `db` host (docker compose).
Run: infra/scripts/backend_tests.sh devtools.tests.test_consul
"""

import json as _json
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from llm_core import consul, vendor_complete

# `api` FIRST and in this one statement: api.py imports its siblings at its bottom, so
# importing one ahead of the family head is a circular import.
from .. import api  # noqa: F401
from ..api import consul as api_consul  # noqa: F401
from ..factories import mkproject
from ..models import DevToolsConversation, DevToolsMessage


def _seen(resp) -> str:
    """A printable body for an assertion message, whichever response shape came back —
    `resp.content` raises outright on a StreamingHttpResponse, and an assertion that
    dies while explaining itself tells you nothing."""
    if getattr(resp, 'streaming', False):
        return '<streaming>'
    return resp.content.decode()[:300]


class _Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('consul-u', 'c@t.com', 'pw')
        # The route resolves the project through access_q (workspace membership), so a
        # bare Project row is unreachable — hence factories.mkproject.
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        self.conv = DevToolsConversation.objects.create(
            title='chat', owner=self.user, project=self.project
        )
        DevToolsMessage.objects.create(
            conversation=self.conv,
            role='user',
            content='should we ship the runner rewrite this week',
            timestamp=timezone.now(),
        )
        self.client = Client()
        self.client.force_login(self.user)

    def _pin(self, provider):
        self.project.provider_pin = provider
        self.project.save(update_fields=['provider_pin'])

    def _post(self, body=None):
        return self.client.post(
            f'/api/devtools/chat/dev-consul/?project_id={self.project.id}',
            data=_json.dumps({'conversation_id': str(self.conv.id), **(body or {})}),
            content_type='application/json',
        )

    def _convene(self, body=None):
        """POST with the vendor wire faked. Returns (response, sink, body_text).

        `self.key` is the patched `api._resolve_anthropic_key`, so a refusal test can
        assert the key was never even resolved — the assertion that matters is not the
        status code but that nothing was ever presented to a vendor."""
        sink = []

        def answer(provider, model, api_key, prompt, *, system='', **kw):
            synthesis = system == consul.SYNTHESIS_SYSTEM
            sink.append(('stream' if synthesis else 'create', {'system': system, 'model': model}))
            text = '## Council\n\nsynthesis body' if synthesis else 'Verdict: proceed\nAnalysis: ok'
            return vendor_complete.CompletionResult(text, model)

        with (
            patch('devtools.api._resolve_anthropic_key', return_value='sk-test') as key,
            patch.object(vendor_complete, 'complete', side_effect=answer),
        ):
            self.key = key
            resp = self._post(body)
            text = (
                b''.join(resp.streaming_content).decode()
                if getattr(resp, 'streaming', False)
                else resp.content.decode()
            )
        return resp, sink, text

    @staticmethod
    def _persona_systems(sink):
        """The `system` of every persona call — the synthesis is a `stream`, not a
        `create`, so this is exactly the six voices and nothing else."""
        return [kw['system'] for kind, kw in sink if kind == 'create']


class ARealCouncilTests(_Base):
    """Defect 1 — a council convenes real personas, or says it could not."""

    def test_each_persona_is_briefed_with_its_own_agent_definition(self):
        """The six system prompts are DISTINCT and each is the persona's real file.

        The old stub differed only in the persona's name, so "is the name in the
        prompt" would have passed on the broken code. What separates a council from
        one model answering six times is that the briefs disagree."""
        _resp, sink, _text = self._convene()
        systems = self._persona_systems(sink)
        self.assertEqual(len(systems), len(consul.ROSTER))
        self.assertEqual(len(set(systems)), len(systems), 'six voices, six different briefs')

        agents = Path(settings.BASE_DIR).parent.parent / '.claude' / 'agents'
        for persona, _role in consul.ROSTER:
            expected = (agents / f'{persona}.md').read_text(encoding='utf-8')
            self.assertIn(expected, systems, f'{persona} was not briefed with its own file')

    def test_no_persona_is_ever_briefed_with_the_stub(self):
        _resp, sink, _text = self._convene()
        for persona, _role in consul.ROSTER:
            stub = f'You are {persona}. Evaluate the decision from your perspective.'
            for system in self._persona_systems(sink):
                self.assertNotEqual(system.strip(), stub)

    def test_a_council_with_no_personas_at_all_refuses_before_spending(self):
        """Zero loadable definitions is not a degraded council, it is no council.

        Six identical briefs produce six alike answers and a synthesis that reports
        disagreement between voices that were never distinct — and it costs six Sonnet
        calls plus a 4096-token synthesis to produce. Refusing costs nothing, and is
        visible to whoever deploys, which is how a missing mount gets fixed."""
        with patch('devtools.file_utils.get_agents_dir', return_value=Path('/nonexistent')):
            resp, sink, _text = self._convene()
        self.assertEqual(resp.status_code, 503, _seen(resp))
        self.assertEqual(sink, [], 'nothing may be spent on a council that cannot convene')

    def test_a_partial_roster_names_the_voices_it_could_not_convene(self):
        """One unreadable file must not throw away the other five — but the user has to
        be told, in the stream, which voices are absent. The notice is emitted by CODE,
        not asked of the synthesis model: a disclosure the model can decline to make is
        not a disclosure."""
        real = consul.load_brief

        def _drop_auditor(agents_dir, persona):
            return None if persona == 'auditor' else real(agents_dir, persona)

        with patch('llm_core.consul.load_brief', side_effect=_drop_auditor):
            resp, sink, text = self._convene()

        self.assertEqual(resp.status_code, 200, _seen(resp))
        self.assertEqual(len(self._persona_systems(sink)), len(consul.ROSTER) - 1)
        self.assertIn('auditor', text)
        self.assertIn('could not be convened', text)

    def test_a_full_council_says_nothing_about_absent_voices(self):
        """The notice must fire only when a voice is actually missing — a council that
        cries degradation on every run is one nobody reads."""
        _resp, _sink, text = self._convene()
        self.assertNotIn('could not be convened', text)


class ConsulPinTests(_Base):
    """Defect 2 — a pinned project is never told to buy another vendor's key."""

    def test_a_pinned_project_is_refused_by_name_and_never_billed(self):
        self._pin('google')
        resp, sink, _text = self._convene()
        self.assertEqual(resp.status_code, 400, _seen(resp))
        detail = resp.json().get('detail', '')
        self.assertIn('Google', detail)  # names the vendor the project chose, and its key
        # The old answer for this project. Telling someone who picked Google to go and
        # buy an Anthropic key is the wrong instruction, not a terser right one.
        self.assertNotIn('No Anthropic API key', detail)
        self.key.assert_not_called()
        self.assertEqual(sink, [], 'the Anthropic client must never be built')

    def test_an_unpinned_project_still_convenes(self):
        """Every cloud project today is unpinned; a refusal reaching them would be a far
        worse bug than the one being fixed."""
        for pin in ('', 'anthropic'):
            with self.subTest(pin=pin):
                self._pin(pin)
                resp, sink, _text = self._convene()
                self.assertEqual(resp.status_code, 200, _seen(resp))
                self.assertTrue(any(kind == 'create' for kind, _kw in sink))

    def test_the_pin_is_refused_before_the_conversation_even_matters(self):
        """A pinned project gets the pin refusal, not a 404 and not a key error — the
        gate is pre-work by construction, so a caller written next year inherits it."""
        self._pin('openai')
        resp = self.client.post(
            f'/api/devtools/chat/dev-consul/?project_id={self.project.id}',
            data=_json.dumps({'conversation_id': str(self.conv.id)}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 400, _seen(resp))
        self.assertIn('OpenAI', resp.json().get('detail', ''))
