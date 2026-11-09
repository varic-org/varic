"""The cloud plane actually DIALS the server a project connected.

#708 shipped "your server" on both planes; only the desktop half ran. The cloud half
listed the models and refused them by name on three doors, and five separate cells kept
it that way — each of them a value read from the wrong place, which is why every
assertion here checks the VALUE that reached the wire and not merely that nothing raised:

  * `provider_target.resolve` read the ORCHESTRATOR's attribute spelling off a project,
    so every cloud project resolved to "no server connected" — storage with no reader;
  * `vendor_api_key` looked in `provider_keys` (the token lives in the encrypted
    `endpoint` blob) and 400'd a KEYLESS box, which the registry declares supported;
  * no `base_url` was threaded from the route to `tool_round`, so even a resolved target
    never left the process;
  * `vendor_chat_model` substituted `model_for_tier('mid', …)` — `None` for a vendor with
    no catalog rows — so the turn ran on no model at all (R355, one plane further);
  * the agent door elected from the PIN, and an `endpoint` pin is refused at storage by
    design, so no agent step could ever reach this vendor.

DARK (R272): every test here lights `VARIC_HTTP_PROVIDERS` / `VARIC_HTTP_SURFACES` itself.
Nothing ships lit, and `test_plane_parity._SHIPPED_HTTP_FLAGS` still says so.

Hermetic: the wire is mocked. The real-model proof is a recorded run against a real
server, not this file — a green suite that fakes the model is not evidence (R1).

Run: bash infra/scripts/backend_tests.sh devtools.tests.test_cloud_endpoint_dial
"""

import json
import os
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import Client, TestCase

from credentials_core.urlguard import canonical
from llm_core import budget
from llm_core.providers.base import NO_SERVER_CONNECTED
from llm_core.providers.vendor_complete import CompletionResult
from llm_core.providers.vendor_tools import RoundResult

from .. import api, chat_vendor_rounds, vendor_route  # noqa: F401
from ..endpoint_checks_harness import passed
from ..factories import mkproject
from ..model_catalog_gen import ENDPOINT_PREFIX
from ..models import ProjectCredential

# A PUBLIC HTTPS address on purpose. The URL guard re-runs at call time against the plane
# the project runs on, and a cloud-plane project may not dial a private host — so a
# loopback URL here would test the guard rather than the dialling. The guard's own refusal
# is pinned in `llm_core/providers/tests/test_target.py` and asserted once below.
SERVER = 'https://gpu-01.acme.example/v1'
# WHAT THE DIALLER ACTUALLY USES. `urlguard.canonical` absorbs a trailing `/v1` (it is the
# spelling every OpenAI-compatible client asks people to paste, and every dialler here
# appends its own version segment — without the absorption the wire asked `/v1/v1/models`).
# So the STORED value keeps the `/v1` the person typed and the wire sees it without: the
# two are deliberately different, and asserting the stored one here was asserting a doubled
# path. Derived rather than written out, so the day that rule changes this moves with it.
DIALLED = canonical(SERVER)
TOKEN = 'sk-my-own-box'
MODEL = f'{ENDPOINT_PREFIX}qwen3:8b'

_LIT = {'VARIC_HTTP_PROVIDERS': 'endpoint', 'VARIC_HTTP_SURFACES': 'chat,agent'}
_DARK = {'VARIC_HTTP_PROVIDERS': '', 'VARIC_HTTP_SURFACES': ''}


def _detail(resp):
    """A failure message that works for BOTH shapes — a refusal is a plain 400 body, a
    served turn is a StreamingHttpResponse with no `.content` at all."""
    return '' if resp.status_code == 200 else resp.content[:400]


def _final(text='from my own box'):
    return RoundResult(text, [], 'end_turn', 'qwen3:8b', 11, 7)


