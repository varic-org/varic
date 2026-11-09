"""Cloud-side harness resolution — the gap migration 0086 documented, closed.

0086's own comment is the spec for this file: "Cloud `_harness_config` returns
these columns RAW (no cloud-side re-resolution exists), so the placeholders WERE
cloud behavior: codex/gemini projects were handed Claude ids at claim." 0086
stopped the bleeding by writing each vendor's explicit ids into its row, and
named the cost — "a catalog move now needs a data migration; this migration is
itself the proof."

So there are two separate things to pin, and they fail differently:

1. **Resolution happens at all.** A codex/gemini project must be handed its OWN
   vendor's ids at claim, for every slot AND every persona pin — derived from the
   catalog's tiers, not read out of a column some future migration must remember
   to update.
2. **Nothing moves for Anthropic projects.** The whole change is worthless if it
   perturbs the wire for the projects already running. Pinned byte-for-byte.

The pure tests need no DB. The claim-path tests do (harness rows + credentials).

Run: infra/scripts/backend_tests.sh devtools.tests.test_harness_resolution_1
"""

import os
import unittest
from unittest.mock import patch

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase
from ninja.errors import HttpError

from devtools import model_catalog_gen as catalog
from devtools.api import _harness_config, _resolve_chat_model
from devtools.factories import give_anthropic
from devtools.harness import resolve as harness_resolve
from devtools.models import (
    DevToolsConversation,
    DevToolsHarness,
    Project,
    Workspace,
    WorkspaceMembership,
)


def _workspace_for(user):
    """Project.access_q requires an ACTIVE membership — without one the API 404s
    before anything under test runs (same helper as test_provider_pin.py)."""
    ws, _ = Workspace.objects.get_or_create(
        slug=f'ws-{user.id}', defaults={'name': f"{user.username}'s workspace", 'created_by': user}
    )
    WorkspaceMembership.objects.get_or_create(
        workspace=ws,
        user=user,
        defaults={
            'role': WorkspaceMembership.Role.OWNER,
            'status': WorkspaceMembership.Status.ACTIVE,
        },
    )
    return ws


class _FakeCred:
    def __init__(self, keys, endpoint=None):
        self.extra_provider_keys = keys
        self.endpoint = endpoint or {}


class _FakeProject:
    """Duck-typed stand-in — the resolver takes objects, never queries."""

    def __init__(self, provider_pin='', keys=None, endpoint=None):
        self.provider_pin = provider_pin
        if keys is not None or endpoint is not None:
            self.credential = _FakeCred(keys or {}, endpoint)


class ConnectedProvidersTest(unittest.TestCase):
    """The pin gate: "what SHOULD this project use", not "what CAN it pay with"."""

    def test_a_pin_wins_over_the_keys_actually_present(self):
        # THE bug this closes: a legacy Anthropic key outranks the codex sign-in via
        # the catalog's provider preference, so a codex project ran Claude.
        p = _FakeProject(provider_pin='openai', keys={'anthropic': 'sk-ant', 'openai': 'sk-oai'})
        self.assertEqual(harness_resolve.connected_providers_for(p), ['openai'])

    def test_a_pin_holds_even_when_that_credential_is_missing(self):
        # Deliberately NOT filtered by credential presence: resolving to the pinned
        # vendor and failing loudly at the credential check beats silently spending a
        # key the owner chose against.
        p = _FakeProject(provider_pin='openai', keys={'anthropic': 'sk-ant'})
        self.assertEqual(harness_resolve.connected_providers_for(p), ['openai'])

    def test_an_unknown_pin_is_ignored_not_trusted(self):
        # A typo must not route a run to a vendor nobody configured.
        p = _FakeProject(provider_pin='definitely-not-a-vendor', keys={'anthropic': 'sk-ant'})
        self.assertEqual(harness_resolve.connected_providers_for(p), ['anthropic'])

    def test_unpinned_infers_from_the_keys_present(self):
        p = _FakeProject(keys={'openai': 'sk-oai'})
        self.assertEqual(harness_resolve.connected_providers_for(p), ['openai'])

    def test_a_project_with_no_credential_row_resolves_to_nothing(self):
        self.assertEqual(harness_resolve.connected_providers_for(_FakeProject()), [])

    def test_a_stored_server_is_a_provider_like_any_vendor(self):
        p = _FakeProject(keys={'openai': 'sk-oai'}, endpoint={'base_url': 'https://gpu.example'})
        self.assertEqual(harness_resolve.connected_providers_for(p), ['openai', 'endpoint'])
        self.assertEqual(harness_resolve.connected_providers_for(_FakeProject(endpoint={})), [])

    def test_a_blank_key_is_not_a_connection(self):
        p = _FakeProject(keys={'anthropic': '', 'openai': '   '})
        self.assertEqual(harness_resolve.connected_providers_for(p), [])

    def test_every_selectable_provider_can_actually_be_connected(self):
        # Exposure has three gates: selectable, runnable AND connectable. A vendor the
        # picker offers and no key can connect is a pick every run then refuses.
        for provider in catalog.providers():
            with self.subTest(provider=provider):
                p = _FakeProject(keys={provider: 'test-key'})
                self.assertEqual(harness_resolve.connected_providers_for(p), [provider])


