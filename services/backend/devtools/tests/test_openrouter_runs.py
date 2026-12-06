"""An `openrouter/<vendor>/<model>` id runs AI Chat and a workflow agent step on the project's
(or workspace's) own OpenRouter key, where OpenRouter is switched on for that surface, and
is refused in words where it is not. OpenRouter is sent its own id (`<vendor>/<model>`), no
reasoning level, and no other vendor is sent anything.

The vendor is `llm_core/providers/tests/vendor_stub_harness.VendorStub` at loopback: the
real provider module and wire, no real vendor, no key.

    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_openrouter_runs
    infra/scripts/backend_tests.sh devtools.tests.test_openrouter_runs
"""

import os
from unittest.mock import patch

from django.test import override_settings, tag
from ninja.errors import HttpError

from agentbuilder.api_workflow import _validate_agent_models
from agentbuilder.contracts import NodeContext
from agentbuilder.run_builder import AgentExec
from agentbuilder.schemas import NodeSchema
from agentbuilder.workflow.executor import NodeFailure
from llm_core.providers.base import VendorRefused
from llm_core.providers.tests.vendor_stub_harness import ANSWER, PLAIN, VendorStub

from .. import api, utility_llm, workspace_keys  # noqa: F401
from ..api import chat_modes, core_chat
from ..factories import workspace_for
from ..models import DevToolsConversation, DevToolsHarness, DevToolsMessage, Project
from .test_chat_all_models import _Chat, frames
from .test_local_box import _Create

GATEWAY = 'openrouter/anthropic/claude-sonnet-4.5'
FREE = 'openrouter/meta-llama/llama-3.3-70b-instruct:free'
KEY = 'sk-or-mine'


def lit(providers='openrouter', surfaces='chat,agent', **extra):
    return patch.dict(
        os.environ,
        {'VARIC_HTTP_PROVIDERS': providers, 'VARIC_HTTP_SURFACES': surfaces, **extra},
    )


class _Anthropic:
    """The Anthropic client, failing the test the moment a turn reaches it."""

    def __getattr__(self, name):
        raise AssertionError(f'the turn was sent to Anthropic ({name})')


