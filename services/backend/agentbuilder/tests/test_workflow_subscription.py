"""Workflow steps on the Claude subscription, for a project on this computer.

Classify, review, a tool-free agent step and Smart query run through the Claude CLI
(`devtools.subscription_llm.complete`) when the project has no API key and is set to its
subscription; a step with tools is refused by name; a project with a key, a hosted twin and
a cloud project keep the answers they had. The CLI is replaced at the one seam
(`ClaudeSession`), as in `devtools/tests/test_subscription_llm.py`.

    infra/scripts/backend_tests_sqlite.sh agentbuilder.tests.test_workflow_subscription
"""

import json
import os
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.db import connection
from django.test import tag

from devtools import subscription_llm
from devtools.credresolve import write_secret
from devtools.factories import mkproject
from devtools.tests.test_subscription_llm import KEY, OAUTH, FakeSession, _OnTheSubscription
from llm_core.providers.vendor_complete import VendorRefused

from .. import metrics, model_access
from ..contracts import NodeContext
from ..llm import _parse_item_labels
from ..model_access import ModelCall
from ..models import Skill, WorkflowDefinition, WorkflowRun
from ..review_prompt import _SYSTEM
from ..run_builder import AgentExec, ClassifyExec, run_definition
from ..workflow.executor import NodeFailure

HAIKU = 'claude-haiku-4-5-20251001'
_DIFF = '--- a/v.py\n+++ b/v.py\n@@ -1,2 +1,3 @@\n a\n b\n+c\n'
#: What a CLI turn really says: a sentence first, then the JSON in a fence.
_REVIEW = (
    'Here is the review.\n\n```json\n'
    '{"summary": "one real bug", "findings": [{"body": "IDOR", "path": "v.py", "line": 3}]}'
    '\n```\n'
)


def _model(session):
    """The stub model: a label for a classifier, the review for a diff, text otherwise."""
    if 'Reply with one label only' in session.prompt:
        return '`question`'
    if '### FILE: v.py' in session.prompt:
        return _REVIEW
    if 'ITEMS:' in session.prompt:
        return '```json\n{"items": [{"index": 0, "label": "fix", "reason": "a bug"}]}\n```'
    return 'the step ran'


def _ctx(node_type='llm', **config):
    return NodeContext(node_id='step', node_type=node_type, config=config, inputs=config)


def _events(ctx, kind):
    return [e for e in ctx.trace if e.get('kind') == kind]


@tag('desktop')
class _Steps(_OnTheSubscription):
    def setUp(self):
        super().setUp()
        FakeSession.script = staticmethod(_model)
        self.lens = Skill.objects.create(
            project=self.project,
            owner=self.project.owner,
            name='Lens',
            body='review it',
            returns=['findings[]', 'file', 'line:number', 'severity:critical|warning|info'],
        )

    def run_step(self, executor, ctx):
        with metrics.capturing(ctx):
            return executor.run(ctx)


