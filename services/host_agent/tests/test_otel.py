import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from agents_core import trace, turn
from agents_core.harnesses import Claude, Codex, Pi
from agents_core.login import Login
from host_agent import config, local, otel

try:
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry.trace import SpanKind, StatusCode
except ImportError:
    TracerProvider = None

REPLAY = [sys.executable, str(Path(__file__).with_name('fake_replay.py'))]
PROMPT = 'summarise private-plan.md'

PI = [
    {'type': 'response', 'id': 'turn', 'command': 'prompt', 'success': True},
    {'type': 'message_end', 'message': {'role': 'assistant', 'model': 'glm-5', 'content': [],
     'usage': {'input': 100, 'cacheRead': 0, 'cacheWrite': 0, 'output': 5, 'cost': {'total': 0.001}}}},
    {'type': 'tool_execution_start', 'toolCallId': 'call_1', 'toolName': 'read',
     'args': {'path': 'private-plan.md'}},
    {'type': 'tool_execution_end', 'toolCallId': 'call_1', 'toolName': 'read',
     'result': {'content': [{'type': 'text', 'text': 'the plan'}]}, 'isError': False},
    {'type': 'message_end', 'message': {'role': 'assistant', 'model': 'glm-5',
     'content': [{'type': 'text', 'text': 'Done.'}],
     'usage': {'input': 50, 'cacheRead': 900, 'cacheWrite': 0, 'output': 10, 'cost': {'total': 0.002}}}},
    {'type': 'agent_settled'},
]  # fmt: skip
CLAUDE = [
    {'type': 'system', 'subtype': 'init', 'model': 'claude-sonnet-5', 'session_id': 's1'},
    {'type': 'assistant', 'message': {'model': 'claude-sonnet-5', 'content': [
        {'type': 'tool_use', 'id': 't1', 'name': 'Read', 'input': {'file_path': 'private-plan.md'}}]}},
    {'type': 'user', 'message': {'content': [
        {'type': 'tool_result', 'tool_use_id': 't1', 'content': 'the plan'}]}},
    {'type': 'assistant', 'message': {'model': 'claude-sonnet-5', 'content': [
        {'type': 'tool_use', 'id': 't2', 'name': 'Bash', 'input': {'command': 'cat missing'}}]}},
    {'type': 'user', 'message': {'content': [
        {'type': 'tool_result', 'tool_use_id': 't2', 'content': 'no such file', 'is_error': True}]}},
    {'type': 'assistant', 'message': {'model': 'claude-sonnet-5', 'content': [
        {'type': 'text', 'text': 'Done.'}]}},
    {'type': 'result', 'subtype': 'success', 'is_error': False, 'result': 'Done.',
     'total_cost_usd': 0.02, 'usage': {'input_tokens': 10, 'cache_read_input_tokens': 900,
                                       'cache_creation_input_tokens': 90, 'output_tokens': 20}},
]  # fmt: skip
CODEX = [
    {'type': 'thread.started', 'thread_id': 'th1'},
    {'type': 'item.started', 'item': {'id': 'i1', 'type': 'command_execution', 'command': 'ls'}},
    {'type': 'item.completed', 'item': {'id': 'i1', 'type': 'command_execution',
                                        'aggregated_output': 'private-plan.md', 'exit_code': 0}},
    {'type': 'item.started', 'item': {'id': 'm1', 'type': 'mcp_tool_call', 'tool': 'slack_react',
                                      'arguments': {'emoji': 'eyes'}}},
    {'type': 'item.completed', 'item': {'id': 'm1', 'type': 'mcp_tool_call', 'tool': 'slack_react',
                                        'status': 'failed'}},
    {'type': 'item.completed', 'item': {'id': 'i2', 'type': 'agent_message', 'text': 'Done.'}},
    {'type': 'turn.completed', 'usage': {'input_tokens': 1000, 'cached_input_tokens': 900,
                                         'output_tokens': 20}},
]  # fmt: skip
CODEX_FAILED = [
    {'type': 'thread.started', 'thread_id': 'th2'},
    {'type': 'turn.failed', 'error': {'message': 'unexpected status 404 Not Found'}},
]
# pi on Gemini: a provider whose price pi states (on OpenRouter Varic counts the billed cost).
HARNESS = {'pi': (Pi, 'google', 'glm-5'), 'claude': (Claude, 'anthropic', 'claude-sonnet-5'),
           'codex': (Codex, 'openai', 'gpt-5.5')}  # fmt: skip
