"""The calls Varic makes for itself run on the AI the project selected (R5xx, slice 4).

A summary, an extraction and the council follow the selection where it is made — the
conversation's model — and the project default (its harness writer's vendor) where nothing
is selected: OpenAI on an OpenAI project, the user's own server on a My model project, Claude
only on a Claude project, and an honest refusal naming "an AI provider" when nothing is
chosen, whatever key sits in this process's environment.

Run: infra/scripts/backend_tests.sh devtools.tests.test_utility_vendor
"""

import json
import os
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from llm_core import vendor_complete
from llm_core.providers.base import CompletionResult

from .. import api  # noqa: F401  (the family head first: siblings import through it)
from ..api import core_chat
from ..factories import builtin_harness, give_anthropic, mkproject
from ..models import DevToolsConversation, DevToolsHarness, DevToolsMessage, ProjectCredential
from ..utility_llm import NO_AI, UNKNOWN_MODEL

_LIT = {
    'VARIC_HTTP_PROVIDERS': 'openai,google,endpoint',
    'VARIC_HTTP_SURFACES': 'extract,classify,chat,agent,consul',
    'ANTHROPIC_API_KEY': 'sk-ant-api03-OPERATOR-key-in-this-process',
    'OPENAI_API_KEY': 'sk-OPERATOR-openai',
}
_TICKET = json.dumps(
    {'what_to_do': 'add alerts', 'acceptance_criteria': ['works'], 'prerequisites': [],
     'notes': '', 'title': 'Alerts'}
)  # fmt: skip
SERVER = 'https://gpu-01.acme.example'
OWN = 'endpoint/qwen3:8b'


class _Base(TestCase):
    def setUp(self):
        env = patch.dict(os.environ, _LIT)
        env.start()
        self.addCleanup(env.stop)
        self.calls = []
        fake = patch.object(vendor_complete, 'complete', side_effect=self._answer)
        fake.start()
        self.addCleanup(fake.stop)
        self.user = User.objects.create_user('u', 'u@t.com', 'pw')
        self.client = Client()
        self.client.force_login(self.user)

    def _answer(self, provider, model, api_key, prompt, **kw):
        self.calls.append(
            {'provider': provider, 'model': model, 'key': api_key, 'base_url': kw.get('base_url')}
        )
        return CompletionResult(_TICKET, model, 10, 5)

    def project(self, harness, *, openai='', anthropic='', mode='cloud'):
        project = mkproject(owner=self.user, name='P', github_repo='o/r', execution_mode=mode,
                            harness=harness)  # fmt: skip
        if openai:
            cred, _ = ProjectCredential.objects.get_or_create(project=project)
            cred.extra_provider_keys = {'openai': openai}
            cred.save()
        if anthropic:
            give_anthropic(project, anthropic)
        return project

    def chat(self, project, model=''):
        conv = DevToolsConversation.objects.create(
            title='c', owner=self.user, project=project, model=model
        )
        DevToolsMessage.objects.create(
            conversation=conv, role='user', content='we should add alerts', timestamp=timezone.now()
        )
        return conv

    def extract(self, project, conv):
        return self.client.post(
            f'/api/devtools/chat/extract-ticket/?project_id={project.id}',
            data=json.dumps({'conversation_id': str(conv.id)}),
            content_type='application/json',
        )

    def consul(self, project, conv):
        res = self.client.post(
            f'/api/devtools/chat/dev-consul/?project_id={project.id}',
            data=json.dumps({'conversation_id': str(conv.id), 'decision_statement': 'Ship?'}),
            content_type='application/json',
        )
        if res.status_code == 200:
            b''.join(res.streaming_content)
        return res

    def served(self, model):
        return {(c['provider'], c['model']) for c in self.calls} == {model}