class _Project(_Chat, _Create):
    def setUp(self):
        super().setUp()
        (self.repo / 'README.md').write_text('hello from the folder\nsecond line\n')
        res = self.create(repo_path=str(self.repo), harness_id='codex', model_access='api_key')
        self.project = Project.objects.get(pk=res.json()['id'])
        for p in (
            # A key in the server's environment is the server's, never a project's.
            patch.dict(os.environ, {'OPENROUTER_API_KEY': 'sk-or-SERVER', 'OPENAI_API_KEY': ''}),
            patch('devtools.api._resolve_anthropic_key', return_value='sk-ant-held'),
            patch('llm_core.vendor_http.anthropic_client', lambda *_a, **_k: _Anthropic()),
        ):
            p.start()
            self.addCleanup(p.stop)

    def refused(self, model, **body):
        res = self.send(self.project, model, **body)
        self.assertEqual(res.status_code, 400, getattr(res, 'content', b'')[:300])
        self.assertFalse(DevToolsConversation.objects.exists())
        self.assertFalse(DevToolsMessage.objects.exists())
        return res.json()['detail']


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class ChatOnOpenRouter(_Project):
    def test_it_answers_on_the_projects_openrouter_key_and_reads_the_folder(self):
        self.keys(self.project, openrouter=KEY, openai='sk-oai-other')
        with VendorStub() as stub, lit(VARIC_OPENROUTER_BASE_URL=stub.url):
            answer, done = self.turn(self.project, GATEWAY)
        self.assertEqual(answer, ANSWER + 'hello from the folder')
        self.assertEqual(
            [(s['wire'], s['key'], s['model'], s['effort']) for s in stub.seen],
            [('chat-completions', KEY, 'anthropic/claude-sonnet-4.5', None)] * 2,
        )
        self.assertLessEqual({'read_file', 'grep_code'}, set(stub.seen[0]['tools']))
        self.assertEqual(done['model_used'], GATEWAY)

    def test_a_free_model_is_sent_under_openrouters_own_name(self):
        self.keys(self.project, openrouter=KEY)
        with VendorStub() as stub, lit(VARIC_OPENROUTER_BASE_URL=stub.url):
            self.turn(self.project, FREE)
        self.assertEqual(
            {s['model'] for s in stub.seen}, {'meta-llama/llama-3.3-70b-instruct:free'}
        )

    def test_its_tokens_are_every_round_and_its_cost_is_not_priced(self):
        self.keys(self.project, openrouter=KEY)
        with VendorStub() as stub, lit(VARIC_OPENROUTER_BASE_URL=stub.url):
            _, done = self.turn(self.project, GATEWAY)
        self.assertEqual((done['tokens_input'], done['tokens_output']), (22, 14))
        self.assertIsNone(done['cost_usd'])
        row = DevToolsMessage.objects.get(pk=done['message_id'])
        self.assertEqual((row.model_used, row.tokens_input, row.tokens_output), (GATEWAY, 22, 14))
        self.assertIsNone(row.cost_usd)

    def test_a_chat_with_no_priced_turn_totals_to_no_cost_and_a_priced_one_to_its_sum(self):
        self.keys(self.project, openrouter=KEY)
        with VendorStub() as stub, lit(VARIC_OPENROUTER_BASE_URL=stub.url):
            _, done = self.turn(self.project, GATEWAY)
        url = f'/api/devtools/conversations/{done["conversation_id"]}/messages/'
        body = self.client.get(url, {'project_id': self.project.id}).json()
        self.assertEqual(body['total_tokens_used'], 36)
        self.assertIsNone(body['total_cost_usd'])  # never a $0.00 nobody was charged
        self.assertEqual([m['cost_usd'] for m in body['messages']], [None, None])
        DevToolsMessage.objects.filter(pk=done['message_id']).update(cost_usd='0.25')
        body = self.client.get(url, {'project_id': self.project.id}).json()
        self.assertEqual(body['total_cost_usd'], 0.25)

    def test_an_id_openrouter_does_not_know_is_said_in_its_words_and_logged_as_a_warning(self):
        words = 'acme-labs/brand-new-1 is not a valid model ID'
        refuse = (400, {'error': {'message': words, 'code': 400}})
        self.keys(self.project, openrouter=KEY)
        with (
            VendorStub(refuse=refuse) as stub,
            lit(VARIC_OPENROUTER_BASE_URL=stub.url),
            self.assertLogs('varic.devtools', 'WARNING') as logged,
        ):
            got = frames(self.send(self.project, 'openrouter/acme-labs/brand-new-1'))
        self.assertEqual(
            got[-1]['error'],
            f'OpenRouter refused this request (400). In OpenRouter’s words: “{words}”',
        )
        mine = [r for r in logged.records if 'Chat' in r.getMessage()]
        self.assertEqual([(r.levelname, r.exc_info) for r in mine], [('WARNING', None)])

    def test_a_fault_on_openrouters_side_is_still_logged_as_an_error(self):
        self.keys(self.project, openrouter=KEY)
        with (
            VendorStub(refuse=(502, {})) as stub,
            lit(VARIC_OPENROUTER_BASE_URL=stub.url),
            self.assertLogs('varic.devtools', 'ERROR') as logged,
        ):
            got = frames(self.send(self.project, GATEWAY))
        self.assertIn('OpenRouter answered 502', got[-1]['error'])
        self.assertTrue(any(r.exc_info for r in logged.records))

    def test_the_summary_of_such_a_chat_runs_on_the_same_model(self):
        self.keys(self.project, openrouter=KEY)
        self.assertEqual(utility_llm.model_at(self.project, 'cheap', GATEWAY), GATEWAY)
        with VendorStub() as stub, lit(VARIC_OPENROUTER_BASE_URL=stub.url):
            said = core_chat._summarise(self.project, 'Summarise.', 'a long chat', GATEWAY)
        self.assertEqual(said, PLAIN)
        self.assertEqual(
            [(s['key'], s['model']) for s in stub.seen], [(KEY, 'anthropic/claude-sonnet-4.5')]
        )

    def test_with_no_openrouter_key_it_is_refused_by_name_and_no_other_key_is_spent(self):
        self.keys(self.project, openai='sk-oai-other', google='g-other')
        with VendorStub() as stub, lit('openrouter,openai,google', VARIC_OPENROUTER_BASE_URL=stub.url,
                                       VARIC_OPENAI_BASE_URL=stub.url):  # fmt: skip
            detail = self.refused(GATEWAY)
        self.assertEqual(
            detail,
            'No OpenRouter API key set for this project. Add one in Settings → AI providers.',
        )
        self.assertEqual(stub.seen, [])

    def test_a_reasoning_level_on_the_send_is_refused_not_dropped(self):
        self.keys(self.project, openrouter=KEY)
        with VendorStub() as stub, lit(VARIC_OPENROUTER_BASE_URL=stub.url):
            detail = self.refused(GATEWAY, effort='high')
        self.assertIn('has no thinking levels', detail)
        self.assertEqual(stub.seen, [])

    def test_where_openrouter_is_not_switched_on_for_chat_it_is_refused_in_words(self):
        self.keys(self.project, openrouter=KEY)
        for flags in (('', ''), ('openai,google,endpoint', 'chat,agent'), ('openrouter', 'agent')):
            with self.subTest(flags=flags), VendorStub() as stub:
                with lit(*flags, VARIC_OPENROUTER_BASE_URL=stub.url):
                    detail = self.refused(GATEWAY)
                self.assertIn("OpenRouter, which chat can't reach yet", detail)
                self.assertEqual(stub.seen, [])

    def test_the_picker_is_told_whether_chat_serves_openrouter(self):
        def roster():
            res = self.client.get(f'/api/devtools/harnesses/?project_id={self.project.id}')
            return res.json()['chat_runtimes'], res.json()['chat_effort_runtimes']

        with lit('openai,google,endpoint,openrouter', 'chat'):
            runtimes, dials = roster()
        self.assertEqual(runtimes, ['claude', 'codex', 'endpoint', 'openrouter', 'pi'])
        self.assertNotIn('openrouter', dials)  # no reasoning dial: none is sent
        # Gemini runs on the same runtime (`pi`) and must not answer for the gateway.
        for flags in (('openai,google,endpoint', 'chat'), ('openrouter,google', 'agent')):
            with lit(*flags):
                self.assertNotIn('openrouter', roster()[0])

    def test_a_project_whose_ai_is_on_openrouter_chats_on_it_by_default(self):
        # A harness stored with the id: the default is the model it names, never a tier.
        self.project.harness = DevToolsHarness.objects.create(
            id='zz-gateway', name='Gateway', owner=self.project.owner, worker_model=GATEWAY,
            review_model=GATEWAY, agent_models={},
        )  # fmt: skip
        self.project.save(update_fields=['harness'])
        with VendorStub() as stub, lit(VARIC_OPENROUTER_BASE_URL=stub.url):
            self.assertEqual(chat_modes.chat_default_model(self.project), '')  # no key yet
            self.assertIn('No OpenRouter API key set', self.refused(''))
            self.keys(self.project, openrouter=KEY)
            self.project = Project.objects.get(pk=self.project.pk)
            self.assertEqual(chat_modes.chat_default_model(self.project), GATEWAY)
            _, done = self.turn(self.project, '')
        self.assertEqual(done['model_used'], GATEWAY)
        self.assertEqual({s['model'] for s in stub.seen}, {'anthropic/claude-sonnet-4.5'})


