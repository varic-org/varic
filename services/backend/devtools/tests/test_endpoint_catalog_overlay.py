"""A server connected FROM THE CLOUD makes its own models selectable — and refused by
name on every cloud surface that cannot dial it.

THE DEFECT THIS CLOSES. #708 shipped "your server" on both planes and only the desktop
half worked end to end. A cloud user could connect a box, the Models tab would say
"Connected · 2 for chat", and the picker offered zero of them: the per-project overlay
lived in `orchestrator/harness.py` and the Django `/harnesses/` route answered from the
checked-in catalog alone, with no project in scope at all. Storage with no reader.

`test_endpoint_routes.py` is the twin of this file on the storage side — it covers the
four routes, the encrypted blob and the SSRF guard, and says of itself "Nothing here
dials anything". Nothing covered whether a stored connection ever reached a picker.

THE SECOND HALF IS THE MORE IMPORTANT ONE. Offering a row is a promise, and on this
plane three surfaces cannot keep it. An `endpoint/` id is in no checked-in catalog by
construction, so every cloud gate that asks "is there a row for this id" sees None and
says nothing — cloud chat would have posted it to api.anthropic.com on the user's
Anthropic credential, and a cloud workflow agent step would have silently substituted
Haiku. Listing the rows without these refusals is strictly worse than the dead end it
replaces, so they are asserted here beside the listing that creates the need for them.

Hermetic: rows are read out of a stored blob. Nothing dials anything here either.

Run: bash infra/scripts/backend_tests.sh devtools.tests.test_endpoint_catalog_overlay
"""

from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from ..endpoint_checks_harness import passed
from ..factories import mkproject
from ..model_catalog_gen import ENDPOINT_PREFIX, SELECTABLE
from ..models import ProjectCredential

_PRIMARY_KEY = Fernet.generate_key().decode()

SERVER = 'https://gpu-01.acme.example/v1'
SERVED = ['qwen2.5-coder:32b', 'llama3.3:70b']
EMBEDDER = 'nomic-embed-text:latest'

