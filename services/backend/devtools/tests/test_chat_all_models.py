"""Every model the chat picker offers answers in chat — on this computer and hosted.

The picker's roster is SERVED (`GET /harnesses/` `chat_runtimes`), and it is what the
stream route runs: a row whose runtime is in it is never refused for being that kind of
model. On the desktop profile the vendors are lit by the profile itself
(`config/settings_desktop.py`), so a project on this computer chats on its own OpenAI key,
its own Gemini key and the server it connected, with the same read-only tools over the same
folder the Claude turn reads.

The vendor is `llm_core/providers/tests/vendor_stub_harness.VendorStub` at loopback — the
real wire code, no real vendor, no key.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_all_models
    infra/scripts/backend_tests.sh devtools.tests.test_chat_all_models
"""

import json
import os
from decimal import Decimal
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from credentials_core import ANTHROPIC, ANTHROPIC_SUBSCRIPTION
from llm_core import vendor_complete
from llm_core.providers.tests.vendor_stub_harness import ANSWER, PLAIN, VendorStub

from .. import api, model_catalog_gen, subscription_llm, vendor_route  # noqa: F401
from ..api import chat_modes
from ..credresolve import write_secret
from ..endpoint_checks_harness import passed
from ..factories import mkproject
from ..models import DevToolsMessage, Project, ProjectCredential
from .test_local_box import _Create
from .test_plane_parity import _SHIPPED_HTTP_FLAGS, PROVEN_ON_DESKTOP_ONLY

GPT, GEMINI, CLAUDE = 'gpt-5.6-luna', 'gemini-3.6-flash', 'claude-sonnet-4-6'
SERVED = f'{model_catalog_gen.ENDPOINT_PREFIX}stub-model'
ON_DESKTOP = settings.SETTINGS_MODULE == 'config.settings_desktop'
HOSTED_RUNTIMES = ['claude', 'codex', 'endpoint', 'pi']
EVERY_RUNTIME = sorted(HOSTED_RUNTIMES + list(PROVEN_ON_DESKTOP_ONLY) * ON_DESKTOP)


def shipped(**extra):
    """The environment a real turn runs in. The desktop profile lights the vendors itself,
    so there nothing is added; hosted is lit by its compose files, whose values are these."""
    return patch.dict(os.environ, {**({} if ON_DESKTOP else _SHIPPED_HTTP_FLAGS), **extra})


def frames(response) -> list:
    body = b''.join(response.streaming_content).decode()
    return [json.loads(line[6:]) for line in body.split('\n\n') if line.startswith('data: ')]


class _Chat:
    def send(self, project, model, message='What is in the README?', **body):
        return self.client.post(
            f'/api/devtools/chat/stream/?project_id={project.id}',
            {'message': message, 'model': model, **body},
            content_type='application/json',
        )

    def turn(self, project, model, **body):
        res = self.send(project, model, **body)
        self.assertEqual(res.status_code, 200, getattr(res, 'content', b'')[:300])
        got = frames(res)
        self.assertIn('done', got[-1], got)
        return ''.join(f.get('delta', '') for f in got), got[-1]

    def keys(self, project, **keys):
        cred, _ = ProjectCredential.objects.get_or_create(project=project)
        cred.extra_provider_keys = keys
        cred.save()

    def connect(self, project, url, **more):
        cred, _ = ProjectCredential.objects.get_or_create(project=project)
        endpoint = {
            'base_url': url,
            'auth_token': 'tok-my-box',
            'models': ['stub-model'],
            **more,
        }
        # Its models passed Test server: only those run (D2, E1).
        endpoint.setdefault('checks', passed(*endpoint['models']))
        cred.endpoint = endpoint
        cred.save()

    def roster(self, project):
        res = self.client.get(f'/api/devtools/harnesses/?project_id={project.id}')
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()


