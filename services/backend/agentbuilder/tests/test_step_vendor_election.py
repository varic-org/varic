"""A workflow step runs on the AI the project selected, at the tier the step needs (slice 4/5).

Classify, a free-form agent step with no model, a seeded step naming `tier:mid`, a PR review
and NL→SQL all land on the project default's vendor — OpenAI on an OpenAI project, the
user's own server on a My model project — and a project with nothing to run on FAILS the
step with the sentence instead of routing on options[0] or spending a key from the
environment.

Run: infra/scripts/backend_tests.sh agentbuilder.tests.test_step_vendor_election
"""

import os
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase

from devtools.factories import builtin_harness, mkproject
from devtools.models import DevToolsHarness, ProjectCredential
from devtools.utility_llm import NO_AI
from llm_core import vendor_complete
from llm_core.providers.base import CompletionResult

from ..contracts import NodeContext
from ..model_access import NO_CREDENTIAL, for_call
from ..nl_query import generate_sql
from ..review_claude import reviewer_for
from ..run_builder import AgentExec, ClassifyExec, _resolve_agent_model
from ..workflow.executor import NodeFailure

_ENV = {
    'VARIC_HTTP_PROVIDERS': 'openai,google,endpoint',
    'VARIC_HTTP_SURFACES': 'extract,classify,chat,agent,consul',
    'ANTHROPIC_API_KEY': 'sk-ant-api03-OPERATOR-key-in-this-process',
}
_REVIEW = '{"summary": "one issue", "findings": []}'


def _ctx(node_type, **config):
    return NodeContext(node_id='n', node_type=node_type, config=config, inputs=config)


class _Base(TestCase):
    reply = 'ask'

    def setUp(self):
        env = patch.dict(os.environ, _ENV)
        env.start()
        self.addCleanup(env.stop)
        self.calls, self.sent = [], []
        fake = patch.object(vendor_complete, 'complete', side_effect=self._answer)
        fake.start()
        self.addCleanup(fake.stop)
        self.user = User.objects.create_user('u', 'u@t.com', 'pw')

    def _answer(self, provider, model, api_key, prompt, **kw):
        self.calls.append((provider, model, kw.get('base_url')))
        self.sent.append(kw)
        return CompletionResult(self.reply, model, 10, 5)

    def project(self, harness, openai=''):
        project = mkproject(owner=self.user, name='P', execution_mode='cloud', harness=harness)
        if openai:
            cred, _ = ProjectCredential.objects.get_or_create(project=project)
            cred.extra_provider_keys = {'openai': openai}
            cred.save()
        return project


class AnOpenAIProject(_Base):
    def setUp(self):
        super().setUp()
        self.p = self.project(builtin_harness('codex'), openai='sk-project-openai')

    def test_classify_labels_on_openai_at_its_cheap_tier(self):
        out = ClassifyExec(self.p).run(_ctx('llm', options=['build', 'ask'], input='a question'))
        self.assertEqual(out['outcome'], 'ask')
        self.assertEqual(self.calls, [('openai', 'gpt-5.6-luna', None)])
        # A reasoning model at its default effort thinks away the 16 tokens and labels nothing.
        self.assertEqual((self.sent[0]['effort'], self.sent[0]['max_tokens']), ('none', 16))

    def test_an_agent_step_with_no_model_runs_the_project_default(self):
        self.reply = 'done'
        out = AgentExec(self.p).run(_ctx('agent', instructions='answer', input='a question'))
        self.assertEqual(out['output'], 'done')
        self.assertEqual(self.calls, [('openai', 'gpt-5.6-luna', None)])

    def test_a_seeded_step_naming_a_tier_runs_that_tier_of_the_project_default(self):
        self.assertEqual(_resolve_agent_model('tier:mid', project=self.p), 'gpt-5.6-terra')
        self.assertEqual(_resolve_agent_model('', reviewing=True, project=self.p), 'gpt-5.6-sol')

    def test_a_pr_review_runs_on_openai_at_its_best_tier(self):
        self.reply = _REVIEW
        result = reviewer_for(self.p).review('diff --git a/x b/x\n+bad\n', 'look')
        self.assertEqual(result.summary, 'one issue')
        self.assertEqual(self.calls, [('openai', 'gpt-5.6-sol', None)])

    def test_nl_to_sql_runs_on_openai(self):
        self.reply = 'SELECT 1'
        call, model = for_call(self.p, '', 'extract')
        self.assertEqual(generate_sql(call, model, 'one', 'schema'), 'SELECT 1')
        self.assertEqual(self.calls, [('openai', 'gpt-5.6-luna', None)])


class OnItsOwnServer(_Base):
    def setUp(self):
        super().setUp()
        own = 'endpoint/qwen3:8b'
        harness = DevToolsHarness.objects.create(
            id='mine', name='My model', owner=self.user, worker_model=own, review_model=own
        )
        self.p = self.project(harness)
        cred, _ = ProjectCredential.objects.get_or_create(project=self.p)
        cred.endpoint = {
            'base_url': 'https://gpu-01.acme.example', 'auth_token': '', 'models': ['qwen3:8b'],
            'checks': {'v': 2, 'models': {'qwen3:8b': {'verdict': 'ready'}}},
        }  # fmt: skip
        cred.save()
        dns = patch(
            'credentials_core.urlguard.socket.getaddrinfo',
            return_value=[(2, 1, 6, '', ('93.184.216.34', 443))],
        )
        dns.start()
        self.addCleanup(dns.stop)

    def test_classify_and_the_review_dial_the_server_model(self):
        ClassifyExec(self.p).run(_ctx('llm', options=['build', 'ask'], input='q'))
        self.reply = _REVIEW
        reviewer_for(self.p).review('diff --git a/x b/x\n+bad\n', 'look')
        self.assertEqual(
            {c[:2] for c in self.calls}, {('endpoint', 'endpoint/qwen3:8b')}, self.calls
        )
        self.assertEqual({c[2] for c in self.calls}, {'https://gpu-01.acme.example'})


class NothingToRunOn(_Base):
    def test_no_ai_fails_classify_by_name_instead_of_picking_the_first_option(self):
        p = self.project(None)
        with self.assertRaises(NodeFailure) as raised:
            ClassifyExec(p).run(_ctx('llm', options=['build', 'ask'], input='q'))
        self.assertEqual(str(raised.exception), NO_AI)
        self.assertEqual(self.calls, [])

    def test_claude_chosen_with_no_key_fails_loud_and_the_env_key_never_pays(self):
        p = self.project(builtin_harness('claude'))
        for run in (
            lambda: ClassifyExec(p).run(_ctx('llm', options=['build', 'ask'], input='q')),
            lambda: AgentExec(p).run(_ctx('agent', instructions='x', input='q')),
        ):
            with self.assertRaises(NodeFailure) as raised:
                run()
            self.assertIn(NO_CREDENTIAL, str(raised.exception))
        self.assertEqual(self.calls, [])