class StepsThatMove(_Steps):
    def test_classify_runs_on_the_cli_tool_free_with_tokens_and_no_price(self):
        ctx = _ctx(options=['clarify', 'question'], input='what does this do?')
        out = self.run_step(ClassifyExec(self.project), ctx)
        self.assertEqual(out, {'outcome': 'question', 'branch': 'question'})
        (session,) = FakeSession.made
        self.assertIsNone(session.kwargs['sources'])
        self.assertEqual(session.kwargs['tools'], [])
        self.assertEqual(session.kwargs['model'], HAIKU)
        self.assertEqual(str(session.kwargs['oauth_token']), OAUTH)
        # The prompts are the vendor path's own words, as plain text.
        self.assertIsInstance(session.kwargs['system'], str)
        self.assertIn('Reply with EXACTLY ONE of these labels', session.kwargs['system'])
        self.assertIn('----- BEGIN UNTRUSTED DATA -----', session.prompt)
        (event,) = _events(ctx, 'metrics')
        self.assertEqual((event['input_tokens'], event['output_tokens']), (120, 30))
        self.assertIsNone(event['cost_usd'])
        self.assertEqual(subscription_llm._slots._value, subscription_llm.LIMIT)

    def test_per_item_classify_reads_a_fenced_reply(self):
        ctx = _ctx(options=['skip', 'fix'], items=[{'body': 'null deref'}])
        out = self.run_step(ClassifyExec(self.project), ctx)
        self.assertEqual((out['labels'], out['reasons']), (['fix'], ['a bug']))

    def test_per_item_classify_fails_on_a_preamble_as_it_does_on_every_vendor(self):
        with self.assertRaises(ValueError):
            _parse_item_labels('Sure. {"items": []}', 0, ['skip'])

    def test_a_review_runs_on_the_cli_and_reads_past_a_preamble_and_a_fence(self):
        ctx = _ctx(
            'agent',
            skills=json.dumps([self.lens.id]),
            input={'diff': _DIFF, 'repo': 'o/r', 'number': 7},
        )
        out = self.run_step(AgentExec(self.project), ctx)
        self.assertEqual(out['summary'], 'one real bug')
        self.assertEqual([(f['path'], f['line']) for f in out['findings']], [('v.py', 3)])
        (session,) = FakeSession.made
        # The review contract itself, and no cache marker or block structure as text.
        self.assertEqual(session.kwargs['system'], _SYSTEM)
        self.assertNotIn('cache_control', session.prompt + session.kwargs['system'])
        self.assertIsNone(session.kwargs['sources'])
        self.assertIsNone(_events(ctx, 'metrics')[0]['cost_usd'])

    def test_a_tool_free_agent_step_runs_and_says_that_images_were_left_out(self):
        ctx = _ctx(
            'agent', input='summarise this', images=[{'media_type': 'image/png', 'data': 'B64'}]
        )
        out = self.run_step(AgentExec(self.project), ctx)
        self.assertEqual((out['output'], out['agent']), ('the step ran', True))
        (session,) = FakeSession.made
        self.assertIsInstance(session.kwargs['system'], str)
        self.assertTrue(session.kwargs['system'].startswith('You are an autonomous agent step'))
        self.assertIn('INSTRUCTION:', session.prompt)
        self.assertNotIn('B64', session.prompt)
        self.assertEqual(len(_events(ctx, 'images_unavailable')), 1)

    def test_smart_query_runs_on_the_cli(self):
        from ..nl_query import generate_sql

        FakeSession.script = staticmethod(lambda s: '```sql\nSELECT 1;\n```')
        self.assertEqual(
            generate_sql(ModelCall(self.project), HAIKU, 'one', 't(a int)'), 'SELECT 1'
        )

    def test_the_hand_run_pr_review_gets_a_reviewer_on_the_subscription(self):
        from ninja.errors import HttpError

        from ..api_workflow_rows import _reviewer

        got = _reviewer(self.project).review(_DIFF, 'look')
        self.assertEqual(got.summary, 'one real bug')
        self.assertEqual(len(FakeSession.made), 1)
        twin = mkproject(owner=self.project.owner, name='Twin', execution_mode='local')
        with self.assertRaises(HttpError) as refused:
            _reviewer(twin)
        self.assertEqual(
            (refused.exception.status_code, str(refused.exception)),
            (409, f'{model_access.NO_CREDENTIAL} The review node cannot run.'),
        )

    def test_a_whole_run_classifies_and_reviews_with_no_transaction_open(self):
        held = []
        reserve = subscription_llm.reserve

        def watched(wait_s=0):
            held.append((connection.in_atomic_block, wait_s, threading.current_thread().name))
            return reserve(wait_s)

        definition = WorkflowDefinition.objects.create(
            owner=self.project.owner,
            project=self.project,
            name='route-and-review',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                {
                    'id': 'route',
                    'type': 'llm',
                    'config': {'cfg': {'options': json.dumps(['clarify', 'question'])}},
                },
                {
                    'id': 'review',
                    'type': 'agent',
                    'config': {'cfg': {'skills': json.dumps([self.lens.id])}},
                },
            ],
            edges=[
                {'source': 'start', 'target': 'route'},
                {'source': 'start', 'target': 'review'},
            ],
        )
        with patch('devtools.subscription_llm.reserve', watched):
            run = run_definition(
                definition,
                owner=self.project.owner,
                project=self.project,
                trigger_payload={'diff': _DIFF, 'repo': 'o/r', 'number': 7},
            )
        self.assertEqual(run.status, WorkflowRun.Status.DONE, run.error)
        rows = {nr.node_id: nr for nr in run.node_runs.all()}
        self.assertEqual(rows['route'].outputs['outcome'], 'question')
        self.assertEqual(rows['review'].outputs['summary'], 'one real bug')
        self.assertEqual(len(FakeSession.made), 2)
        # Both waited for a slot inside the seam, and neither held a transaction to do it.
        self.assertEqual([(atomic, wait) for atomic, wait, _ in held], [(False, 60)] * 2)
        # One after the other, on the run's own thread: not a wave.
        self.assertEqual({name for _, _, name in held}, {threading.current_thread().name})
        # A subscription run has tokens and no price: the run's total is unknown, not $0.
        self.assertIsNone(run.cost_usd)
        self.assertIsNone(rows['review'].cost_usd)