@skipUnless(ON_DESKTOP, 'the desktop profile is what is under test')
@tag('desktop')
class TheDesktopProfileIsLit(TestCase):
    def test_it_ships_what_hosted_ships_plus_only_the_vendors_proven_here_first(self):
        want = {k: set(v.split(',')) for k, v in _SHIPPED_HTTP_FLAGS.items()}
        self.assertFalse(want['VARIC_HTTP_PROVIDERS'] & set(PROVEN_ON_DESKTOP_ONLY))
        want['VARIC_HTTP_PROVIDERS'] |= set(PROVEN_ON_DESKTOP_ONLY)
        self.assertEqual(
            (set(vendor_complete.enabled_providers()), set(vendor_complete.http_surfaces())),
            (want['VARIC_HTTP_PROVIDERS'], want['VARIC_HTTP_SURFACES']),
        )


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class OnThisComputer(_Chat, _Create):
    """A project made from a folder on this computer."""

    def setUp(self):
        super().setUp()
        (self.repo / 'README.md').write_text('hello from the folder\nsecond line\n')
        Path(self.tmp, 'outside.txt').write_text('outside the folder\n')
        res = self.create(repo_path=str(self.repo), harness_id='codex', model_access='api_key')
        self.project = Project.objects.get(pk=res.json()['id'])

    def test_a_chatgpt_model_answers_on_the_projects_openai_key_and_reads_the_folder(self):
        self.keys(self.project, openai='sk-oai-mine')
        with VendorStub() as stub, shipped(VARIC_OPENAI_BASE_URL=stub.url):
            answer, done = self.turn(self.project, GPT)
        self.assertEqual(answer, ANSWER + 'hello from the folder')
        self.assertEqual(
            [(s['wire'], s['key'], s['model']) for s in stub.seen],
            [('chat-completions', 'sk-oai-mine', GPT)] * 2,
        )
        self.assertLessEqual({'read_file', 'grep_code'}, set(stub.seen[0]['tools']))
        self.assertEqual(done['model_used'], GPT)

    def test_its_spend_is_every_round_at_the_catalogs_price(self):
        self.keys(self.project, openai='sk-oai-mine')
        with VendorStub() as stub, shipped(VARIC_OPENAI_BASE_URL=stub.url):
            _, done = self.turn(self.project, GPT)
        price = model_catalog_gen.pricing(GPT)
        self.assertEqual((done['tokens_input'], done['tokens_output']), (22, 14))
        self.assertAlmostEqual(
            done['cost_usd'], (22 * price['input'] + 14 * price['output']) / 1_000_000
        )
        row = DevToolsMessage.objects.get(pk=done['message_id'])
        self.assertEqual((row.model_used, row.tokens_input), (GPT, 22))
        self.assertEqual(row.cost_usd, Decimal(str(done['cost_usd'])))

    def test_no_model_named_resolves_to_the_projects_own_vendor(self):
        self.keys(self.project, openai='sk-oai-mine')
        with VendorStub() as stub, shipped(VARIC_OPENAI_BASE_URL=stub.url):
            _, done = self.turn(self.project, '')
        self.assertEqual(model_catalog_gen.provider_for(done['model_used']), 'openai')
        self.assertEqual({s['key'] for s in stub.seen}, {'sk-oai-mine'})

    def test_an_effort_from_the_models_ladder_is_taken(self):
        self.keys(self.project, openai='sk-oai-mine')
        with VendorStub() as stub, shipped(VARIC_OPENAI_BASE_URL=stub.url):
            for effort in model_catalog_gen.reasoning_levels(GPT):
                answer, _ = self.turn(self.project, GPT, effort=effort)
                self.assertTrue(answer.startswith(ANSWER), (effort, answer))

    def test_a_gemini_model_answers_on_the_projects_google_key(self):
        self.keys(self.project, google='AIza-mine')
        with VendorStub() as stub, shipped(VARIC_GOOGLE_BASE_URL=stub.url):
            answer, done = self.turn(self.project, GEMINI)
        self.assertEqual(answer, ANSWER + 'hello from the folder')
        self.assertEqual(
            [(s['wire'], s['key'], s['model']) for s in stub.seen],
            [('gemini', 'AIza-mine', GEMINI)] * 2,
        )
        # Priced at Google's list price for the model (`pricing.MODEL_PRICING`).
        self.assertEqual((done['tokens_input'], done['tokens_output']), (22, 14))
        self.assertGreater(done['cost_usd'], 0)

    def test_a_connected_server_answers_on_either_wire(self):
        for wire in ('messages', 'chat-completions'):
            with self.subTest(wire=wire), VendorStub(wires=(wire,)) as stub, shipped():
                self.connect(self.project, stub.url)
                answer, done = self.turn(self.project, SERVED)
                # (The stub's token counts are tiny, and a server's are checked against
                # the prompt: the answer carries that note after it.)
                self.assertTrue(answer.startswith(ANSWER + 'hello from the folder'), answer)
                self.assertEqual(
                    [(s['wire'], s['key'], s['model']) for s in stub.seen],
                    [(wire, 'tok-my-box', 'stub-model')] * 2,
                )
                self.assertEqual(done['model_used'], SERVED)

    def test_a_server_that_cannot_call_tools_still_answers_and_is_offered_none(self):
        with VendorStub(wires=('chat-completions',)) as stub, shipped():
            self.connect(self.project, stub.url, tool_support='no-tools')
            answer, _ = self.turn(self.project, SERVED)
        self.assertTrue(answer.startswith(PLAIN), answer)
        self.assertEqual([s['tools'] for s in stub.seen], [[]])

    def test_what_the_model_may_read_is_what_claude_may_read(self):
        self.keys(self.project, openai='sk-oai-mine')
        for path, kept in (
            ('.git/config', '[core]'),
            ('/etc/hosts', 'localhost'),
            ('../outside.txt', 'outside the folder'),
        ):
            with (
                self.subTest(path=path),
                VendorStub(read=path) as stub,
                shipped(VARIC_OPENAI_BASE_URL=stub.url),
            ):
                answer, _ = self.turn(self.project, GPT)
                self.assertTrue(answer.startswith(ANSWER), answer)
                self.assertNotIn(kept, answer)
        self.assertEqual(
            {t['name'] for t in api.CHAT_TOOL_DEFINITIONS} & {'bash', 'shell', 'write_file'},
            set(),
        )

    def test_a_model_whose_vendor_has_no_key_here_is_refused_before_anything_is_dialled(self):
        with VendorStub() as stub, shipped(VARIC_OPENAI_BASE_URL=stub.url):
            res = self.send(self.project, GPT)
        self.assertEqual(res.status_code, 400)
        self.assertEqual(
            res.json()['detail'],
            'No OpenAI API key set for this project. Add one in Settings → AI providers.',
        )
        self.assertEqual(stub.seen, [])

    def test_a_claude_subscription_project_with_an_openai_key_runs_each_on_its_own(self):
        Project.objects.filter(pk=self.project.pk).update(
            model_access=Project.ModelAccess.SUBSCRIPTION, harness_id='claude'
        )
        project = Project.objects.get(pk=self.project.pk)
        write_secret(project, ANTHROPIC, 'sk-ant-oat01-FAKE', kind=ANTHROPIC_SUBSCRIPTION)
        self.keys(project, openai='sk-oai-mine')
        with shipped():
            self.assertEqual(vendor_route.elect(project, GPT, 'chat'), 'openai')
            self.assertEqual(vendor_route.elect(project, CLAUDE, 'chat'), '')
            self.assertTrue(subscription_llm.serves(project, CLAUDE))

    def test_the_picker_is_served_every_runtime_and_each_is_one_the_route_runs(self):
        with VendorStub() as stub, shipped():
            self.connect(self.project, stub.url)
            body = self.roster(self.project)
            self.assertEqual(sorted(body['chat_runtimes']), EVERY_RUNTIME)
            for model in body['models']:
                with self.subTest(model=model['id']):
                    self.assertIn(model['runtime'], body['chat_runtimes'])
                    vendor = vendor_route.elect(self.project, model['id'], 'chat')
                    chat_modes._assert_chat_model(model['id'], self.project, vendor)