class _Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ce-u', 'ce@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        self.client = Client()
        self.client.force_login(self.user)
        # THE CLOUD GUARD RESOLVES THE HOSTNAME — its SSRF check is "does this name point at
        # a private address". `gpu-01.acme.example` is a documentation name that resolves
        # nowhere, so the lookup is stubbed to one public address. The guard's own verdicts
        # stay under test where they belong (`credentials_core/tests/test_urlguard.py`); this file
        # is about whether the resolved values reach the wire, not about DNS.
        resolver = patch(
            'credentials_core.urlguard.socket.getaddrinfo',
            return_value=[(2, 1, 6, '', ('93.184.216.34', 443))],
        )
        resolver.start()
        self.addCleanup(resolver.stop)

    def _connect(self, token=TOKEN, base_url=SERVER, project=None):
        target = project or self.project
        cred, _ = ProjectCredential.objects.get_or_create(project=target)
        cred.endpoint = {
            'base_url': base_url,
            'auth_token': token,
            'models': ['qwen3:8b'],
            'embedding_models': [],
            # Tested Ready: only such a model runs (D2, E1).
            'checks': passed('qwen3:8b'),
        }
        cred.save()
        return cred

    def _post(self, body=None):
        resp = self.client.post(
            f'/api/devtools/chat/stream/?project_id={self.project.id}',
            data=json.dumps(body or {'message': 'what is in file0.py?', 'model': MODEL}),
            content_type='application/json',
        )
        if resp.status_code == 200:
            resp.consumed_body = b''.join(resp.streaming_content)
        return resp

    @staticmethod
    def _frames(resp):
        raw = resp.consumed_body.decode()
        return [json.loads(line[6:]) for line in raw.splitlines() if line.startswith('data: ')]


class ACloudChatTurnDialsTheProjectsServer(_Base):
    def test_the_projects_url_and_the_blobs_token_reach_the_wire(self):
        """THE CELL THE WHOLE SLICE EXISTS TO FILL. Asserting the VALUES rather than the
        absence of an exception, because the bug class here is "a value from the wrong
        source": every one of the five defects would have let a turn run without raising."""
        self._connect()
        seen = []

        def _round(provider, model, api_key, *args, **kw):
            seen.append({'provider': provider, 'model': model, 'api_key': api_key, **kw})
            return _final()

        with (
            patch.dict(os.environ, _LIT),
            patch('llm_core.providers.vendor_tools.tool_round', _round),
        ):
            resp = self._post()
        self.assertEqual(resp.status_code, 200, _detail(resp))
        self.assertEqual(len(seen), 1, seen)
        self.assertEqual(seen[0]['provider'], 'endpoint')
        self.assertEqual(seen[0]['base_url'], DIALLED)
        self.assertEqual(seen[0]['api_key'], TOKEN)
        # The id the USER picked, not a tier substitution — the model half of R355.
        self.assertEqual(seen[0]['model'], MODEL)
        deltas = ''.join(f['delta'] for f in self._frames(resp) if 'delta' in f)
        # The fixture reports 11 prompt tokens for a real system prompt. On a USER'S server
        # that is D23's signature (Ollama reports what survived its silent truncation), and
        # the turn says so in the reply rather than only in a log.
        self.assertEqual(deltas, f'from my own box\n\n{budget.TRUNCATION_NOTE}')

    def test_a_keyless_server_is_not_a_400(self):
        """A llama-server started without --api-key is a supported configuration — the
        registry row declares `keyless`, and the pre-stream key check must read that
        capability rather than assume every vendor needs a credential."""
        self._connect(token='')
        seen = []

        def _round(provider, model, api_key, *args, **kw):
            seen.append({'api_key': api_key, **kw})
            return _final()

        with (
            patch.dict(os.environ, _LIT),
            patch('llm_core.providers.vendor_tools.tool_round', _round),
        ):
            resp = self._post()
        self.assertEqual(resp.status_code, 200, _detail(resp))
        self.assertEqual(seen[0]['api_key'], '')
        self.assertEqual(seen[0]['base_url'], DIALLED)

    def test_a_project_with_no_connection_refuses_by_name_and_never_dials(self):
        with (
            patch.dict(os.environ, _LIT),
            patch('llm_core.providers.vendor_tools.tool_round') as round_,
        ):
            resp = self._post()
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json().get('detail'), NO_SERVER_CONNECTED)
        round_.assert_not_called()

    def test_a_stored_address_this_plane_may_not_dial_is_refused_at_call_time(self):
        """The guard is an invariant, not a one-time gate: a cloud project pointed at a
        private host is refused here even though something once stored it."""
        self._connect(base_url='http://127.0.0.1:11434')
        with (
            patch.dict(os.environ, _LIT),
            patch('llm_core.providers.vendor_tools.tool_round') as round_,
        ):
            resp = self._post()
        self.assertEqual(resp.status_code, 400)
        self.assertIn('https', resp.json().get('detail', ''))
        round_.assert_not_called()

    def test_unlit_the_namespace_is_still_refused_by_name(self):
        """R272: the code lands dark. Nothing routes here until an operator flips the env
        var after a recorded proof run."""
        self._connect()
        with (
            patch.dict(os.environ, _DARK),
            patch('llm_core.providers.vendor_tools.tool_round') as round_,
        ):
            resp = self._post()
        self.assertEqual(resp.status_code, 400)
        self.assertIn('server you connected', resp.json().get('detail', ''))
        round_.assert_not_called()


