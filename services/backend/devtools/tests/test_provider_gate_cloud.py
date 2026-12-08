"""A pinned project never spends an Anthropic credential — on ANY cloud route.

Cloud chat has refused a project pinned to another vendor since parity §5.1. Three
neighbouring surfaces that execute on the same client, with the same key resolution
(project credential → Connection → the box's `ANTHROPIC_API_KEY`, which on the
hosted plane is the platform's own metered key), did not:

- **the four extract routes** — reachable from the same conversation, one button
  over from the chat that just refused;
- **the workflow classify node** (`agentbuilder/test_classify_pin_gate.py`);
- **the dev consul** (`devtools/test_consul.py`), added with parity D4 — the wording
  test below is the reason it is named here: `SURFACES` is the roster of every surface
  the tree passes, so a new one that is not added leaves this file asserting a subset
  of the sentences it exists to check.

The assertion that matters in every case is the same, and it is not the status
code: the Anthropic client is NEVER CONSTRUCTED. A refusal that still built the
client and still presented the key would be a nicer error message on top of the
same spend.

DB-GATED: Django TestCases needing the Postgres `db` host (docker compose).
Run: infra/scripts/backend_tests.sh devtools.tests.test_provider_gate_cloud
"""

import json as _json
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone
from ninja.errors import HttpError

from llm_core import vendor_complete

# `api` FIRST and in this one statement: api.py imports api_chat_modes at its bottom,
# so importing the sibling ahead of the family head is a circular import.
from .. import api, provider_gate  # noqa: F401  (api is imported for ORDER, see above)
from ..api import chat_modes as api_chat_modes
from ..factories import mkproject
from ..model_catalog_gen import SELECTABLE
from ..models import DevToolsConversation, DevToolsMessage

_ONE_TICKET = _json.dumps(
    {'what_to_do': 'do it', 'acceptance_criteria': ['works'], 'prerequisites': [], 'notes': ''}
)


class _Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('gate-u', 'g@t.com', 'pw')
        # The routes resolve the project through access_q (workspace membership), so a
        # bare Project row is unreachable — hence factories.mkproject.
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        self.conv = DevToolsConversation.objects.create(
            title='chat', owner=self.user, project=self.project
        )
        DevToolsMessage.objects.create(
            conversation=self.conv,
            role='user',
            content='we should add alerts',
            timestamp=timezone.now(),
        )
        self.client = Client()
        self.client.force_login(self.user)

    def _pin(self, provider):
        self.project.provider_pin = provider
        self.project.save(update_fields=['provider_pin'])

    def _post(self, path, body):
        return self.client.post(
            f'/api/devtools/{path}?project_id={self.project.id}',
            data=_json.dumps(body),
            content_type='application/json',
        )


class ExtractRoutePinTests(_Base):
    """A2 — all four extract routes."""

    def _cases(self):
        cid = str(self.conv.id)
        return [
            ('chat/extract-ticket/', {'conversation_id': cid}),
            ('chat/extract-tickets/', {'conversation_id': cid}),
            ('chat/extract-tickets/stream/', {'conversation_id': cid}),
            (
                'chat/extract-single-ticket/',
                {'conversation_id': cid, 'conversation_text': 'we should add alerts'},
            ),
        ]

    def test_a_pinned_project_extracts_on_its_vendor_and_without_its_key_is_refused_by_name(self):
        """Every vendor is served (no switch): a project pinned to OpenAI extracts on OpenAI,
        so with no OpenAI key connected it is refused naming that credential -- and the
        Anthropic client is never built in its place."""
        self._pin('openai')
        sink = []
        for path, body in self._cases():
            with self.subTest(path=path):
                sink.clear()
                with patch.object(
                    vendor_complete, 'complete', side_effect=lambda *a, **k: sink.append(a)
                ):
                    resp = self._post(path, body)
                self.assertEqual(resp.status_code, 400, resp.content[:300])
                detail = resp.json().get('detail', '')
                self.assertIn('OpenAI', detail)  # names the vendor the project chose
                self.assertIn('credential', detail)  # and what is missing to run it there
                self.assertEqual(sink, [], 'the Anthropic client must never be built')

    def test_an_unpinned_project_still_extracts(self):
        """The gate must ONLY bite the wrong-vendor pin — every cloud project today is
        unpinned, and a 400 here would break all of them."""
        sink = []
        for pin in ('', 'anthropic'):
            self._pin(pin)
            sink.clear()
            with (
                patch('devtools.api._resolve_anthropic_key', return_value='sk-test'),
                patch.object(
                    vendor_complete,
                    'complete',
                    side_effect=lambda provider, model, *a, **k: (
                        sink.append(provider)
                        or vendor_complete.CompletionResult(_ONE_TICKET, model)
                    ),
                ),
            ):
                resp = self._post('chat/extract-ticket/', {'conversation_id': str(self.conv.id)})
            self.assertEqual(resp.status_code, 200, resp.content[:300])
            self.assertEqual(sink, ['anthropic'])