@tag('desktop')
class WorkspaceChatOnOpenRouter(_Create):
    def setUp(self):
        super().setUp()
        from django.contrib.auth.models import User

        self.user = User.objects.get(username='me')
        self.ws = workspace_for(self.user)
        env = patch.dict(
            os.environ, {'ANTHROPIC_API_KEY': '', 'OPENROUTER_API_KEY': 'sk-or-SERVER'}
        )
        env.start()
        self.addCleanup(env.stop)

    def send(self):
        return self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/chat/stream/',
            {'message': 'hello', 'model': GATEWAY},
            content_type='application/json',
        )

    def test_it_answers_on_the_workspaces_openrouter_key(self):
        with patch.object(workspace_keys.vendor_keys, 'check', return_value={'ok': True}):
            workspace_keys.save(self.user, self.ws, 'openrouter', KEY)
        with VendorStub() as stub, lit(VARIC_OPENROUTER_BASE_URL=stub.url):
            res = self.send()
            self.assertEqual(res.status_code, 200, getattr(res, 'content', b'')[:300])
            got = frames(res)
        self.assertIn('done', got[-1], got)
        self.assertEqual(
            {(s['key'], s['model']) for s in stub.seen}, {(KEY, 'anthropic/claude-sonnet-4.5')}
        )

    def test_with_no_key_the_workspace_is_refused_by_name(self):
        with VendorStub() as stub, lit(VARIC_OPENROUTER_BASE_URL=stub.url):
            res = self.send()
        self.assertEqual(res.status_code, 400, getattr(res, 'content', b'')[:300])
        self.assertIn('No OpenRouter API key set for this workspace', res.json()['detail'])
        self.assertEqual(stub.seen, [])
        self.assertFalse(DevToolsConversation.objects.exists())


class _Connector:
    def read_source(self, _kind, _args):
        return 'FILE BODY'


def _step(**config):
    config.setdefault('model', GATEWAY)
    return NodeContext(node_id='agent', node_type='agent', config=config, inputs=config)