_STATIC_IDS = {m['id'] for m in SELECTABLE}


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class EndpointCatalogOverlayTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ov_a', 'a@ov.test', 'pwA')
        self.other = User.objects.create_user('ov_b', 'b@ov.test', 'pwB')
        self.project = mkproject(name='A', github_repo='a/a', owner=self.user)
        self.foreign = mkproject(name='B', github_repo='b/b', owner=self.other)
        self.client.force_login(self.user)

    def _connect(self, project=None, models=SERVED, embedding_models=()):
        cred, _ = ProjectCredential.objects.get_or_create(project=project or self.project)
        cred.endpoint = {
            'base_url': SERVER,
            'auth_token': 'sk-mine',
            'models': list(models),
            'embedding_models': list(embedding_models),
            'checks': passed(*models),
        }
        cred.save()
        return cred

    def _models(self, project=None):
        params = {} if project is None else {'project_id': project.id}
        resp = self.client.get('/api/devtools/harnesses/', params)
        self.assertEqual(resp.status_code, 200, resp.content)
        return resp.json()['models']

    def test_a_blob_of_the_wrong_shape_costs_no_rows_and_no_500(self):
        """FAIL CLOSED ON A SHAPE, not only on a failed decrypt.

        `ProjectCredential.endpoint` returns `{}` when the blob cannot be decrypted or
        parsed, and does that precisely because a raise here takes down the picker's only
        data source (R127). But a blob that decrypts to well-formed JSON of the WRONG
        shape — a list, a string, a bare number — sails through that guard, and `.get` on
        it is an AttributeError, i.e. a 500 on `/harnesses/`: every model gone, not one
        row. The setter cannot write one, so this is defence rather than a live path —
        which is the argument for one cheap line, not against it.
        """
        import json

        from django.conf import settings

        cred, _ = ProjectCredential.objects.get_or_create(project=self.project)
        for junk in ([1, 2, 3], 'a string', 42, None):
            fernet = Fernet(settings.CREDENTIAL_ENCRYPTION_KEY.encode())
            cred.endpoint_enc = fernet.encrypt(json.dumps(junk).encode())
            cred.save(update_fields=['endpoint_enc'])
            models = self._models(self.project)  # asserts 200 for us
            self.assertEqual(
                [m for m in models if m['provider'] == 'endpoint'], [], f'junk={junk!r}'
            )
            # …and the rest of the catalog is untouched, which is the point of degrading.
            self.assertEqual({m['id'] for m in models}, _STATIC_IDS, f'junk={junk!r}')

    # ── the rows exist, per project ──────────────────────────────────────────

    def test_a_connected_project_gets_one_row_per_model_its_server_serves(self):
        self._connect()
        mine = [m for m in self._models(self.project) if m['provider'] == 'endpoint']
        self.assertEqual([m['id'] for m in mine], [f'{ENDPOINT_PREFIX}{m}' for m in SERVED])
        self.assertEqual([m['name'] for m in mine], SERVED)
        self.assertEqual([m['runtime'] for m in mine], ['endpoint', 'endpoint'])

    def test_the_overlay_is_additive_never_a_substitution(self):
        """The checked-in catalog is a SUBSET of what a connected project is offered, and
        every id in it still arrives. A picker that replaced the list would be a
        regression nobody would see until someone reached for Claude."""
        self._connect()
        ids = {m['id'] for m in self._models(self.project)}
        self.assertTrue(_STATIC_IDS <= ids)
        self.assertEqual(ids - _STATIC_IDS, {f'{ENDPOINT_PREFIX}{m}' for m in SERVED})

    def test_a_project_with_no_credential_row_at_all_adds_nothing(self):
        """What a project created through Integrations looks like after the credential
        consolidation — no row, not an empty blob. It must be no rows, not a 500."""
        self.assertFalse(ProjectCredential.objects.filter(project=self.project).exists())
        self.assertEqual({m['id'] for m in self._models(self.project)}, _STATIC_IDS)

    def test_a_project_with_a_credential_but_no_connection_adds_nothing(self):
        ProjectCredential.objects.create(project=self.project)
        self.assertEqual({m['id'] for m in self._models(self.project)}, _STATIC_IDS)

    def test_no_project_in_scope_is_the_checked_in_catalog_unchanged(self):
        """The Create Project form asks with no project — there is no server whose rows
        they would be, and the SPA sends no `project_id` at all."""
        self._connect()
        self.assertEqual({m['id'] for m in self._models()}, _STATIC_IDS)

    def test_the_embedder_carries_that_capability_and_the_chat_models_carry_images(self):
        """The server's own word, repeated. The picker draws a disabled row off this one
        capability; inferring it from the id would be a coincidence dressed as a fact.
        The chat models carry `images` — the wire's fact, not a guess about the model (D13)."""
        self._connect(models=[*SERVED, EMBEDDER], embedding_models=[EMBEDDER])
        by_name = {
            m['name']: m['capabilities']
            for m in self._models(self.project)
            if m['provider'] == 'endpoint'
        }
        self.assertEqual(by_name[EMBEDDER], ['embedding'])
        self.assertEqual([by_name[m] for m in SERVED], [['images'], ['images']])

    def test_every_unasked_field_is_empty_rather_than_guessed(self):
        self._connect()
        for row in [m for m in self._models(self.project) if m['provider'] == 'endpoint']:
            self.assertEqual(row['reasoning_levels'], [])
            self.assertEqual(row['default_reasoning_level'], '')
            self.assertEqual(row['context_window'], 0)
            self.assertEqual(row['tier'], '')

    # ── whose models they are ────────────────────────────────────────────────

    def test_a_non_owner_gets_no_endpoint_rows_and_still_gets_a_200(self):
        """THE SECURITY HALF AND THE AVAILABILITY HALF, IN ONE ASSERTION. The model ids a
        box serves say what someone runs on their own GPUs, so another tenant must not
        read them. But this route is the model picker — unconditionally 200 for any
        signed-in user — and a project id the caller does not own must not start 404ing
        the list the whole picker depends on. So the ownership refusal degrades to "no
        server rows" rather than propagating."""
        self._connect(project=self.foreign)
        body = self._models(self.foreign)
        self.assertEqual({m['id'] for m in body}, _STATIC_IDS)
        self.assertEqual([m for m in body if m['provider'] == 'endpoint'], [])

    def test_a_project_id_that_does_not_exist_is_the_plain_catalog(self):
        self.assertEqual({m['id'] for m in self._models_by_id(10_000_000)}, _STATIC_IDS)

    def _models_by_id(self, project_id):
        resp = self.client.get('/api/devtools/harnesses/', {'project_id': project_id})
        self.assertEqual(resp.status_code, 200, resp.content)
        return resp.json()['models']


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class RefusedByNameWhereThisPlaneCannotDialIt(TestCase):
    """Every cloud surface the picker can now hand one of these ids to.

    Each of the three answered WRONGLY before this branch, and all three for the same
    reason: they ask the checked-in catalog whether a row exists, and for a model on
    someone's own box the answer is always no.
    """

    def setUp(self):
        self.user = User.objects.create_user('ov_c', 'c@ov.test', 'pwC')
        self.project = mkproject(name='C', github_repo='c/c', owner=self.user)
        self.model = f'{ENDPOINT_PREFIX}qwen3:8b'

    def test_cloud_chat_refuses_it_instead_of_spending_the_anthropic_key(self):
        """THE WRONG-VENDOR SPEND, one door further in. No catalog row means the roster
        check below says nothing, and the id reaches the in-process Anthropic client — a
        post to api.anthropic.com carrying a model it has never heard of, on the user's
        own credential. That is `bcc1e0ac`'s shape arriving through the picker."""
        from ninja.errors import HttpError

        from ..api import chat_modes

        with self.assertRaises(HttpError) as caught:
            chat_modes._assert_chat_model(self.model, project=self.project)
        self.assertEqual(caught.exception.status_code, 400)
        detail = str(caught.exception)
        self.assertIn('server you connected', detail)
        # NOT the roster sentence: a ticket run cannot execute one either, so promising
        # it there sends the user somewhere it also does not work.
        self.assertNotIn('ticket runs', detail)

    def test_a_served_vendor_turn_is_still_admitted_whole(self):
        """The `vendor` early-return is how openai/google reach cloud chat, and this gate
        must keep passing those through untouched."""
        from ..api import chat_modes

        self.assertIsNone(
            chat_modes._assert_chat_model('gpt-5', project=self.project, vendor='openai')
        )

    def test_a_served_turn_on_the_namespace_is_admitted_now_that_the_loop_dials(self):
        """THE REPLACEMENT for `test_the_namespace_is_refused_even_when_a_vendor_was_elected`,
        and the ordering it pinned moved with it.

        That test held the refusal ABOVE the `vendor` early-return for a measured reason:
        `vendor_provider` elects from `provider_for(model)` gated only on
        `enabled_providers()` = `VARIC_HTTP_PROVIDERS ∩ frozenset(_BASE_URLS)`, and
        `endpoint` is already IN `_BASE_URLS` — so adding it to that env var would have
        skipped the refusal and dropped the turn into a loop that could not serve it: the
        model resolved to None, no base_url reached the wire, and the key lookup 400'd a
        KEYLESS box. Its own docstring named the honest edit: "when the seam really can
        serve this dialect, deleting this gate is the honest edit."

        The seam can serve it now. The five cells are filled and the turn is proven to
        reach `tool_round` with the project's own URL and the blob's token —
        `devtools/test_cloud_endpoint_dial.py`, which also pins that an UNSERVED turn
        (every turn until an operator lights the vendor) still gets the refusal below.
        """
        from ..api import chat_modes

        self.assertIsNone(
            chat_modes._assert_chat_model(self.model, project=self.project, vendor='endpoint')
        )

    def test_a_cloud_workflow_agent_step_keeps_the_server_model_never_haiku(self):
        """A step naming the project's server model runs that model on that server — the
        old uncataloged-id fallback ran Haiku on the Anthropic key for it."""
        from agentbuilder.llm import _resolve_agent_model

        self.assertEqual(_resolve_agent_model(self.model, project=self.project), self.model)

    def test_a_harness_slot_holds_it_in_any_role(self):
        """The model EXISTS — this very route just listed it. Every role may hold it (tickets
        run it on pi), never "Unknown model" (R577)."""
        from ..api.harnesses import _validate_harness_models

        _validate_harness_models(self.model, self.model, {'bughunter': self.model})

    def test_a_malformed_id_is_still_an_unknown_model(self):
        """Outside the namespace a vendor id typed in the picker is kept as typed (its wrong
        spelling fails when it runs); one that is not a single word is no model id at all."""
        from ninja.errors import HttpError

        from ..api.harnesses import _validate_harness_models

        with self.assertRaises(HttpError) as caught:
            _validate_harness_models('not a real model', 'claude-opus-4-8', {})
        self.assertIn('Unknown model', str(caught.exception))