class OneWordingThatFitsEverySurfaceTest(TestCase):
    """ONE wording, five surfaces — and two of them are PLURAL.

    `f'{surface} runs on Anthropic only'` puts a singular verb straight after whatever the
    caller passed, so a pinned project was told "cloud workflow agent steps runs on
    Anthropic only". This module exists because the paragraph had been copied and only
    some paths got it; a paragraph that only reads correctly for some of its callers is
    the same defect wearing a smaller hat.

    No DB: `anthropic_only_refusal` reads one attribute off the project."""

    # Every `surface` the tree actually passes today —
    # `grep -rn 'anthropic_only_refusal(\|assert_anthropic_only(' services/backend`.
    # 'cloud preview' left on 2026-09-20 with the preview feature itself
    # (docs/PREVIEW_REMOVAL_PLAN.md) — no caller passes that surface any more, so a row
    # for it would have this file proving wording nothing can reach. Six to five is the
    # only shrink allowed without a caller disappearing: re-run the grep before you take
    # anything else out, because a surface missing for any other reason is a hole.
    SURFACES = (
        'cloud chat',
        'cloud consul',
        'cloud ticket extraction',
        'cloud workflow agent steps',
        'cloud workflow classify steps',
    )

    def _said(self, surface):
        return provider_gate.anthropic_only_refusal(SimpleNamespace(provider_pin='openai'), surface)

    def test_no_surface_gets_a_verb_that_disagrees_with_it(self):
        """Number-neutral BY CONSTRUCTION: the sentence never puts a verb straight after
        `surface`, so it cannot be wrong for either count — rather than being right for
        the three singular ones and wrong for the two plural ones."""
        for surface in self.SURFACES:
            said = self._said(surface)
            self.assertIn(surface, said)
            for verb in ('run', 'runs', 'is', 'are'):
                self.assertNotIn(f'{surface} {verb}', said, said)

    def test_it_still_names_the_pin_the_vendor_and_the_way_out(self):
        said = self._said('cloud workflow agent steps')
        self.assertIn('OpenAI', said)
        self.assertIn('Anthropic', said)
        self.assertIn('desktop', said)

    def test_every_surface_fits_the_refusal_length_budget(self):
        """THE CAP OUTLIVED THE FILTER THAT SET IT, deliberately.

        200 came from `preview_sse._friendly`, which passed a RuntimeError through only
        below that length and otherwise showed "Something went wrong drawing the
        preview" — a refusal degraded into a shrug. That filter went with preview on
        2026-09-20 and no surviving path truncates. The ceiling stays because every
        surface left in the roster renders this sentence VERBATIM in a one-line surface:
        a 400 `detail` in the UI's error banner (chat, consul, extract) and a
        `NodeFailure` message on the run panel's failed node (both workflow surfaces).
        Dropping it is how the wording grows past what those surfaces show, which is the
        same silent loss by a slower route — and the longest surface, at 198, is the
        same one it always was, so this shrink did not buy a single character of slack."""
        for surface in self.SURFACES:
            self.assertLess(len(self._said(surface)), 200, surface)

    def test_an_unpinned_project_is_still_told_nothing(self):
        for pin in ('', None, 'anthropic'):
            self.assertEqual(
                provider_gate.anthropic_only_refusal(
                    SimpleNamespace(provider_pin=pin), 'cloud chat'
                ),
                '',
            )


class RunnableDialectsTests(TestCase):
    """D5 — the cloud chat roster is named once, and the gate reads that name."""

    def test_the_roster_decides_which_models_chat_refuses(self):
        for row in SELECTABLE:
            runnable = row['dialect'] in api_chat_modes._RUNNABLE_DIALECTS
            with self.subTest(model=row['id']):
                if runnable:
                    api_chat_modes._assert_chat_model(row['id'])
                    continue
                with self.assertRaises(HttpError) as raised:
                    api_chat_modes._assert_chat_model(row['id'])
                self.assertIn(row['dialect'], str(raised.exception))

    def test_the_roster_is_what_the_anthropic_path_can_execute(self):
        """The set answers for the in-process Anthropic client, which speaks ONE
        dialect — not for the plane, which grew a second execution seam when
        `chat_vendor_rounds` landed. A turn that seam serves reaches the gate with
        `vendor` set and is admitted whatever its dialect (see the tests below); this
        roster is what is left when nothing serves it.

        Its twin on the desktop (`workflow_models.py`) was a literal, and spent a
        release one dialect behind because nothing pointed at it — which is the whole
        reason the set has a name and this assertion."""
        self.assertEqual(api_chat_modes._RUNNABLE_DIALECTS, frozenset({'claude'}))

    def test_a_served_turn_is_admitted_whatever_its_dialect(self):
        """The other half of the gate, and the D5 correction: when the caller says a
        vendor loop serves this turn, the by-name refusal must not fire — the turn
        spends that vendor's own key, not Anthropic's."""
        for row in SELECTABLE:
            with self.subTest(model=row['id']):
                api_chat_modes._assert_chat_model(row['id'], project=None, vendor=row['provider'])
