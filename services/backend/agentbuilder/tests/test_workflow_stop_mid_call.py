"""Stop run, while a step's model call is out: the call is hung up, the step ends skipped
and the run ends cancelled — never failed, never asked again, never finished.

The stop is the write the cancel endpoint makes, from another thread, as it arrives from
another request. Committed rows (`_OnTheSubscription`): the step's stop watch reads the
run on its own connection.
"""

import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

from django.db import connections
from django.test import SimpleTestCase, tag
from django.utils import timezone

from devtools import subscription_llm
from devtools.credresolve import write_secret
from devtools.subscription_harness import KEY, FakeSession, _OnTheSubscription
from llm_core import vendor_tools

from .. import agent_tools, metrics
from ..models import NodeRun, WorkflowDefinition, WorkflowRun
from ..run_builder import run_definition
from .test_agent_tools import _FakeAnthropic, _reply, _text, _usage, _use

HAIKU = 'claude-haiku-5-5'
_STARTED = SimpleNamespace(
    usage=SimpleNamespace(
        input_tokens=40, cache_read_input_tokens=0, cache_creation_input_tokens=0, output_tokens=1
    )
)


class _Writing:
    """Anthropic's client with every reply caught mid-answer: its first event, then
    nothing until `more`."""

    def __init__(self):
        self.messages = self
        self.started, self.more = threading.Event(), threading.Event()
        self.asked = self.closed = self.finished = 0
        self._lock = threading.Lock()

    def stream(self, **_kwargs):
        with self._lock:
            self.asked += 1
        return _Reply(self)


class _Reply:
    def __init__(self, client):
        self.client = client

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        with self.client._lock:
            self.client.closed += 1
        return False

    def __iter__(self):
        yield SimpleNamespace(type='message_start', message=_STARTED)
        self.client.started.set()
        self.client.more.wait(20)
        yield SimpleNamespace(type='content_block_delta')

    def get_final_message(self):
        self.client.finished += 1
        raise AssertionError('a stopped reply was read to its end')


def _press_stop(when):
    """What the cancel endpoint writes, once `when` is set, from a thread of its own."""

    def press():
        try:
            when.wait(10)
            WorkflowRun.objects.filter(status=WorkflowRun.Status.RUNNING).update(
                status=WorkflowRun.Status.CANCELLED, completed_at=timezone.now()
            )
        finally:
            connections.close_all()

    thread = threading.Thread(target=press, daemon=True)
    thread.start()
    return thread


@tag('desktop')
class _Stops(_OnTheSubscription):
    def definition(self, steps):
        route = {'cfg': {'options': '["clarify", "question"]'}}
        return WorkflowDefinition.objects.create(
            owner=self.project.owner,
            project=self.project,
            name='stops',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                *({'id': f'r{i}', 'type': 'llm', 'config': route} for i in range(steps)),
                {'id': 'after', 'type': 'llm', 'config': route},
            ],
            edges=[
                *({'source': 'start', 'target': f'r{i}'} for i in range(steps)),
                *({'source': f'r{i}', 'target': 'after'} for i in range(steps)),
            ],
        )

    def run_stopped(self, steps, when):
        presser = _press_stop(when)
        began = time.monotonic()
        run = run_definition(
            self.definition(steps),
            owner=self.project.owner,
            project=self.project,
            trigger_payload={'text': 'what?'},
        )
        self.took = time.monotonic() - began
        presser.join(5)
        run.refresh_from_db()
        return run, {row.node_id: row for row in run.node_runs.all()}


