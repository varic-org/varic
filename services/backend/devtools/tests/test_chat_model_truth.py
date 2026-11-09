"""What the chat picker is told is what a send does — found with real keys, 2026-10-06.

* A key added in Integrations is the project's own provider key: the status names the
  vendor, and the model answers on that key. A connection row an older build wrote for
  OpenAI or Gemini is NOT one — one store, the one every lane reads.
* A missing key is refused in a sentence that names a door that works (Settings → AI providers).
* `GET /harnesses/` says which chat runtimes apply an effort, and which model a send that
  names none runs on.
* A vendor that denies the account, or has no quota for it, is quoted — not reported as a
  bad key or a moment's rate limit.

  infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_model_truth
  infra/scripts/backend_tests.sh devtools.tests.test_chat_model_truth
"""

import os
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from agentbuilder.models import Connection
from credentials_core import ANTHROPIC, ANTHROPIC_SUBSCRIPTION
from llm_core.providers.tests.vendor_stub_harness import ANSWER, PLAIN, VendorStub

from .. import model_catalog_gen
from .. import vendor_matrix_harness as vm
from ..api import core_chat
from ..credresolve import write_secret
from ..factories import mkproject
from ..models import DevToolsConversation, DevToolsMessage, Project
from .test_chat_all_models import GEMINI, GPT, _Chat, frames, shipped
from .test_local_box import _Create
from .test_plane_parity import _SHIPPED_HTTP_FLAGS

DENIED = {
    'error': {
        'code': 403,
        'message': 'Your project has been denied access. Please contact support.',
        'status': 'PERMISSION_DENIED',
    }
}
NO_QUOTA = {
    'error': {
        'code': 429,
        'message': 'Quota exceeded for metric: free_tier_input_token_count, limit: 0, '
        'model: gemini-3.1-pro',
        'status': 'RESOURCE_EXHAUSTED',
    }
}
OUT_OF_CREDIT = {
    'error': {
        'message': 'You exceeded your current quota, please check your plan and billing details.',
        'type': 'insufficient_quota',
        'code': 'insufficient_quota',
    }
}