class _InFlight:
    """How many model calls were in flight at once."""

    def __init__(self):
        self.now = self.peak = 0
        self._lock = threading.Lock()

    def __call__(self, *_args, **_kwargs):
        with self._lock:
            self.now += 1
            self.peak = max(self.peak, self.now)
        time.sleep(0.3)
        with self._lock:
            self.now -= 1
        return SimpleNamespace(content=[SimpleNamespace(type='text', text='question')], usage=None)


class OneStepAtATime(_Steps):
    """Two turns is all a subscription has here. A wave of four would have its own steps
    wait a minute on each other and fail, and leave a person's chat refused meanwhile."""

    def _fan(self):
        route = {'cfg': {'options': json.dumps(['clarify', 'question'])}}
        return WorkflowDefinition.objects.create(
            owner=self.project.owner,
            project=self.project,
            name='fan',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                *({'id': f'r{i}', 'type': 'llm', 'config': route} for i in range(3)),
            ],
            edges=[{'source': 'start', 'target': f'r{i}'} for i in range(3)],
        )

    def _run(self):
        run = run_definition(
            self._fan(),
            owner=self.project.owner,
            project=self.project,
            trigger_payload={'text': 'what?'},
        )
        self.assertEqual(run.status, WorkflowRun.Status.DONE, run.error)

    def test_sibling_steps_on_a_subscription_take_one_slot_between_them(self):
        calls = _InFlight()
        FakeSession.script = staticmethod(lambda s: calls().content[0].text)
        self._run()
        self.assertEqual((len(FakeSession.made), calls.peak), (3, 1))

    def test_sibling_steps_on_an_api_key_still_run_side_by_side(self):
        write_secret(self.project, 'anthropic', KEY)
        calls = _InFlight()
        client = MagicMock()
        client.messages.create.side_effect = calls
        with patch('anthropic.Anthropic', return_value=client):
            self._run()
        self.assertEqual((client.messages.create.call_count, calls.peak), (3, 3))
        self.assertEqual(FakeSession.made, [])


class TheSlot(_Steps):
    def test_a_step_waits_for_a_slot_and_runs_when_one_frees(self):
        for _ in range(subscription_llm.LIMIT):
            subscription_llm._slots.acquire()
        timer = threading.Timer(0.3, subscription_llm._slots.release)
        timer.start()
        try:
            ctx = _ctx(options=['clarify', 'question'], input='what?')
            out = self.run_step(ClassifyExec(self.project), ctx)
        finally:
            timer.join()
            subscription_llm._slots.release()
        self.assertEqual(out['outcome'], 'question')
        self.assertEqual(subscription_llm._slots._value, subscription_llm.LIMIT)

    def test_a_step_that_never_gets_a_slot_fails_with_a_sentence(self):
        for _ in range(subscription_llm.LIMIT):
            subscription_llm._slots.acquire()
        try:
            with patch.object(model_access, 'SLOT_WAIT_S', 0.2):
                with self.assertRaises(NodeFailure) as failed:
                    self.run_step(ClassifyExec(self.project), _ctx(options=['a', 'b'], input='x'))
        finally:
            for _ in range(subscription_llm.LIMIT):
                subscription_llm._slots.release()
        self.assertEqual(str(failed.exception), model_access.BUSY)
        self.assertEqual(failed.exception.error_kind, 'agent')
        self.assertEqual(FakeSession.made, [])