class OnAnApiKey(_Stops):
    def setUp(self):
        super().setUp()
        write_secret(self.project, 'anthropic', KEY)
        self.model = _Writing()
        patcher = patch('anthropic.Anthropic', return_value=self.model)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.model.more.set)

    def test_stop_hangs_up_the_call_and_the_step_ends_skipped(self):
        run, rows = self.run_stopped(1, self.model.started)
        self.assertLess(self.took, 5, 'the step waited its model call out')
        self.assertEqual(run.status, WorkflowRun.Status.CANCELLED)
        self.assertEqual(run.error, '')
        self.assertEqual(rows['r0'].status, NodeRun.Status.SKIPPED)
        self.assertEqual(rows['r0'].error, '')
        self.assertIsNotNone(rows['r0'].completed_at)
        # The step that was running says so; the one after it never began.
        self.assertEqual(rows['r0'].outputs, {'stopped': True})
        self.assertEqual(rows['after'].status, NodeRun.Status.SKIPPED)
        self.assertEqual(rows['after'].outputs, {})
        self.assertEqual(self.model.asked, 1, 'a stopped call was asked again')
        # What the stream had counted is on the step: its input, and no output or price.
        (event,) = [e for e in rows['r0'].trace if e.get('kind') == metrics.KIND]
        self.assertEqual((event['input_tokens'], event['output_tokens']), (40, None))
        self.assertIsNone(rows['r0'].cost_usd)
        self.assertIsNone(run.cost_usd)
        # The reading side closes the stream at its next event; the answer is never taken.
        self.model.more.set()
        self._until(lambda: self.model.closed == 1)
        self.assertEqual(self.model.finished, 0)

    def test_stop_reaches_every_step_of_a_wave(self):
        run, rows = self.run_stopped(3, self.model.started)
        self.assertLess(self.took, 5)
        self.assertEqual(run.status, WorkflowRun.Status.CANCELLED)
        self.assertEqual(
            {nid: row.status for nid, row in rows.items() if nid != 'start'},
            dict.fromkeys(('r0', 'r1', 'r2', 'after'), NodeRun.Status.SKIPPED),
        )
        self.assertEqual(self.model.asked, 3)
        for nid in ('r0', 'r1', 'r2'):
            (event,) = [e for e in rows[nid].trace if e.get('kind') == metrics.KIND]
            self.assertEqual((event['input_tokens'], event['output_tokens']), (40, None))

    def _until(self, done, seconds=5):
        deadline = time.monotonic() + seconds
        while not done() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(done())


class _Thinking(FakeSession):
    """The CLI caught mid-turn: it answers only when it is ended."""

    said = threading.Event()

    def say(self, prompt):
        self.prompt = prompt
        type(self).said.set()
        self.release.wait(20)
        raise RuntimeError('the CLI was ended')


class OnASubscription(_Stops):
    def test_stop_ends_the_cli_and_the_step_ends_skipped_with_nothing_counted(self):
        _Thinking.said = threading.Event()
        with patch('llm_core.harnesses.claude.session.ClaudeSession', _Thinking):
            run, rows = self.run_stopped(1, _Thinking.said)
        self.assertLess(self.took, 5, 'the step waited its CLI out')
        (session,) = FakeSession.made
        self.assertTrue(session.ended)
        self.assertEqual(run.status, WorkflowRun.Status.CANCELLED)
        self.assertEqual(run.error, '')
        self.assertEqual((rows['r0'].status, rows['r0'].error), (NodeRun.Status.SKIPPED, ''))
        self.assertEqual(rows['after'].status, NodeRun.Status.SKIPPED)
        # The CLI reports its counts with its answer: a stopped turn has none to record.
        self.assertEqual([e for e in rows['r0'].trace if e.get('kind') == metrics.KIND], [])
        self.assertEqual(self.free_slots(), subscription_llm.LIMIT)


class BetweenRounds(SimpleTestCase):
    """A tool loop asks before each round: a stop that lands while a tool runs ends the
    loop there, with the rounds it made written to the step."""

    def test_the_anthropic_loop_asks_nothing_after_a_stop(self):
        stop = threading.Event()
        client = _FakeAnthropic(
            [
                _reply([_use('t1', 'read_file', path='a.py')], 'tool_use', _usage(100, 20)),
                _reply([_text('never asked for')]),
            ]
        )

        def call(_name, _args):
            stop.set()
            return 'FILE BODY', False

        runtime = SimpleNamespace(
            sources=None,
            step_calls=1,
            schemas=lambda: [{'name': 'read_file', 'description': '', 'input_schema': {}}],
            call=call,
        )
        ctx = SimpleNamespace(trace=[], emit=lambda e: ctx.trace.append(e))
        with (
            metrics.capturing(ctx),
            vendor_tools.stop_on(stop),
            self.assertRaises(vendor_tools.StreamStopped),
        ):
            agent_tools._tool_loop(client, HAIKU, 'sys', 'go', runtime)
        self.assertEqual(len(client.messages.calls), 1)
        (event,) = ctx.trace
        self.assertEqual((event['turns'], event['calls']), (1, 1))
        self.assertEqual((event['input_tokens'], event['output_tokens']), (100, 20))

    def test_the_vendor_loop_asks_nothing_after_a_stop(self):
        from .. import agent_vendor

        stop = threading.Event()
        stop.set()
        runtime = SimpleNamespace(sources=None, step_calls=0, schemas=list)
        with (
            patch.object(vendor_tools, 'tool_round') as tool_round,
            vendor_tools.stop_on(stop),
            self.assertRaises(vendor_tools.StreamStopped),
        ):
            agent_vendor._tool_loop('openai', 'gpt-x', 'key', 'sys', 'go', runtime)
        tool_round.assert_not_called()
