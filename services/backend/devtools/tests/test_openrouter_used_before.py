"""A model on OpenRouter joins its workspace's "Used before" when work on it SUCCEEDS -- an AI
Chat turn, a workflow agent step, an agent's turn -- under OpenRouter's own id and, where a
person sent it, their name. A turn that failed, was refused or was stopped adds nothing, and
neither does a model of a provider whose models the catalog lists.

    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_openrouter_used_before
    infra/scripts/backend_tests.sh devtools.tests.test_openrouter_used_before
"""

from unittest.mock import patch

from django.test import override_settings, tag

from agentbuilder.run_builder import AgentExec
from agentbuilder.workflow.executor import NodeFailure
from llm_core.providers.tests.vendor_stub_harness import VendorStub

from .. import chat_detach, chat_vendor_rounds, workspace_keys
from ..models import Agent, Project, WorkspaceModelUse
from . import test_openrouter_runs as runs
from .test_chat_all_models import GPT, frames
from .test_cloud_agents import AgentCase, _bearer
from .test_openrouter_runs import FREE, GATEWAY, KEY, _Project, _step, lit

OWN = GATEWAY.removeprefix('openrouter/')
DEAD = 'http://127.0.0.1:9'  # nothing listens: the vendor call fails


def uses():
    return [
        (u.workspace_id, u.provider, u.model, u.last_used_by_id)
        for u in WorkspaceModelUse.objects.order_by('id')
    ]


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class AChatTurn(_Project):
    def test_one_that_answered_is_remembered_for_its_workspace_and_sender(self):
        self.keys(self.project, openrouter=KEY)
        with VendorStub() as stub, lit(VARIC_OPENROUTER_BASE_URL=stub.url):
            self.turn(self.project, GATEWAY)
            self.turn(self.project, GATEWAY)
            self.turn(self.project, FREE)
        me = self.project.owner_id
        self.assertEqual(
            uses(),
            [
                (self.project.workspace_id, 'openrouter', OWN, me),
                (self.project.workspace_id, 'openrouter', FREE.removeprefix('openrouter/'), me),
            ],
        )

    def test_one_that_failed_is_not(self):
        self.keys(self.project, openrouter=KEY)
        with lit(VARIC_OPENROUTER_BASE_URL=DEAD):
            got = frames(self.send(self.project, GATEWAY))
        self.assertIn('error', got[-1], got)
        self.assertEqual(uses(), [])

    def test_one_that_was_refused_is_not(self):
        with VendorStub() as stub, lit(VARIC_OPENROUTER_BASE_URL=stub.url):
            self.refused(GATEWAY)  # no key
        self.assertEqual(uses(), [])

    def test_one_that_was_stopped_is_not(self):
        def stopped(*_a, **_k):
            raise chat_detach.Stopped
            yield

        self.keys(self.project, openrouter=KEY)
        with (
            VendorStub() as stub,
            lit(VARIC_OPENROUTER_BASE_URL=stub.url),
            patch.object(chat_vendor_rounds, 'run_rounds', stopped),
            self.assertRaises(chat_detach.Stopped),
        ):
            frames(self.send(self.project, GATEWAY))
        self.assertEqual(uses(), [])

    def test_a_model_the_catalog_lists_is_not(self):
        self.keys(self.project, openai='sk-oai-mine')
        with VendorStub() as stub, lit('openai', VARIC_OPENAI_BASE_URL=stub.url):
            self.turn(self.project, GPT)
        self.assertEqual(uses(), [])


@tag('desktop')
class AWorkspaceChatTurn(runs.WorkspaceChatOnOpenRouter):
    def test_one_that_answered_is_remembered_for_that_workspace(self):
        with patch.object(workspace_keys.vendor_keys, 'check', return_value={'ok': True}):
            workspace_keys.save(self.user, self.ws, 'openrouter', KEY)
        with VendorStub() as stub, lit(VARIC_OPENROUTER_BASE_URL=stub.url):
            self.assertIn('done', frames(self.send())[-1])
        self.assertEqual(uses(), [(self.ws.id, 'openrouter', OWN, self.user.id)])


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class AWorkflowAgentStep(_Project):
    def run_step(self, **config):
        self.project = Project.objects.get(pk=self.project.pk)
        return AgentExec(self.project).run(_step(input='summarize', **config))

    def test_one_that_answered_is_remembered_with_nobodys_name(self):
        self.keys(self.project, openrouter=KEY)
        with VendorStub() as stub, lit(VARIC_OPENROUTER_BASE_URL=stub.url):
            self.run_step()
        self.assertEqual(uses(), [(self.project.workspace_id, 'openrouter', OWN, None)])

    def test_one_that_was_refused_or_failed_is_not(self):
        with VendorStub() as stub, lit(VARIC_OPENROUTER_BASE_URL=stub.url):
            with self.assertRaises(NodeFailure):
                self.run_step()  # no key
        self.keys(self.project, openrouter=KEY)
        with lit(VARIC_OPENROUTER_BASE_URL=DEAD):
            try:
                self.run_step()
            except NodeFailure:
                pass
        self.assertEqual(uses(), [])

    def test_a_model_the_catalog_lists_is_not(self):
        self.keys(self.project, openai='sk-oai-mine')
        with VendorStub() as stub, lit('openai', VARIC_OPENAI_BASE_URL=stub.url):
            self.run_step(model=GPT)
        self.assertEqual(uses(), [])


@tag('desktop')
class AnAgentsTurn(AgentCase):
    """`AgentCase`'s agent is on OpenRouter, model `acme/m:free`."""

    def a_turn(self, **turn):
        self.post(f'/api/agents/{self.agent["id"]}/turns/', {'prompt': 'hi', **turn})
        work = self.claim()
        self.client.get(f'/api/devtools/host/work/{work}/agent/', **_bearer(self.box))
        return work

    def test_one_that_ended_done_is_remembered_for_the_person_who_sent_it(self):
        self.finish(self.a_turn())
        ws = Agent.objects.get(pk=self.agent['id']).workspace_id
        self.assertEqual(uses(), [(ws, 'openrouter', 'acme/m:free', self.user.id)])

    def test_the_model_the_chat_picked_for_itself_is_the_one_remembered(self):
        self.finish(self.a_turn(settings={'model': 'acme/other'}))
        self.assertEqual([u[2] for u in uses()], ['acme/other'])

    def test_one_that_failed_or_was_stopped_is_not(self):
        self.finish(self.a_turn(), status='failed', error='boom')
        work = self.a_turn()
        body = {'ok': False, 'error': 'box died', 'detail': {}}
        self.post(f'/api/devtools/host/work/{work}/result/', body, **_bearer(self.box))
        self.finish(self.a_turn(), status='cancelled')
        self.assertEqual(uses(), [])

    def test_an_agent_on_another_provider_is_not(self):
        Agent.objects.filter(pk=self.agent['id']).update(
            provider='google', model='gemini-3.6-flash'
        )
        cred = self.project.credential
        cred.extra_provider_keys = {'google': 'AIza-held-key-0123456789'}
        cred.save()
        self.finish(self.a_turn())
        self.assertEqual(uses(), [])