class Hosted(_Chat, TestCase):
    """A cloud project on the hosted server, with the flags its compose files ship."""

    def setUp(self):
        self.user = User.objects.create_user('hosted', 'h@example.com', 'pw')
        self.client.force_login(self.user)
        self.project = mkproject(name='Cloud', owner=self.user, github_repo='acme/web')

    def test_a_chatgpt_model_answers_on_the_projects_key_with_a_price(self):
        self.keys(self.project, openai='sk-oai-cloud')
        with (
            VendorStub() as stub,
            patch.dict(os.environ, {**_SHIPPED_HTTP_FLAGS, 'VARIC_OPENAI_BASE_URL': stub.url}),
        ):
            answer, done = self.turn(self.project, GPT)
        self.assertTrue(answer.startswith(ANSWER), answer)
        self.assertEqual({s['key'] for s in stub.seen}, {'sk-oai-cloud'})
        self.assertGreater(done['cost_usd'], 0)

    def test_a_gemini_model_answers_on_the_projects_key(self):
        self.keys(self.project, google='AIza-cloud')
        with (
            VendorStub() as stub,
            patch.dict(os.environ, {**_SHIPPED_HTTP_FLAGS, 'VARIC_GOOGLE_BASE_URL': stub.url}),
        ):
            answer, _ = self.turn(self.project, GEMINI)
        self.assertTrue(answer.startswith(ANSWER), answer)
        self.assertEqual({s['key'] for s in stub.seen}, {'AIza-cloud'})

    def test_the_served_roster_is_what_this_server_is_lit_for(self):
        with patch.dict(os.environ, _SHIPPED_HTTP_FLAGS):
            self.assertEqual(sorted(self.roster(self.project)['chat_runtimes']), HOSTED_RUNTIMES)
        with patch.dict(os.environ, {'VARIC_HTTP_PROVIDERS': '', 'VARIC_HTTP_SURFACES': ''}):
            self.assertEqual(self.roster(self.project)['chat_runtimes'], ['claude'])
        with patch.dict(
            os.environ, {'VARIC_HTTP_PROVIDERS': 'openai', 'VARIC_HTTP_SURFACES': 'chat'}
        ):
            self.assertEqual(self.roster(self.project)['chat_runtimes'], ['claude', 'codex'])

    def test_every_served_runtime_is_admitted_and_every_other_is_refused(self):
        for flags in (
            _SHIPPED_HTTP_FLAGS,
            {'VARIC_HTTP_PROVIDERS': '', 'VARIC_HTTP_SURFACES': ''},
            {'VARIC_HTTP_PROVIDERS': 'google', 'VARIC_HTTP_SURFACES': 'chat'},
        ):
            with patch.dict(os.environ, flags):
                served = self.roster(self.project)['chat_runtimes']
                for model in (GPT, GEMINI, CLAUDE, SERVED):
                    with self.subTest(flags=flags['VARIC_HTTP_PROVIDERS'], model=model):
                        vendor = vendor_route.elect(self.project, model, 'chat')
                        try:
                            chat_modes._assert_chat_model(model, self.project, vendor)
                            admitted = True
                        except Exception:  # noqa: BLE001 -- the refusal is the answer
                            admitted = False
                        self.assertEqual(admitted, model_catalog_gen.dialect_for(model) in served)