SINK = SimpleNamespace(step=lambda *a: None, live=lambda t: None, cancelled=lambda: False,
                       started=lambda h, p: None, waiting=lambda: False)  # fmt: skip


@unittest.skipIf(TracerProvider is None, 'opentelemetry-sdk is not installed')
class TurnSpanTests(unittest.TestCase):
    def replay(self, harness, stream, tracer=None):
        """Replays `stream` through the real harness mapping and turn.run -> (result, spans)."""
        cls, provider, model = HARNESS[harness]
        exporter = InMemorySpanExporter()
        spans = TracerProvider()
        spans.add_span_processor(SimpleSpanProcessor(exporter))
        tracer = tracer or otel.Otel(spans)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
            events = Path(home, 'events.jsonl')
            events.write_text(''.join(json.dumps(e) + '\n' for e in stream), encoding='utf-8')
            traced = trace.start(tracer, agent_id=3, agent_name='Helper', session=2, turn_id=41,
                                 source='ui', harness=harness, provider=provider, model=model)  # fmt: skip
            agent = {'workdir': home, 'instructions': '', 'model': model, 'effort': '',
                     'tools': ['read']}  # fmt: skip
            login = Login(harness, provider, {'OPENAI_API_KEY': 'sk-test'})
            got = turn.run(agent, PROMPT, login, cls([*REPLAY, str(events)]), home, SINK,
                           trace=traced)  # fmt: skip
        return got, exporter.get_finished_spans()

    def tree(self, spans):
        roots = [s for s in spans if s.parent is None]
        self.assertEqual(len(roots), 1)
        root = roots[0]
        children = [s for s in spans if s.parent is not None]
        for s in children:
            self.assertEqual((s.parent.span_id, s.context.trace_id),
                             (root.context.span_id, root.context.trace_id))  # fmt: skip
        chats = [s for s in children if s.attributes['gen_ai.operation.name'] == 'chat']
        tools = [s for s in children if s.attributes['gen_ai.operation.name'] == 'execute_tool']
        self.assertEqual(len(chats) + len(tools), len(children))
        return root, chats, tools

    def assert_no_content(self, spans):
        for s in spans:
            for value in s.attributes.values():
                for secret in ('private-plan', 'the plan', 'Done.', 'cat missing', 'eyes'):
                    self.assertNotIn(secret, str(value), s.name)

    def test_pi_a_chat_span_per_message_and_the_tool_between_them(self):
        got, spans = self.replay('pi', PI)
        self.assertEqual(got[0], 'done', got)
        root, chats, tools = self.tree(spans)
        self.assertEqual(root.name, 'invoke_agent Helper')
        self.assertEqual(root.kind, SpanKind.INTERNAL)
        a = root.attributes
        self.assertEqual(
            {k: a[k] for k in ('gen_ai.operation.name', 'gen_ai.agent.id', 'gen_ai.agent.name',
                               'gen_ai.conversation.id', 'gen_ai.provider.name',
                               'gen_ai.request.model', 'gen_ai.response.model', 'varic.turn.id',
                               'varic.turn.source', 'varic.harness')},
            {'gen_ai.operation.name': 'invoke_agent', 'gen_ai.agent.id': '3',
             'gen_ai.agent.name': 'Helper', 'gen_ai.conversation.id': '3:2',
             'gen_ai.provider.name': 'google', 'gen_ai.request.model': 'glm-5',
             'gen_ai.response.model': 'glm-5', 'varic.turn.id': 41, 'varic.turn.source': 'ui',
             'varic.harness': 'pi'},
        )  # fmt: skip
        self.assertEqual((a['gen_ai.usage.input_tokens'], a['gen_ai.usage.output_tokens'],
                          a['gen_ai.usage.cache_read.input_tokens']), (1050, 15, 900))  # fmt: skip
        self.assertAlmostEqual(a['varic.cost_usd'], 0.003)
        self.assertEqual([c.name for c in chats], ['chat glm-5', 'chat glm-5'])
        self.assertEqual([c.kind for c in chats], [SpanKind.CLIENT] * 2)
        self.assertEqual([c.attributes['gen_ai.usage.input_tokens'] for c in chats], [100, 950])
        self.assertEqual([c.attributes['gen_ai.usage.cache_read.input_tokens'] for c in chats],
                         [0, 900])  # fmt: skip
        self.assertEqual([(t.name, t.attributes['gen_ai.tool.name'], t.attributes['gen_ai.tool.call.id'])
                          for t in tools], [('execute_tool read', 'read', 'call_1')])  # fmt: skip
        first, second = sorted(chats, key=lambda c: c.start_time)
        self.assertLessEqual(first.end_time, tools[0].start_time)
        self.assertGreaterEqual(second.start_time, tools[0].end_time)
        self.assertEqual(root.status.status_code, StatusCode.UNSET)
        self.assert_no_content(spans)

    def test_claude_one_chat_for_its_one_total_and_a_failed_tool_says_so(self):
        got, spans = self.replay('claude', CLAUDE)
        self.assertEqual(got[0], 'done', got)
        root, chats, tools = self.tree(spans)
        a = root.attributes
        self.assertEqual((a['gen_ai.usage.input_tokens'], a['gen_ai.usage.output_tokens'],
                          a['gen_ai.usage.cache_read.input_tokens']), (1000, 20, 900))  # fmt: skip
        self.assertAlmostEqual(a['varic.cost_usd'], 0.02)
        self.assertEqual([c.name for c in chats], ['chat claude-sonnet-5'])
        by_id = {t.attributes['gen_ai.tool.call.id']: t for t in tools}
        self.assertEqual({i: t.attributes['gen_ai.tool.name'] for i, t in by_id.items()},
                         {'t1': 'Read', 't2': 'Bash'})  # fmt: skip
        self.assertNotIn('error.type', by_id['t1'].attributes)
        self.assertEqual(by_id['t2'].attributes['error.type'], 'tool_error')
        self.assertEqual(by_id['t2'].status.status_code, StatusCode.ERROR)
        self.assert_no_content(spans)

    def test_codex_names_the_asked_model_and_no_cost(self):
        got, spans = self.replay('codex', CODEX)
        self.assertEqual(got[0], 'done', got)
        root, chats, tools = self.tree(spans)
        self.assertEqual(root.attributes['gen_ai.response.model'], 'gpt-5.5')
        self.assertEqual(root.attributes['gen_ai.usage.input_tokens'], 1000)
        self.assertNotIn('varic.cost_usd', root.attributes)
        self.assertEqual([c.name for c in chats], ['chat gpt-5.5'])
        self.assertEqual(sorted((t.attributes['gen_ai.tool.name'], 'error.type' in t.attributes)
                                for t in tools), [('bash', False), ('slack_react', True)])  # fmt: skip
        self.assert_no_content(spans)

    def test_a_harness_cost_of_zero_is_no_price_so_no_cost_attribute(self):
        unpriced = [{**e, 'total_cost_usd': 0} if e['type'] == 'result' else e for e in CLAUDE]
        got, spans = self.replay('claude', unpriced)
        self.assertEqual(got[0], 'done', got)
        root, _, _ = self.tree(spans)
        self.assertNotIn('varic.cost_usd', root.attributes)

    def test_claude_and_codex_chat_span_covers_the_turn_from_its_first_call(self):
        for harness, stream in (('claude', CLAUDE), ('codex', CODEX)):
            _, spans = self.replay(harness, stream)
            _, chats, tools = self.tree(spans)
            (chat,) = chats
            self.assertLessEqual(chat.start_time, min(t.start_time for t in tools), harness)
            self.assertGreaterEqual(chat.end_time, max(t.end_time for t in tools), harness)

    def test_a_failed_turn_is_an_error_on_its_root(self):
        got, spans = self.replay('codex', CODEX_FAILED)
        self.assertEqual(got[0], 'failed', got)
        root, chats, tools = self.tree(spans)
        self.assertEqual(root.attributes['error.type'], 'turn_failed')
        self.assertEqual(root.status.status_code, StatusCode.ERROR)
        self.assertIsNone(root.status.description, 'no error text leaves the box')
        self.assertEqual((chats, tools), ([], []))

    def test_a_tracer_that_raises_never_fails_the_turn(self):
        class Broken:
            def turn(self, **ids):
                return self

            def __getattr__(self, name):
                raise RuntimeError(f'collector exploded in {name}')

        class BrokenOpen:
            def turn(self, **ids):
                raise RuntimeError('cannot open')

        plain, _ = self.replay('pi', PI, tracer=trace.NULL)
        for tracer in (Broken(), BrokenOpen()):
            with self.assertLogs('varic.trace', 'ERROR'):
                got, spans = self.replay('pi', PI, tracer=tracer)
            self.assertEqual(got, plain)
            self.assertEqual(spans, ())