class _Truth(_Chat):
    """The assertions, run on a project on this computer and on a hosted one."""

    def add_key(self, **keys):
        """What Integrations → "Add key" sends for an OpenAI or Gemini slot."""
        res = self.client.put(
            f'/api/devtools/projects/{self.project.id}/credentials/',
            {'provider_keys': keys},
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def status(self):
        return self.client.get(f'/api/devtools/projects/{self.project.id}/credentials/').json()

    def error(self, model, **body):
        res = self.send(self.project, model, **body)
        self.assertEqual(res.status_code, 200, getattr(res, 'content', b'')[:300])
        got = frames(res)
        self.assertIn('error', got[-1], got)
        return got[-1]['error']

    def test_a_key_added_in_integrations_is_the_key_the_model_answers_on(self):
        self.assertEqual(self.status()['provider_keys_set'], [])
        self.assertEqual(self.add_key(openai='sk-oai-added')['provider_keys_set'], ['openai'])
        with VendorStub() as stub, shipped(VARIC_OPENAI_BASE_URL=stub.url):
            answer, _ = self.turn(self.project, GPT)
        self.assertTrue(answer.startswith(ANSWER), answer)
        self.assertEqual({s['key'] for s in stub.seen}, {'sk-oai-added'})

    def test_a_workspace_key_acts_for_the_project_but_is_not_its_own(self):
        """R635: the gates and the picker read every key that acts; the project's card only its own."""
        self.project = vm.on_workspace_key(self.project, 'openai')
        status = self.status()
        self.assertEqual((status['provider_keys_set'], status['key_tails']), (['openai'], {}))

    def test_the_same_for_a_gemini_key(self):
        self.assertEqual(self.add_key(google='AIza-added')['provider_keys_set'], ['google'])
        with VendorStub() as stub, shipped(VARIC_GOOGLE_BASE_URL=stub.url):
            answer, _ = self.turn(self.project, GEMINI)
        self.assertTrue(answer.startswith(ANSWER), answer)
        self.assertEqual({s['key'] for s in stub.seen}, {'AIza-added'})

    def test_a_connection_row_for_the_vendor_is_not_the_projects_key(self):
        for integration, model, vendor in (('openai', GPT, 'OpenAI'), ('gemini', GEMINI, 'Google')):
            with self.subTest(integration=integration):
                row = Connection(
                    project=self.project,
                    owner=self.project.owner,
                    integration=integration,
                    name=integration,
                )
                row.secret_config = {'api_key': 'sk-in-the-other-store'}
                row.save()
                self.assertEqual(self.status()['provider_keys_set'], [])
                with VendorStub() as stub, shipped(VARIC_OPENAI_BASE_URL=stub.url):
                    res = self.send(self.project, model)
                self.assertEqual(res.status_code, 400)
                self.assertEqual(
                    res.json()['detail'],
                    f'No {vendor} API key set for this project. Add one in Settings → AI providers.',
                )
                self.assertEqual(stub.seen, [])

    def test_the_picker_is_told_which_runtimes_apply_an_effort(self):
        with shipped():
            body = self.roster(self.project)
        self.assertIn('claude', body['chat_effort_runtimes'])
        self.assertLessEqual(set(body['chat_effort_runtimes']), set(body['chat_runtimes']))
        # A GPT or Gemini tool round carries no reasoning level, so neither row has a dial.
        self.assertNotIn('codex', body['chat_effort_runtimes'])
        self.assertNotIn('pi', body['chat_effort_runtimes'])

    def test_an_effort_sent_for_such_a_row_is_answered_without_it_and_logged(self):
        self.add_key(openai='sk-oai-added')
        with (
            VendorStub() as stub,
            shipped(VARIC_OPENAI_BASE_URL=stub.url),
            self.assertLogs('varic.devtools', 'INFO') as logs,
        ):
            answer, _ = self.turn(self.project, GPT, effort='high')
        self.assertTrue(answer.startswith(ANSWER), answer)
        self.assertEqual({s['effort'] for s in stub.seen}, {'none'})
        self.assertTrue(any("chat effort 'high' not applied" in line for line in logs.output))

    def test_the_project_default_names_the_model_a_send_without_one_runs_on(self):
        # The default is the chosen AI's (R577): a ChatGPT project, its OpenAI key added.
        Project.objects.filter(pk=self.project.pk).update(harness_id='codex')
        self.project.refresh_from_db()
        self.add_key(openai='sk-oai-added')
        with VendorStub() as stub, shipped(VARIC_OPENAI_BASE_URL=stub.url):
            named = self.roster(self.project)['chat_default_model']
            _, done = self.turn(self.project, '')
        self.assertEqual(named, done['model_used'])
        self.assertEqual(model_catalog_gen.provider_for(named), 'openai')

    def test_a_vendor_that_denies_the_account_is_quoted_and_the_key_is_not_blamed(self):
        self.add_key(google='AIza-added')
        with VendorStub(refuse=(403, DENIED)) as stub, shipped(VARIC_GOOGLE_BASE_URL=stub.url):
            said = self.error(GEMINI)
        self.assertIn('Google accepted the key', said)
        self.assertIn('Your project has been denied access. Please contact support.', said)
        self.assertNotIn('reconnect', said)

    def test_no_quota_is_not_a_rate_limit(self):
        self.add_key(google='AIza-added', openai='sk-oai-added')
        for model, env, refusal in (
            (GEMINI, 'VARIC_GOOGLE_BASE_URL', NO_QUOTA),
            (GPT, 'VARIC_OPENAI_BASE_URL', OUT_OF_CREDIT),
        ):
            with (
                self.subTest(model=model),
                VendorStub(refuse=(429, refusal)) as stub,
                shipped(**{env: stub.url}),
            ):
                said = self.error(model)
                self.assertIn('has no quota', said)
                self.assertIn(refusal['error']['message'][:40], said)
                self.assertNotIn('retry shortly', said)

    def test_a_long_conversation_is_summarised_on_its_own_vendor_when_claude_is_not_there(self):
        # It was Haiku on the Anthropic key or nothing: a GPT-only project's compaction
        # failed every turn and the whole history was sent, silently, forever.
        self.add_key(openai='sk-oai-added')
        conversation = DevToolsConversation.objects.create(
            model=GPT, owner=self.project.owner, project=self.project
        )
        for n in range(6):
            for role in ('user', 'assistant'):
                DevToolsMessage.objects.create(
                    conversation=conversation, role=role, content=f'{role} said thing {n}'
                )
        with (
            patch.object(core_chat, '_TOKEN_THRESHOLD', 10),
            patch.dict(os.environ, {'ANTHROPIC_API_KEY': ''}),
            VendorStub() as stub,
            shipped(VARIC_OPENAI_BASE_URL=stub.url),
        ):
            _, done = self.turn(self.project, GPT, conversation_id=str(conversation.id))
        self.assertTrue(done['compacted'])
        summary = stub.seen[0]
        self.assertEqual(
            (summary['tools'], summary['key'], summary['model']),
            ([], 'sk-oai-added', model_catalog_gen.model_for_tier('cheap', 'openai')),
        )
        conversation.refresh_from_db()
        self.assertEqual(conversation.compact_summary, PLAIN)

    def test_a_refusal_never_carries_the_key(self):
        self.add_key(openai='sk-oai-added-0123456789')
        echo = {'error': {'message': 'Incorrect API key provided: sk-oai-added-0123456789.'}}
        with VendorStub(refuse=(401, echo)) as stub, shipped(VARIC_OPENAI_BASE_URL=stub.url):
            said = self.error(GPT)
        self.assertIn('reconnect the OpenAI key', said)
        self.assertNotIn('sk-oai-added-0123456789', said)


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class OnThisComputer(_Truth, _Create):
    def setUp(self):
        super().setUp()
        (self.repo / 'README.md').write_text('hello from the folder\n')
        res = self.create(repo_path=str(self.repo), harness_id='codex', model_access='api_key')
        self.project = Project.objects.get(pk=res.json()['id'])

    def test_nothing_connected_is_reported_as_nothing(self):
        with patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-ant-AMBIENT'}):
            status = self.status()
        # A key in this app's environment pays for nothing here, so it connects nothing.
        self.assertEqual(
            (
                status['anthropic_set'],
                status['subscription_set'],
                status['provider_keys_set'],
                'platform_anthropic' in status,
            ),
            (False, False, [], False),
        )

    def test_a_claude_project_default_is_named_too(self):
        Project.objects.filter(pk=self.project.pk).update(
            model_access=Project.ModelAccess.SUBSCRIPTION, harness_id='claude'
        )
        project = Project.objects.get(pk=self.project.pk)
        write_secret(project, ANTHROPIC, 'sk-ant-oat01-FAKE', kind=ANTHROPIC_SUBSCRIPTION)
        with shipped():
            named = self.roster(self.project)['chat_default_model']
        self.assertEqual(model_catalog_gen.provider_for(named), 'anthropic')
        self.assertEqual(named, model_catalog_gen.model_for('classifier', ['anthropic']))


class Hosted(_Truth, TestCase):
    def setUp(self):
        self.user = User.objects.create_user('hosted', 'h@example.com', 'pw')
        self.client.force_login(self.user)
        self.project = mkproject(name='Cloud', owner=self.user, github_repo='acme/web')

    def test_the_deployments_own_claude_key_connects_nothing(self):
        # R577: the operator's key never pays for a project, so it is neither stated nor
        # counted -- the status says what the PROJECT holds, and here it holds nothing.
        with patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-ant-AMBIENT'}):
            status = self.status()
        self.assertNotIn('platform_anthropic', status)
        self.assertEqual((status['anthropic_set'], status['provider_keys_set']), (False, []))

    def test_dark_vendors_have_no_effort_row_either(self):
        with patch.dict(os.environ, {'VARIC_HTTP_PROVIDERS': '', 'VARIC_HTTP_SURFACES': ''}):
            body = self.roster(self.project)
        self.assertEqual(body['chat_effort_runtimes'], ['claude'])
        self.assertEqual(body['chat_runtimes'], ['claude'])
        with patch.dict(os.environ, _SHIPPED_HTTP_FLAGS):
            # A project's own server renders what its connect found it accepts.
            self.assertEqual(
                self.roster(self.project)['chat_effort_runtimes'], ['claude', 'endpoint']
            )