class AnOpenAIProject(_Base):
    """Only OpenAI connected and chosen: every utility call is OpenAI's, on its own key."""

    def setUp(self):
        super().setUp()
        self.p = self.project(builtin_harness('codex'), openai='sk-project-openai')

    def test_extraction_runs_on_openai_at_its_mid_tier(self):
        res = self.extract(self.p, self.chat(self.p))
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(self.served(('openai', 'gpt-5.6-terra')), self.calls)
        self.assertEqual(self.calls[0]['key'], 'sk-project-openai')

    def test_a_summary_runs_on_openai_at_its_cheap_tier(self):
        core_chat._summarise(self.p, 'sum', 'the chat', model='')
        self.assertTrue(self.served(('openai', 'gpt-5.6-luna')), self.calls)

    def test_the_council_votes_and_synthesises_on_openai(self):
        res = self.consul(self.p, self.chat(self.p))
        self.assertEqual(res.status_code, 200)
        self.assertTrue(self.calls)
        self.assertTrue(self.served(('openai', 'gpt-5.6-terra')), self.calls)


class TheSelectionWins(_Base):
    """Two keys held, a Claude harness: the conversation's model decides, not the key list."""

    def setUp(self):
        super().setUp()
        self.p = self.project(builtin_harness('claude'), openai='sk-oai', anthropic='sk-ant-own')

    def test_a_gpt_chat_summarises_on_gpt_with_a_claude_key_beside_it(self):
        core_chat._summarise(self.p, 'sum', 'the chat', model='gpt-5.6-terra')
        self.assertTrue(self.served(('openai', 'gpt-5.6-luna')), self.calls)

    def test_a_claude_project_still_runs_claude_on_its_own_key(self):
        res = self.extract(self.p, self.chat(self.p, 'claude-haiku-4-5-20251001'))
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(self.served(('anthropic', 'claude-sonnet-4-6')), self.calls)
        self.assertEqual(self.calls[0]['key'], 'sk-ant-own')

    def test_an_id_no_catalog_names_is_refused_never_sent_to_anthropic(self):
        res = self.extract(self.p, self.chat(self.p, 'my-own-model-7b'))
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()['detail'], UNKNOWN_MODEL.format(model='my-own-model-7b'))
        self.assertEqual(self.calls, [])


class OnItsOwnServer(_Base):
    """My model: the server answers, at its address, once its model passed Test server."""

    def setUp(self):
        super().setUp()
        harness = DevToolsHarness.objects.create(
            id='mine', name='My model', owner=self.user, worker_model=OWN, review_model=OWN
        )
        self.p = self.project(harness)
        self.serve('ready')
        # The cloud guard resolves the hostname (SSRF); a documentation name resolves nowhere.
        dns = patch(
            'credentials_core.urlguard.socket.getaddrinfo',
            return_value=[(2, 1, 6, '', ('93.184.216.34', 443))],
        )
        dns.start()
        self.addCleanup(dns.stop)

    def serve(self, verdict):
        cred, _ = ProjectCredential.objects.get_or_create(project=self.p)
        cred.endpoint = {
            'base_url': SERVER, 'auth_token': '', 'models': ['qwen3:8b'],
            'checks': {'v': 2, 'models': {'qwen3:8b': {'verdict': verdict}}},
        }  # fmt: skip
        cred.save()

    def test_extraction_and_the_summary_dial_the_server(self):
        res = self.extract(self.p, self.chat(self.p))
        self.assertEqual(res.status_code, 200, res.content)
        core_chat._summarise(self.p, 'sum', 'the chat')
        self.assertTrue(self.served(('endpoint', OWN)), self.calls)
        self.assertEqual({c['base_url'] for c in self.calls}, {SERVER})

    def test_a_model_that_has_not_passed_test_server_is_refused_before_any_call(self):
        self.serve('not_ready')
        res = self.extract(self.p, self.chat(self.p))
        self.assertEqual(res.status_code, 400)
        self.assertIn('Test server', res.json()['detail'])
        self.assertEqual(self.calls, [])


class NothingSelected(_Base):
    """No AI chosen, no key of its own: refused naming an AI provider, never the env key."""

    def setUp(self):
        super().setUp()
        self.p = self.project(None)

    def test_every_utility_refuses_honestly_and_spends_nothing(self):
        conv = self.chat(self.p)
        for res in (self.extract(self.p, conv), self.consul(self.p, conv)):
            self.assertEqual(res.status_code, 400)
            self.assertEqual(res.json()['detail'], NO_AI)
        with self.assertRaisesMessage(Exception, NO_AI):
            core_chat._summarise(self.p, 'sum', 'the chat')
        self.assertNotIn('Anthropic', NO_AI)
        self.assertEqual(self.calls, [])