class RowResolutionTest(unittest.TestCase):
    """`row_for_providers` — what the claim path actually calls."""

    CLAUDE_ROW = {
        'id': 'claude',
        'name': 'Claude',
        'worker_model': 'claude-sonnet-4-6',
        'review_model': 'claude-opus-4-8',
        'worker_effort': 'medium',
        'review_effort': 'high',
        'premap_enabled': True,
        'arch_review_enabled': True,
        'agent_models': {},
    }

    def _row(self, hid, **over):
        return {**self.CLAUDE_ROW, 'id': hid, **over}

    def test_a_vendor_harness_names_its_own_vendor_whatever_is_connected(self):
        # Picking "Gemini" on a project that also has Claude connected must mean
        # Gemini — that silent default is the whole reason vendor harnesses exist.
        out = harness_resolve.row_for_providers(self._row('gemini'), ['anthropic', 'google'])
        self.assertEqual(catalog.provider_for(out['worker_model']), 'google')
        self.assertEqual(catalog.provider_for(out['review_model']), 'google')

    def test_every_persona_pin_follows_the_vendor_too(self):
        # A stamped-Claude persona on a codex row is exactly the 0086 bug one level
        # down: the runner prefers an explicit persona pin, so one stale pin routes a
        # whole stage to the wrong vendor's credential.
        out = harness_resolve.row_for_providers(self._row('codex'), ['openai'])
        for persona in harness_resolve.AGENT_MODEL_PERSONAS:
            self.assertEqual(
                catalog.provider_for(out['agent_models'][persona]),
                'openai',
                f'{persona} escaped the vendor',
            )

    def test_the_worker_is_mid_and_the_reviewer_is_best(self):
        # The 2026-08-10 retier, expressed as tiers so it survives a catalog move.
        out = harness_resolve.row_for_providers(self._row('codex'), ['openai'])
        self.assertEqual(out['worker_model'], catalog.model_for_tier('mid', 'openai'))
        self.assertEqual(out['review_model'], catalog.model_for_tier('best', 'openai'))

    def test_persona_tiers_say_what_the_crew_means(self):
        out = harness_resolve.row_for_providers(self._row('codex'), ['openai'])
        agents = out['agent_models']
        self.assertEqual(agents['sherlock'], catalog.model_for_tier('mid', 'openai'))
        self.assertEqual(agents['architect'], catalog.model_for_tier('best', 'openai'))
        # bughunter/auditor are scan-shaped: explicitly mid, NOT the review tier —
        # riding review would silently move them onto the frontier slot.
        self.assertEqual(agents['bughunter'], catalog.model_for_tier('mid', 'openai'))
        self.assertEqual(agents['auditor'], catalog.model_for_tier('mid', 'openai'))

    def test_an_explicit_persona_pin_is_never_overwritten(self):
        row = self._row('codex', agent_models={'auditor': 'claude-sonnet-4-6'})
        out = harness_resolve.row_for_providers(row, ['openai'])
        self.assertEqual(out['agent_models']['auditor'], 'claude-sonnet-4-6')

    def test_a_custom_harness_is_returned_untouched(self):
        # The user named those models explicitly; resolution does not second-guess.
        row = self._row('a3f9c1d2e4b5', worker_model='claude-opus-4-8')
        self.assertEqual(harness_resolve.row_for_providers(row, ['openai']), row)

    def test_a_cross_vendor_builtin_passes_through_untouched(self):
        # They are deliberately outside BUILTIN_TIERS/HARNESS_PROVIDER: re-pointing
        # would collapse the foreign review slot onto one vendor and the harness
        # would stop meaning what its name says.
        row = self._row('claude_codex', review_model='gpt-5.6-sol')
        out = harness_resolve.row_for_providers(row, ['openai'])
        self.assertEqual(out['worker_model'], 'claude-sonnet-4-6')
        self.assertEqual(out['review_model'], 'gpt-5.6-sol')

    def test_nothing_connected_leaves_the_row_alone(self):
        row = self._row('quick_fix')
        self.assertEqual(harness_resolve.row_for_providers(row, []), row)