@unittest.skipIf(TracerProvider is None, 'opentelemetry-sdk is not installed')
class BoxTurnTests(unittest.TestCase):
    def test_a_box_turn_is_traced_with_the_ids_only_the_box_knows(self):
        from host_agent import agent_unit, config
        from host_agent.tests.test_agent_unit import FAKE, FakeClient

        exporter = InMemorySpanExporter()
        spans = TracerProvider()
        spans.add_span_processor(SimpleSpanProcessor(exporter))
        root = tempfile.mkdtemp()
        cfg = config.Config(url='https://v', token='t' * 8, name='b', workspace_root=root)
        agent = {'name': 'Helper', 'instructions': '', 'model': 'fake', 'provider': 'openrouter',
                 'effort': '', 'tools': ['read'], 'network': True, 'rules': [], 'sandbox': False}  # fmt: skip
        spec = {'turn_id': 7, 'agent_id': 3, 'project_id': 1, 'session': 5, 'prompt': 'read',
                'history': [], 'agent': agent, 'login': {'provider': 'openrouter', 'key': 'sk-or-x'},
                'github_repo': '', 'github_token': '', 'source': 'trigger'}  # fmt: skip
        with (
            mock.patch.object(agent_unit.sandbox, 'ON_BOX', False),
            mock.patch.dict(agent_unit.HARNESSES, {'pi': lambda: Pi(FAKE)}),
            mock.patch.object(otel, 'tracer', return_value=otel.Otel(spans)),
        ):
            payload = agent_unit.run(cfg, FakeClient(spec), {'work_id': 1}, runtime=None, local=True)  # fmt: skip
        self.assertTrue(payload['ok'], payload)
        (top,) = [s for s in exporter.get_finished_spans() if s.parent is None]
        self.assertEqual(
            {k: top.attributes[k] for k in ('varic.turn.id', 'gen_ai.conversation.id',
                                            'varic.turn.source', 'varic.harness')},
            {'varic.turn.id': 7, 'gen_ai.conversation.id': '3:5', 'varic.turn.source': 'trigger',
             'varic.harness': 'pi'},
        )  # fmt: skip