class ANonOwnerGetsNothing(_Base):
    """Someone else's box is someone else's box — the connection is read through the
    owning project's own credential row and never through the caller's."""

    def test_a_foreign_projects_connection_is_not_borrowed(self):
        other = User.objects.create_user('ce-b', 'b@t.com', 'pw')
        theirs = mkproject(name='B', owner=other, github_repo='b/b')
        self._connect(project=theirs)
        with (
            patch.dict(os.environ, _LIT),
            patch('llm_core.providers.vendor_tools.tool_round') as round_,
        ):
            resp = self._post()
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json().get('detail'), NO_SERVER_CONNECTED)
        round_.assert_not_called()


class TheModelIsNeverSubstituted(TestCase):
    """R355 on this plane: a turn runs on the model the user picked, or refuses."""

    def test_a_per_project_vendor_keeps_the_id_the_user_picked(self):
        self.assertEqual(vendor_route.model_for('endpoint', MODEL), MODEL)

    def test_a_per_project_vendor_has_no_tier_to_substitute_and_says_so(self):
        # `model_for_tier('mid', 'endpoint')` is None by construction — one box serving two
        # unrelated open models has no cheap/mid/best ladder. Substituting returned None and
        # the turn ran on no model at all.
        self.assertEqual(vendor_route.model_for('endpoint', 'claude-haiku-4-5-20251001'), '')

    def test_a_hosted_vendor_still_substitutes_its_mid_tier(self):
        from ..model_catalog_gen import model_for_tier

        for provider in ('openai', 'google'):
            with self.subTest(provider=provider):
                self.assertEqual(
                    vendor_route.model_for(provider, 'claude-haiku-4-5-20251001'),
                    model_for_tier('mid', provider),
                )

    def test_a_hosted_vendors_own_model_is_kept(self):
        from ..model_catalog_gen import model_for_tier

        best = model_for_tier('best', 'openai')
        self.assertEqual(vendor_route.model_for('openai', best), best)


class TheAgentDoorElectsFromTheModel(_Base):
    """(5) — chat elects from the MODEL, the agent step elected from the PIN, and an
    `endpoint` pin is refused at storage by design (`provider_pin_error`). So the pin could
    never name this vendor and no cloud agent step could reach it, whatever was lit."""

    def test_an_endpoint_model_elects_the_vendor_for_an_unpinned_project(self):
        from .. import utility_llm

        with patch.dict(os.environ, _LIT):
            self.assertEqual(utility_llm.route(self.project, MODEL, 'agent').provider, 'endpoint')

    def test_unlit_it_is_refused_by_name(self):
        from llm_core.providers.vendor_complete import VendorRefused

        from .. import utility_llm

        with patch.dict(os.environ, _DARK), self.assertRaises(VendorRefused):
            utility_llm.route(self.project, MODEL, 'agent')

    def test_a_pinned_project_on_its_own_vendors_model_is_unchanged(self):
        from .. import utility_llm

        self.project.provider_pin = 'openai'
        self.project.save(update_fields=['provider_pin'])
        with patch.dict(os.environ, {**_LIT, 'VARIC_HTTP_PROVIDERS': 'openai'}):
            r = utility_llm.route(self.project, 'gpt-5.6-terra', 'agent')
        self.assertEqual(r, ('openai', 'gpt-5.6-terra'))

    def test_the_step_dials_the_projects_server_with_its_token(self):
        from agentbuilder import agent_vendor

        self._connect()
        seen = []

        def _complete(provider, model, api_key, prompt, **kw):
            seen.append({'provider': provider, 'model': model, 'api_key': api_key, **kw})
            return CompletionResult('done', 'qwen3:8b', 3, 4)

        with (
            patch.dict(os.environ, _LIT),
            patch('llm_core.providers.vendor_complete.complete', _complete),
        ):
            out = agent_vendor.run_agent(
                self.project, 'endpoint', MODEL, 'do the thing', [], 'the data'
            )
        self.assertEqual(out, 'done')
        self.assertEqual(seen[0]['base_url'], DIALLED)
        self.assertEqual(seen[0]['api_key'], TOKEN)
        self.assertEqual(seen[0]['model'], MODEL)