class HarnessConfigClaimTest(TestCase):
    """`_harness_config` — the wire dict the runner is actually handed at claim."""

    def setUp(self):
        self.user = User.objects.create_user('hr_u', 'hr@t.com', 'pw')
        self.project = Project.objects.create(owner=self.user, name='p', github_repo='o/p')

    def _pin(self, provider):
        self.project.provider_pin = provider
        self.project.save(update_fields=['provider_pin'])

    def _harness(self, hid):
        self.project.harness = DevToolsHarness.objects.get(pk=hid)
        self.project.save(update_fields=['harness'])

    def test_a_codex_pinned_project_is_never_handed_claude_ids(self):
        """The 0086 bug, asserted directly: not the worker, not the reviewer, not a
        single persona pin. This is the whole point of the change."""
        self._pin('openai')
        self._harness('codex')
        cfg = _harness_config(self.project)
        ids = [cfg['worker_model'], cfg['review_model'], *cfg['agent_models'].values()]
        for model_id in ids:
            self.assertEqual(
                catalog.provider_for(model_id), 'openai', f'{model_id} is not an OpenAI model'
            )

    def test_a_gemini_project_gets_gemini_ids(self):
        self._pin('google')
        self._harness('gemini')
        cfg = _harness_config(self.project)
        self.assertEqual(catalog.provider_for(cfg['worker_model']), 'google')
        self.assertEqual(catalog.provider_for(cfg['review_model']), 'google')

    def test_effort_is_revalidated_against_the_RESOLVED_model(self):
        """FB-19, and a real trap: Gemini has no reasoning ladder. Validating the
        stored effort against the STORED model would ship 'high' for a model that
        cannot take it, and the runner silently degrades rather than complaining."""
        self._pin('google')
        self._harness('gemini')
        cfg = _harness_config(self.project)
        self.assertIsNone(cfg['review_effort'])
        self.assertIsNone(cfg['worker_effort'])

    def test_an_anthropic_project_is_byte_identical(self):
        """Nothing moves for the projects already running — the short-circuit in
        row_for_providers exists for exactly this."""
        give_anthropic(self.project, 'sk-ant-test')
        self._harness('claude')
        h = DevToolsHarness.objects.get(pk='claude')
        cfg = _harness_config(self.project)
        self.assertEqual(cfg['worker_model'], h.worker_model)
        self.assertEqual(cfg['review_model'], h.review_model)
        self.assertEqual(cfg['agent_models'], h.agent_models)
        self.assertEqual(cfg['worker_effort'], h.worker_effort)
        self.assertEqual(cfg['review_effort'], h.review_effort)

    def test_no_harness_fk_on_a_pinned_project_falls_back_to_ITS_vendor(self):
        """The fallback used to be intelligence_level -> always `claude`, which pins
        Anthropic. A codex project that never picked a harness got Claude models."""
        self._pin('openai')
        self.assertIsNone(self.project.harness)
        cfg = _harness_config(self.project)
        self.assertEqual(catalog.provider_for(cfg['worker_model']), 'openai')

    def test_no_harness_and_no_credentials_is_no_model_not_claude(self):
        self.assertIsNone(_harness_config(self.project))

    def test_a_session_override_is_resolved_too(self):
        """A workflow launch_run node stamps `quick_fix` on every comment-fix ticket.
        Unresolved, that per-ticket override bypassed the provider gate entirely and
        handed a codex-pinned project claude-* ids at claim."""
        self._pin('openai')
        # Seeded by migration 0075. Not skip-guarded: if it is missing, the
        # comment-fix lane has no harness and that is a failure worth seeing.
        override = DevToolsHarness.objects.get(pk='quick_fix')
        cfg = _harness_config(self.project, override=override)
        self.assertEqual(catalog.provider_for(cfg['worker_model']), 'openai')

    def test_a_cross_vendor_harness_keeps_its_foreign_reviewer(self):
        DevToolsHarness.objects.get(pk='claude_codex')  # seeded by 0086
        self._harness('claude_codex')
        cfg = _harness_config(self.project)
        self.assertEqual(catalog.provider_for(cfg['worker_model']), 'anthropic')
        self.assertEqual(catalog.provider_for(cfg['review_model']), 'openai')

    def test_the_wire_dict_carries_no_id(self):
        """Resolution keys off `id`. If the wire dict ever grew one, resolving it a
        second time downstream would silently start re-pointing it."""
        self._harness('claude')
        self.assertNotIn('id', _harness_config(self.project))


