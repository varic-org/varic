"""An agent on a box reaches its model through Varic's relay on a job token (R435): the box never
holds the project's key, its server's address or a sign-in. A Claude or ChatGPT sign-in runs
agents on this computer only, and a box is refused with a sentence. `VARIC_BOX_LLM_PROXY=0` is
the kill switch that hands the key over again.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_box_login
"""

import json
import socket
from unittest import mock

from django.test import override_settings

from devtools import agents_chatgpt, llm_tokens
from devtools.agents_login import SIGN_IN_HERE_ONLY
from devtools.models import Agent, JobLlmToken, Project, ProjectCredential

from .test_agents_chatgpt import auth_json
from .test_cloud_agents import AgentCase, _bearer


# PERSONAL_LOGINS_STORE: a sign-in held anyway (only this computer keeps one) is still refused.
@override_settings(PUBLIC_APP_URL='https://varic.test', PERSONAL_LOGINS_STORE=True)
class AgentOnABoxTests(AgentCase):
    def uses(self, provider, model):
        Agent.objects.filter(pk=self.agent['id']).update(provider=provider, model=model)

    def spec(self):
        self.turn()
        work_id = self.claim()
        res = self.client.get(f'/api/devtools/host/work/{work_id}/agent/', **_bearer(self.box))
        return work_id, res

    def test_the_box_gets_a_job_token_and_the_relay_never_the_key(self):
        work_id, res = self.spec()
        login = res.json()['login']
        self.assertNotIn('sk-or-test', res.content.decode())
        self.assertEqual(
            login['llm_base_urls'], {'openrouter': 'https://varic.test/llm/openrouter/v1'}
        )
        token = JobLlmToken.objects.get()
        self.assertEqual((token.host_work_id, token.vendors), (work_id, ['openrouter']))
        self.finish(work_id)
        self.assertIsNone(llm_tokens.resolve(login['llm_token']))

    def test_pi_on_the_users_server_gets_the_relay_and_a_token_never_the_server(self):
        cred = ProjectCredential.objects.get(project=self.project)
        cred.endpoint = {'base_url': 'https://gpu.acme.example', 'auth_token': 'zz-server-key',
                         'compat': {'wire': 'messages'},
                         'checks': {'v': 2, 'models': {'qwen3:8b': {'verdict': 'ready'}}}}  # fmt: skip
        cred.save()
        self.uses('endpoint', 'qwen3:8b')
        with mock.patch.object(
            socket, 'getaddrinfo', return_value=[(2, 1, 6, '', ('93.184.216.34', 443))]
        ):
            _, res = self.spec()
        login = res.json()['login']
        self.assertNotIn('zz-server-key', res.content.decode())
        self.assertNotIn('gpu.acme.example', res.content.decode())
        self.assertEqual(login['llm_base_urls'], {'endpoint': 'https://varic.test/llm/endpoint'})
        self.assertEqual(login['wire'], 'messages')

    def test_a_model_on_the_users_server_gets_an_effort_only_when_it_was_seen_to_think(self):
        cred = ProjectCredential.objects.get(project=self.project)
        models = {'qwen3:8b': {'thinks': True}, 'llama3:8b': {}}
        cred.endpoint = {'base_url': 'https://gpu.acme.example', 'compat': {'models': models},
                         'checks': {'v': 2, 'models': {m: {'verdict': 'ready'} for m in models}}}  # fmt: skip
        cred.save()
        Agent.objects.filter(pk=self.agent['id']).update(effort='medium')
        sent = {}
        for model in models:
            self.uses('endpoint', model)
            with mock.patch.object(
                socket, 'getaddrinfo', return_value=[(2, 1, 6, '', ('93.184.216.34', 443))]
            ):
                work_id, res = self.spec()
            sent[model] = res.json()['agent']['effort']
            self.finish(work_id)
        self.assertEqual(sent, {'qwen3:8b': 'medium', 'llama3:8b': ''})

    def test_a_chatgpt_sign_in_is_refused_on_a_box_with_a_sentence(self):
        agents_chatgpt.save(self.project, auth_json(9_999_999_999))
        self.uses('openai', 'gpt-5.5')
        r = self.post(f'/api/agents/{self.agent["id"]}/turns/', {'prompt': 'hi'})
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(r.json()['detail'], SIGN_IN_HERE_ONLY.format(name='ChatGPT'))
        self.assertFalse(JobLlmToken.objects.exists())

    def test_a_renewed_sign_in_posted_back_by_a_box_is_never_stored(self):
        agents_chatgpt.save(self.project, auth_json(9_999_999_999, refresh='mine'))
        work_id, _ = self.spec()
        self.finish(work_id, codex_auth=auth_json(9_999_999_999, refresh='from-the-box'))
        fresh = Project.objects.get(pk=self.project.pk)  # not the cached credential row
        self.assertEqual(
            json.loads(agents_chatgpt.stored(fresh))['tokens']['refresh_token'], 'mine'
        )

    @override_settings(VARIC_BOX_LLM_PROXY=False)
    def test_the_kill_switch_hands_the_box_the_key(self):
        _, res = self.spec()
        self.assertEqual(res.json()['login'], {'provider': 'openrouter', 'key': 'sk-or-test'})