class TracerChoiceTests(unittest.TestCase):
    def setUp(self):
        otel._built.clear()
        self.addCleanup(otel._built.clear)

    def test_without_an_endpoint_turns_are_not_traced(self):
        with mock.patch.dict(os.environ, {k: '' for k in otel.ENDPOINTS}):
            self.assertIs(otel.tracer(), trace.NULL)

    def test_an_endpoint_without_the_extra_is_not_traced(self):
        env = {otel.ENDPOINTS[0]: 'http://127.0.0.1:4318'}
        with mock.patch.dict(os.environ, env), mock.patch.object(otel, 'TracerProvider', None):
            with self.assertLogs('varic.host_agent', 'WARNING'):
                self.assertIs(otel.tracer(), trace.NULL)

    @unittest.skipIf(TracerProvider is None, 'opentelemetry-sdk is not installed')
    def test_an_endpoint_and_the_extra_build_one_tracer(self):
        with mock.patch.dict(os.environ, {otel.ENDPOINTS[1]: 'http://127.0.0.1:4318/v1/traces'}):
            first = otel.tracer()
            self.assertIsInstance(first, otel.Otel)
            self.assertIs(otel.tracer(), first)
            self.assertEqual(first.provider.resource.attributes['service.name'], 'varic-agent')
            first.provider.shutdown()

    @unittest.skipIf(TracerProvider is None, 'opentelemetry-sdk is not installed')
    def test_an_exporter_that_cannot_start_is_not_traced(self):
        broken = mock.patch.object(otel, 'OTLPSpanExporter', side_effect=ValueError('bad header'))
        with mock.patch.dict(os.environ, {otel.ENDPOINTS[0]: 'http://127.0.0.1:4318'}), broken:
            with self.assertLogs('varic.host_agent', 'ERROR'):
                self.assertIs(otel.tracer(), trace.NULL)

    @unittest.skipIf(TracerProvider is None, 'opentelemetry-sdk is not installed')
    def test_sealing_keeps_the_tracer_and_takes_otel_out_of_what_children_inherit(self):
        env = {otel.ENDPOINTS[0]: 'http://127.0.0.1:4318', 'OTEL_EXPORTER_OTLP_HEADERS': 'x-api-key=k3y',
               'otel_service_name': 'box'}  # fmt: skip
        with mock.patch.dict(os.environ, env):
            otel.seal()
            self.assertIsInstance(otel.tracer(), otel.Otel)
            child = subprocess.run([sys.executable, '-c', 'import os; print(sorted(os.environ))'],
                                   capture_output=True, text=True, check=True).stdout  # fmt: skip
        self.assertNotIn('OTEL_', child.upper())
        otel.tracer().provider.shutdown()


@unittest.skipIf(TracerProvider is None, 'opentelemetry-sdk is not installed')
class DesktopExitTests(unittest.TestCase):
    def test_a_batched_span_reaches_the_collector_before_the_desktop_box_exits(self):
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(BatchSpanProcessor(exporter, schedule_delay_millis=60_000))
        otel._built[:] = [otel.Otel(provider)]
        self.addCleanup(otel._built.clear)
        self.addCleanup(provider.shutdown)
        provider.get_tracer('t').start_span('invoke_agent helper').end()

        class Exited(Exception):
            pass

        agent = mock.Mock(stopping=False, run_local=lambda: 0)
        with (
            mock.patch.object(local, 'stop'),
            mock.patch.object(local.os, '_exit', side_effect=Exited),
        ):
            with self.assertRaises(Exited):
                root = tempfile.mkdtemp()
                self.addCleanup(shutil.rmtree, root, True)
                cfg = config.Config(url='http://x', token='t', name='', workspace_root=root)
                local.main(cfg, lambda cfg, local: agent)
        self.assertEqual([s.name for s in exporter.get_finished_spans()], ['invoke_agent helper'])


if __name__ == '__main__':
    unittest.main()