def _node(model):
    return NodeSchema(id='a', type='agent', position={'x': 0, 'y': 0},
                      config={'label': 'Review', 'cfg': {'model': model}})  # fmt: skip


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class AWorkflowAgentStepOnOpenRouter(_Project):
    def test_a_step_naming_it_is_saved_where_openrouter_is_switched_on_for_steps(self):
        with lit():
            _validate_agent_models([_node(GATEWAY), _node(FREE)])
        for flags in (('', ''), ('openai,google,endpoint', 'agent'), ('openrouter', 'chat')):
            with self.subTest(flags=flags), lit(*flags):
                with self.assertRaises(HttpError) as refused:
                    _validate_agent_models([_node(GATEWAY)])
                self.assertIn(
                    "OpenRouter, which agent steps can't reach yet", str(refused.exception)
                )

    def test_the_steps_picker_is_told_whether_steps_serve_openrouter(self):
        def roster():
            res = self.client.get(f'/api/devtools/harnesses/?project_id={self.project.id}')
            return res.json()['agent_runtimes']

        with lit('openrouter', 'agent'):
            self.assertEqual(roster(), ['claude', 'codex', 'endpoint', 'openrouter', 'pi'])
        # Every vendor's own models run in a step whatever is switched on; the gateway only
        # where the save gate admits its id. Chat's switch is not the step's.
        for flags in (('', ''), ('openrouter', 'chat'), ('openai,google,endpoint', 'chat,agent')):
            with lit(*flags):
                self.assertEqual(roster(), ['claude', 'codex', 'endpoint', 'pi'], flags)

    def test_a_malformed_id_is_not_openrouters_and_is_not_let_through_as_one(self):
        with lit():
            for bad in ('openrouter/novendor', 'openrouter//x', 'openrouter/a/b c'):
                with self.assertRaises(VendorRefused, msg=bad) as refused:
                    utility_llm.route(self.project, bad, 'agent')
                self.assertIn('is not a model Varic knows', str(refused.exception))

    def test_the_step_is_routed_to_openrouter_on_its_own_id(self):
        with lit():
            self.assertEqual(
                utility_llm.route(self.project, GATEWAY, 'agent'), ('openrouter', GATEWAY)
            )
        with lit('openrouter', 'chat'), self.assertRaises(VendorRefused) as refused:
            utility_llm.route(self.project, GATEWAY, 'agent')
        self.assertIn("OpenRouter, which agent calls can't reach yet", str(refused.exception))

    def test_a_step_with_tools_calls_them_and_answers_on_the_projects_key(self):
        self.keys(self.project, openrouter=KEY, openai='sk-oai-other')
        self.project = Project.objects.get(pk=self.project.pk)
        with VendorStub(read='a.py') as stub, lit(VARIC_OPENROUTER_BASE_URL=stub.url):
            out = AgentExec(self.project, github=lambda cid=None: _Connector()).run(
                _step(input='review this', tools=['read_file'], connection='c-1', repo='o/r')
            )
        self.assertEqual(out, {'output': ANSWER + 'FILE BODY', 'agent': True})
        self.assertEqual(
            [(s['key'], s['model'], s['tools'], s['effort']) for s in stub.seen],
            [(KEY, 'anthropic/claude-sonnet-4.5', ['read_file'], None)] * 2,
        )

    def test_a_step_with_no_tools_is_one_completion(self):
        self.keys(self.project, openrouter=KEY)
        self.project = Project.objects.get(pk=self.project.pk)
        with VendorStub() as stub, lit(VARIC_OPENROUTER_BASE_URL=stub.url):
            out = AgentExec(self.project).run(_step(input='summarize', instructions='be brief'))
        self.assertEqual(out, {'output': PLAIN, 'agent': True})
        self.assertEqual(
            [(s['key'], s['model'], s['effort']) for s in stub.seen],
            [(KEY, 'anthropic/claude-sonnet-4.5', None)],
        )

    def test_a_step_with_no_openrouter_key_fails_by_name_and_spends_no_other_key(self):
        self.keys(self.project, openai='sk-oai-other')
        self.project = Project.objects.get(pk=self.project.pk)
        with VendorStub() as stub, lit('openrouter,openai', VARIC_OPENROUTER_BASE_URL=stub.url,
                                       VARIC_OPENAI_BASE_URL=stub.url):  # fmt: skip
            with self.assertRaises(NodeFailure) as failed:
                AgentExec(self.project).run(_step(input='summarize'))
        self.assertIn('no OpenRouter credential connected', str(failed.exception))
        self.assertEqual(stub.seen, [])
