"""The chat's "Project default" is a model that answers for THIS project, on its chosen AI.

* It follows the AI the project chose (its harness's vendors, first slot first). Another
  connected vendor adds rows to the picker; it never takes the default over.
* Where the chosen AI is not connected there is no default: it never moves to a vendor
  nobody chose, and the send is refused in the chosen AI's words.
* No AI chosen is no default, whatever keys are saved: `GET /harnesses/` says '' and a
  send is refused with "No AI chosen for this project" (R577).
* What is served is what a send that names no model runs on -- one function.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_default_model
    infra/scripts/backend_tests.sh devtools.tests.test_chat_default_model
"""

import json
import os
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from credentials_core import ANTHROPIC, ANTHROPIC_SUBSCRIPTION
from llm_core.providers.tests.vendor_stub_harness import ANSWER, VendorStub

from .. import api, model_catalog_gen
from ..api.core_harness import NO_MODEL
from ..credresolve import write_secret
from ..factories import mkproject
from ..models import DevToolsHarness, Project
from .test_chat_all_models import SERVED, _Chat, frames, shipped
from .test_local_box import _Create

HAIKU = model_catalog_gen.model_for_tier('cheap', 'anthropic')
LUNA = model_catalog_gen.model_for_tier('cheap', 'openai')


class _Default(_Chat):
    def default(self, project=None):
        """What the picker is told, which is also what the resolver answers a send with."""
        project = Project.objects.get(pk=(project or self.project).pk)
        served = self.roster(project)['chat_default_model']
        self.assertEqual(served, api.chat_default_model(project))
        return served

    def own_server(self):
        """The AI "My model" creates: every role on the server's model."""
        res = self.client.post(
            '/api/devtools/harnesses/',
            data=json.dumps({'name': 'My model', 'worker_model': SERVED, 'review_model': SERVED}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.chose(DevToolsHarness.objects.get(pk=res.json()['id']).pk)

    def chose(self, harness_id, **fields):
        Project.objects.filter(pk=self.project.pk).update(harness_id=harness_id, **fields)
        self.project = Project.objects.get(pk=self.project.pk)


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class OnThisComputer(_Default, _Create):
    def setUp(self):
        super().setUp()
        (self.repo / 'README.md').write_text('hello from the folder\n')
        res = self.create(
            repo_path=str(self.repo), harness_id='claude', model_access='subscription'
        )
        self.project = Project.objects.get(pk=res.json()['id'])

    def subscribe(self):
        write_secret(self.project, ANTHROPIC, 'sk-ant-oat01-FAKE', kind=ANTHROPIC_SUBSCRIPTION)

    def test_nothing_connected_has_no_default(self):
        with shipped(), patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-ant-AMBIENT'}):
            self.assertEqual(self.default(), '')
            # A send that names no model is still refused in the project's own words.
            res = self.send(self.project, '')
        self.assertEqual(res.status_code, 400)
        self.assertIn('Claude is not connected for this project yet', res.json()['detail'])

    def test_a_project_with_only_its_own_server_defaults_to_it_and_it_answers(self):
        with VendorStub() as stub, shipped():
            self.connect(self.project, stub.url)
            self.own_server()
            self.assertEqual(self.default(), SERVED)
            answer, done = self.turn(self.project, '')
        self.assertTrue(answer.startswith(ANSWER), answer)
        self.assertEqual(done['model_used'], SERVED)

    def test_a_servers_embedding_model_is_never_the_default(self):
        with VendorStub() as stub, shipped():
            self.connect(
                self.project,
                stub.url,
                models=['embedder', 'stub-model'],
                embedding_models=['embedder'],
            )
            self.own_server()
            self.assertEqual(self.default(), SERVED)

    def test_a_claude_project_keeps_claude_when_an_openai_key_is_added(self):
        self.subscribe()
        with shipped():
            self.assertEqual(self.default(), HAIKU)
            self.keys(self.project, openai='sk-oai-added')
            self.assertEqual(self.default(), HAIKU)

    def test_a_chatgpt_project_keeps_gpt_when_a_claude_key_is_added(self):
        self.chose('codex', model_access='api_key')
        self.keys(self.project, openai='sk-oai-mine')
        with VendorStub() as stub, shipped(VARIC_OPENAI_BASE_URL=stub.url):
            self.assertEqual(self.default(), LUNA)
            write_secret(self.project, ANTHROPIC, 'sk-ant-api03-added')
            self.assertEqual(self.default(), LUNA)
            _, done = self.turn(self.project, '')
        self.assertEqual(done['model_used'], LUNA)

    def test_a_chosen_ai_that_is_not_connected_never_moves_to_a_held_key(self):
        # Claude was chosen and never connected; the OpenAI key is all this project has.
        self.keys(self.project, openai='sk-oai-mine')
        with VendorStub() as stub, shipped(VARIC_OPENAI_BASE_URL=stub.url):
            self.assertEqual(self.default(), '')
            res = self.send(self.project, '')
        self.assertEqual(res.status_code, 400)
        self.assertIn('Claude is not connected for this project yet', res.json()['detail'])
        self.assertEqual(stub.turns(), [])

    def test_nothing_held_moves_a_chosen_ai_that_is_not_connected(self):
        self.chose('codex', model_access='api_key')
        with VendorStub() as stub, shipped():
            self.connect(self.project, stub.url)
            self.keys(self.project, google='AIza-mine')
            write_secret(self.project, ANTHROPIC, 'sk-ant-api03-added')
            self.assertEqual(self.default(), '')

    def test_no_ai_chosen_is_refused_whatever_keys_are_saved(self):
        self.chose(None)
        self.subscribe()
        self.keys(self.project, openai='sk-oai-mine', google='AIza-mine')
        with VendorStub() as stub, shipped(VARIC_OPENAI_BASE_URL=stub.url):
            self.connect(self.project, stub.url)
            self.assertEqual(self.default(), '')
            res = self.send(self.project, '')
        self.assertEqual((res.status_code, res.json()['detail']), (400, NO_MODEL))
        self.assertEqual(stub.turns(), [])

    def test_a_mixed_crew_follows_the_vendor_that_writes(self):
        # `claude_codex`: Claude writes, ChatGPT reviews.
        self.chose('claude_codex')
        self.subscribe()
        self.keys(self.project, openai='sk-oai-mine', google='AIza-mine')
        with shipped():
            self.assertEqual(self.default(), HAIKU)

    def test_a_mixed_crew_whose_writer_is_not_connected_follows_its_reviewer(self):
        # The reviewer is chosen too: a crew's own vendors are its choice.
        self.chose('claude_codex')
        self.keys(self.project, openai='sk-oai-mine', google='AIza-mine')
        with shipped():
            self.assertEqual(self.default(), LUNA)

    def test_a_project_with_no_account_of_its_own_spends_the_workspaces_key(self):
        # The unchanged create flow puts a local project on the subscription; nothing of its own.
        write_secret(
            None,
            ANTHROPIC,
            'sk-ant-api03-ws',
            workspace=self.project.workspace,
            owner=self.project.owner,
        )
        with shipped():
            self.assertEqual(self.default(), HAIKU)
        self.assertFalse(api._spends_subscription(self.project))
        self.assertEqual(api._model_access_of(self.project), 'api_key')

    def test_the_workspaces_subscription_serves_a_project_with_none_of_its_own(self):
        write_secret(
            None,
            ANTHROPIC,
            'sk-ant-oat01-ws',
            kind=ANTHROPIC_SUBSCRIPTION,
            workspace=self.project.workspace,
            owner=self.project.owner,
        )
        Project.objects.filter(pk=self.project.pk).update(model_access='api_key')
        self.project.refresh_from_db()
        self.assertTrue(api._spends_subscription(self.project))
        with shipped():
            self.assertEqual(self.default(), HAIKU)

    def test_a_project_on_its_own_accounts_keeps_its_choice(self):
        self.subscribe()
        write_secret(
            None,
            ANTHROPIC,
            'sk-ant-api03-ws',
            workspace=self.project.workspace,
            owner=self.project.owner,
        )
        self.assertTrue(api._spends_subscription(self.project))


class Hosted(_Default, TestCase):
    def setUp(self):
        self.user = User.objects.create_user('hosted', 'h@example.com', 'pw')
        self.client.force_login(self.user)
        self.project = mkproject(name='Cloud', owner=self.user, github_repo='acme/web')

    def test_nothing_connected_has_no_default(self):
        self.chose('claude')
        with shipped(), patch.dict(os.environ, {'ANTHROPIC_API_KEY': ''}):
            self.assertEqual(self.default(), '')
            res = self.send(self.project, '')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(
            res.json()['detail'],
            'No Anthropic API key set for this project. Add one in Settings → AI providers.',
        )

    def test_a_claude_project_keeps_claude_when_an_openai_key_is_added(self):
        self.chose('claude')
        write_secret(self.project, ANTHROPIC, 'sk-ant-api03-mine')
        self.keys(self.project, openai='sk-oai-added')
        with shipped():
            self.assertEqual(self.default(), HAIKU)

    def test_a_chatgpt_project_keeps_gpt_when_a_claude_key_is_added(self):
        self.chose('codex')
        self.keys(self.project, openai='sk-oai-mine')
        write_secret(self.project, ANTHROPIC, 'sk-ant-api03-added')
        with shipped():
            self.assertEqual(self.default(), LUNA)

    def test_a_send_that_names_no_model_at_all_runs_on_the_default(self):
        # The body carries no `model` key: the server picks from what is connected.
        self.chose('codex')
        self.keys(self.project, openai='sk-oai-mine')
        with VendorStub() as stub, shipped(VARIC_OPENAI_BASE_URL=stub.url):
            res = self.client.post(
                f'/api/devtools/chat/stream/?project_id={self.project.id}',
                {'message': 'hi'},
                content_type='application/json',
            )
            self.assertEqual(res.status_code, 200, getattr(res, 'content', b'')[:300])
            done = frames(res)[-1]
        self.assertEqual(done['model_used'], LUNA)

    def test_a_vendor_this_server_is_not_lit_for_is_never_the_default(self):
        self.chose('codex')
        self.keys(self.project, openai='sk-oai-mine')
        write_secret(self.project, ANTHROPIC, 'sk-ant-api03-added')
        with patch.dict(os.environ, {'VARIC_HTTP_PROVIDERS': '', 'VARIC_HTTP_SURFACES': ''}):
            self.assertEqual(self.default(), '')

    def test_no_ai_chosen_is_refused_whatever_keys_are_saved(self):
        self.chose(None)
        write_secret(self.project, ANTHROPIC, 'sk-ant-api03-mine')
        self.keys(self.project, openai='sk-oai-mine')
        with shipped():
            self.assertEqual(self.default(), '')
            res = self.send(self.project, '')
        self.assertEqual((res.status_code, res.json()['detail']), (400, NO_MODEL))

    def test_a_pinned_project_never_falls_to_another_vendor(self):
        self.chose('codex', provider_pin='openai')
        write_secret(self.project, ANTHROPIC, 'sk-ant-api03-mine')
        with shipped():
            self.assertEqual(self.default(), '')
            self.keys(self.project, openai='sk-oai-mine')
            self.assertEqual(self.default(), LUNA)