class RepoReadToolsOnTheSubscription(_Steps):
    """`read_file` / `list_files` are reads of the project's own repository through its
    GitHub connection. The CLI is handed them as proxies, as chat's readers are, and still
    has no tool of its own, an empty folder and an empty home."""

    def _connector(self, reads):
        def read_source(source_id, params, connection=None):
            reads.append((source_id, dict(params)))
            return 'FILE BODY'

        client = SimpleNamespace(get_pr_meta=lambda repo, n: {'head': {'ref': 'feat/x'}})
        return SimpleNamespace(read_source=read_source, client=client)

    def test_a_step_with_repo_read_tools_runs_and_its_reads_reach_the_connector(self):
        reads, seen = [], {}

        def model(session):
            seen['offered'] = [t['name'] for t in session.sources.tools()]
            seen['read'] = session.sources.call('read_file', {'path': 'calc.py'})
            return 'grouped'

        FakeSession.script = staticmethod(model)
        self.project.github_repo = 'o/r'
        self.project.save(update_fields=['github_repo'])
        connector = self._connector(reads)
        ctx = _ctx('agent', input='group it', tools=json.dumps(['read_file', 'list_files']))
        out = self.run_step(AgentExec(self.project, lambda cid=None, **_k: connector), ctx)
        self.assertEqual(out['output'], 'grouped')
        self.assertEqual(seen['offered'], ['read_file', 'list_files'])
        self.assertEqual(seen['read'][1], False)
        self.assertIn('FILE BODY', seen['read'][0])
        self.assertEqual(len(reads), 1)
        self.assertEqual(reads[0][1]['path'], 'calc.py')
        (session,) = FakeSession.made
        self.assertEqual(session.kwargs['tools'], [], 'the CLI was given a tool of its own')
        self.assertEqual(session.cwd_entries, [])
        (spent,) = _events(ctx, metrics.KIND)
        self.assertEqual(spent['calls'], 1)
        self.assertIsNone(spent['cost_usd'])

    def test_the_step_cap_holds_on_the_subscription(self):
        from ..agent_tools import MAX_TOOL_CALLS_PER_STEP

        reads, last = [], {}

        def model(session):
            for _ in range(MAX_TOOL_CALLS_PER_STEP + 3):
                last['result'] = session.sources.call('read_file', {'path': 'calc.py'})
            return 'done'

        FakeSession.script = staticmethod(model)
        self.project.github_repo = 'o/r'
        self.project.save(update_fields=['github_repo'])
        connector = self._connector(reads)
        ctx = _ctx('agent', input='x', tools=json.dumps(['read_file']))
        self.run_step(AgentExec(self.project, lambda cid=None, **_k: connector), ctx)
        self.assertEqual(len(reads), MAX_TOOL_CALLS_PER_STEP)
        self.assertTrue(last['result'][1])
        self.assertTrue(_events(ctx, 'tools_capped'))


class WhatStaysRefused(_Steps):
    def test_a_step_with_live_sources_is_refused_by_name_and_starts_no_cli(self):
        """A project source can be any tool a person connected, so it stays the key's."""
        source = SimpleNamespace(
            tools=lambda: [{'name': 'acme_query', 'description': '', 'input_schema': {}}],
            close=lambda: None,
        )
        ctx = _ctx('agent', input='look it up', use_project_sources='true')
        with (
            patch('agentbuilder.agent_sources.for_step', return_value=(source, [], '')),
            self.assertRaises(NodeFailure) as failed,
        ):
            self.run_step(AgentExec(self.project), ctx)
        self.assertEqual(
            str(failed.exception),
            'This step uses tools or sources, and a step that does needs an Anthropic API key '
            'on this project; it is set to a Claude subscription. Add an API key in '
            'Settings → AI providers to use it.',
        )
        self.assertEqual(failed.exception.error_kind, 'agent')
        self.assertEqual(FakeSession.made, [])

    def test_a_refusal_routes_like_any_failed_step_when_the_graph_says_continue(self):
        definition = WorkflowDefinition.objects.create(
            owner=self.project.owner,
            project=self.project,
            name='tooled',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                {
                    'id': 'look',
                    'type': 'agent',
                    'config': {'cfg': {'use_project_sources': 'true', 'on_failure': 'continue'}},
                },
            ],
            edges=[{'source': 'start', 'target': 'look'}],
        )
        source = SimpleNamespace(tools=lambda: [{'name': 'q'}], close=lambda: None)
        with patch('agentbuilder.agent_sources.for_step', return_value=(source, [], '')):
            run = run_definition(definition, owner=self.project.owner, project=self.project)
        self.assertEqual(run.status, WorkflowRun.Status.HANDLED, run.error)
        self.assertIn(
            'needs an Anthropic API key',
            run.node_runs.get(node_id='look').outputs['error']['message'],
        )

    def test_no_token_stored_fails_the_step_with_the_sentence(self):
        from agentbuilder.models import Connection

        Connection.objects.filter(project=self.project, integration='anthropic').delete()
        with self.assertRaises(NodeFailure) as failed:
            self.run_step(ClassifyExec(self.project), _ctx(options=['a', 'b'], input='x'))
        self.assertEqual(str(failed.exception), subscription_llm.NOT_CONNECTED)

    def test_a_project_pinned_to_another_vendor_is_never_run_on_the_subscription(self):
        """The pin forbids spending Anthropic for it: the step is refused naming the pinned
        vendor (its missing key where the app lights that vendor, the pin itself where it
        does not) -- and no Claude CLI is started."""
        self.project.provider_pin = 'openai'
        self.project.save(update_fields=['provider_pin'])
        with (
            patch.dict(os.environ, {'VARIC_HTTP_PROVIDERS': 'openai,google,endpoint'}),
            self.assertRaises(NodeFailure) as failed,
        ):
            self.run_step(ClassifyExec(self.project), _ctx(options=['a', 'b'], input='x'))
        self.assertIn('OpenAI', str(failed.exception))
        self.assertEqual(FakeSession.made, [])