class ChatModelResolutionTest(TestCase):
    """`model: ''` means "server, you decide" — and cloud never did.

    The frontend has always sent '' for the project default (devtoolsService.ts:
    "'' = the server resolves the project default"). The orchestrator resolves it.
    Cloud did not: '' is in no catalog, so both gates in `_assert_chat_model`
    short-circuited on `row is None` and the empty string was passed to the
    Anthropic client AS THE MODEL ID.

    Real rows, not a stand-in: the default follows the project's harness
    (`chat_modes.chat_default_model`), which is a query.
    """

    def project(self, **fields):
        user = User.objects.create_user(f'chat_model_{User.objects.count()}', 'cm@t.com', 'pw')
        return Project.objects.create(
            owner=user, workspace=_workspace_for(user), name='p', github_repo='o/r', **fields
        )

    def test_an_empty_model_resolves_instead_of_reaching_the_sdk_as_empty(self):
        project = self.project(harness_id='claude')
        give_anthropic(project)
        model = _resolve_chat_model('', project)
        self.assertTrue(model)
        self.assertEqual(catalog.provider_for(model), 'anthropic')

    def test_whitespace_counts_as_empty(self):
        self.assertTrue(_resolve_chat_model('   ', self.project(harness_id='claude')))

    def test_a_claude_project_with_no_key_resolves_to_claude_so_the_refusal_names_it(self):
        # Nothing answers; the refusal is made against the vendor its AI runs on.
        self.assertEqual(
            _resolve_chat_model('', self.project(harness_id='claude')), 'claude-haiku-4-5-20251001'
        )

    def test_a_project_that_selected_nothing_is_refused_by_name(self):

        from ..api.chat_modes import NO_CHAT_MODEL

        with patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-ant-OPERATOR'}):
            with self.assertRaises(HttpError) as caught:
                _resolve_chat_model('', self.project())
        self.assertEqual(caught.exception.message, NO_CHAT_MODEL)

    def test_a_saved_key_is_not_a_choice_no_ai_chosen_is_refused(self):

        from ..api.chat_modes import NO_CHAT_MODEL

        project = self.project()
        give_anthropic(project)
        with self.assertRaises(HttpError) as caught:
            _resolve_chat_model('', project)
        self.assertEqual(caught.exception.message, NO_CHAT_MODEL)

    def test_a_named_model_is_returned_untouched(self):
        # Including an uncataloged BYO id — chat is not the place to start rejecting
        # values that used to work.
        p = _FakeProject(keys={'anthropic': 'sk-ant'})
        self.assertEqual(_resolve_chat_model('claude-opus-4-8', p), 'claude-opus-4-8')
        self.assertEqual(_resolve_chat_model('some-byo-model', p), 'some-byo-model')

    def test_a_pinned_project_resolves_to_ITS_vendor_so_the_gate_can_see_it(self):
        """Resolution runs BEFORE the pin gate on purpose. Resolving to the pinned
        vendor is what makes the refusal an informed one rather than a side effect
        of '' being uncataloged."""
        # Something connected (another vendor's key) that the pin forbids spending.
        project = self.project(provider_pin='openai')
        give_anthropic(project)
        model = _resolve_chat_model('', project)
        self.assertEqual(catalog.provider_for(model), 'openai')


class ChatRecordsTheResolvedModelTest(TestCase):
    """The conversation row must record what RAN, not the '' the client sent."""

    def setUp(self):
        self.user = User.objects.create_user('chat_res', 'cr@t.com', 'pw')
        self.client.force_login(self.user)
        self.project = Project.objects.create(
            owner=self.user,
            workspace=_workspace_for(self.user),
            name='p',
            github_repo='o/r',
            harness_id='claude',
        )

    def test_a_project_default_chat_keeps_the_project_default(self):
        """'' is stored as '' and resolved per turn, so the chat follows a later change of the
        project's AI; a model picked by name is stored as picked."""
        import json

        # The conversation row is written BEFORE the LLM call, so the request failing
        # later for want of a credential does not hide what we are asserting.
        # Deliberately NOT skip-guarded: a missing row means the turn never got far
        # enough to prove anything, and a gate that skips itself always passes.
        from ..factories import give_anthropic

        give_anthropic(self.project, 'sk-ant-api03-FAKE-resolution')
        url = f'/api/devtools/chat/stream/?project_id={self.project.id}'
        self.client.post(url, data=json.dumps({'message': 'hi', 'model': ''}),
                         content_type='application/json')  # fmt: skip
        conv = DevToolsConversation.objects.filter(project=self.project).first()
        self.assertIsNotNone(conv, 'no conversation row — the turn was refused too early')
        self.assertEqual(conv.model, '')
        picked = catalog.default_model(['anthropic'])
        body = {'message': 'again', 'model': picked, 'conversation_id': str(conv.id)}
        self.client.post(url, data=json.dumps(body), content_type='application/json')
        conv.refresh_from_db()
        self.assertEqual(conv.model, picked)