class TheRowShapeIsTheSchemaShape(TestCase):
    """The half of the coupling llm_core structurally cannot assert.

    `llm_core/catalog/tests/test_endpoint_rows.py` pins that `rows_from` emits exactly ten
    keys, and that catches a drift made on the BUILDER. It cannot catch the mirror —
    a field added to `ModelCatalogEntryOut` with `rows_from` left alone — because it
    may not import Django (`test_llm_core_purity`). Only this suite can see both.

    AND NOTHING ELSE WOULD NOTICE. A ninja `Schema` is pydantic with `extra='ignore'`
    and a default on every field but `id`/`name`, so the new field does not raise here:
    every endpoint row silently ships whatever default the author happened to write,
    for a box nobody asked. `supports_streaming: bool = True` is the shape of it — a
    claim about someone's llama-server made by a line that never mentioned it.
    """

    def test_every_schema_field_is_a_key_the_shared_builder_sets(self):
        from llm_core import endpoint_rows

        from ..schemas import ModelCatalogEntryOut

        row = endpoint_rows.rows_from(['qwen3:8b'])[0]
        missing = set(ModelCatalogEntryOut.model_fields) - set(row)
        self.assertEqual(
            missing,
            set(),
            f'ModelCatalogEntryOut gained {sorted(missing)} and rows_from does not set '
            f'it — every server row would ship the schema default silently.',
        )