class WhoIsNotOnTheSubscription(_Steps):
    def _vendor(self, text):
        client = MagicMock()
        client.messages.create.return_value = SimpleNamespace(
            content=[SimpleNamespace(type='text', text=text)], usage=None
        )
        return client

    def test_a_stored_key_pays_whatever_the_project_is_set_to(self):
        write_secret(self.project, 'anthropic', KEY)
        self.assertEqual(ModelCall(self.project).kind, model_access.API_KEY)
        client = self._vendor('question')
        with patch('anthropic.Anthropic', return_value=client) as made:
            out = self.run_step(
                ClassifyExec(self.project), _ctx(options=['clarify', 'question'], input='x')
            )
        self.assertEqual(out['outcome'], 'question')
        self.assertEqual(made.call_args.kwargs, {'api_key': KEY})
        self.assertEqual(
            sorted(client.messages.create.call_args.kwargs),
            ['max_tokens', 'messages', 'model', 'system'],
        )
        self.assertEqual(FakeSession.made, [])

    def test_complete_with_no_key_and_no_subscription_never_reaches_the_cli(self):
        twin = mkproject(owner=self.project.owner, name='Twin', execution_mode='local')
        with (
            patch.dict(os.environ, {'ANTHROPIC_API_KEY': ''}),
            patch('devtools.subscription_llm.complete') as cli,
        ):
            call = ModelCall(twin)
            self.assertEqual(call.kind, model_access.NONE)
            with self.assertRaises(VendorRefused) as refused:
                call.complete(HAIKU, 'sys', 'prompt', max_tokens=10)
            self.assertEqual(str(refused.exception), model_access.NO_CREDENTIAL)
            # A model the Claude CLI does not run is not the subscription's either.
            with self.assertRaises(VendorRefused):
                ModelCall(self.project).complete('gpt-4o', 'sys', 'prompt', max_tokens=10)
        cli.assert_not_called()
        self.assertEqual(FakeSession.made, [])

    def test_a_hosted_twin_and_a_key_in_the_environment(self):
        # A local-mode project with no box on this computer is hosted's: no subscription
        # call, and its no-key answers are the ones it had.
        twin = mkproject(owner=self.project.owner, name='Twin', execution_mode='local')
        with patch.dict(os.environ, {'ANTHROPIC_API_KEY': ''}):
            self.assertEqual(ModelCall(twin).kind, model_access.NONE)
            ctx = _ctx(options=['a', 'b'], input='x')
            # No key of its own: the step fails by name, never routes on options[0].
            with self.assertRaisesMessage(NodeFailure, model_access.NO_CREDENTIAL):
                self.run_step(ClassifyExec(twin), ctx)
        # A key in the environment is no rung on any plane (R577).
        with patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-ant-AMBIENT'}):
            self.assertIsNone(ModelCall(twin).key)
            self.assertEqual(ModelCall(self.project).kind, model_access.SUBSCRIPTION)
            self.assertIsNone(ModelCall(self.project).key)
        self.assertEqual(FakeSession.made, [])
