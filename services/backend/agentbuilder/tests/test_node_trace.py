"""A step's trace is served on demand, stamped with `t`, and written while the step is
live — the wire R335's dock reads (NODE_OBSERVABILITY_PLAN Phase 2, PR-6).

The model is never called. The step under test is a fake executor that emits events
itself, so this is evidence about the WIRE (`?trace=<node_id>` on the run detail, and
nothing without it) and the WRITE (a running step's row carries its trace before the
step returns) — not about what a real agent step emits; `test_agent_tools` and
`test_node_metrics` own that.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_node_trace
"""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from ..contracts import NodeContext, throttled
from ..fixtures import project_for
from ..models import NodeRun
from ..workflow import executor as executor_mod
from ..workflow.executor import run_workflow

#: The mock's investigate step (`docs/mocks/workflow-node-observability.html`, INV_ROWS):
#: seconds since the step started, one per row — bursty reads, then sparse source calls.
_MOCK_T = (
    0.0,
    0.4,
    2.1,
    4.0,
    5.3,
    6.8,
    8.2,
    9.0,
    11.0,
    14.2,
    19.0,
    26.4,
    33.0,
    41.6,
    52.0,
    58.1,
    61.5,
    62.0,
    62.0,
)


class _Emitter:
    """A step that emits `events` and, after each, records what the DB row says."""

    def __init__(self, events=(), probe=None):
        self.events = list(events)
        self.probe = probe
        self.seen = []

    def run(self, ctx):
        for e in self.events:
            ctx.emit(e)
            if self.probe is not None:
                self.seen.append(self.probe(ctx))
        return {'ok': True}


class TraceTimeTests(SimpleTestCase):
    def test_every_event_carries_seconds_since_the_step_started(self):
        # The step started at 100.0 on the monotonic clock; one clock read per emit.
        ctx = NodeContext(node_id='n', node_type='agent', config={}, inputs={}, _started=100.0)
        with patch('agentbuilder.contracts.time.monotonic', side_effect=[100.04, 102.36, 160.96]):
            for kind in ('sources', 'tool', 'metrics'):
                ctx.emit({'kind': kind})
        self.assertEqual([e['t'] for e in ctx.trace], [0.0, 2.4, 61.0])

    def test_t_never_decreases_and_starts_at_zero_or_later(self):
        ctx = NodeContext(node_id='n', node_type='agent', config={}, inputs={})
        for i in range(5):
            ctx.emit({'kind': 'tool', 'i': i})
        ts = [e['t'] for e in ctx.trace]
        self.assertTrue(all(t >= 0 for t in ts), ts)
        self.assertEqual(ts, sorted(ts))

    def test_an_event_that_already_carries_t_keeps_it(self):
        # A wave worker's events are re-emitted on the main thread; their clock is the
        # worker's, and re-stamping would restart every parallel step at zero.
        ctx = NodeContext(node_id='n', node_type='agent', config={}, inputs={})
        ctx.emit({'kind': 'tool', 't': 7.5})
        self.assertEqual(ctx.trace[0]['t'], 7.5)

    def test_emit_hands_the_whole_trace_to_the_flush_hook(self):
        # The hook sees the LIVE list (the throttle copies at write time), so record sizes.
        got = []
        ctx = NodeContext(
            node_id='n',
            node_type='agent',
            config={},
            inputs={},
            _flush=lambda t: got.append(len(t)),
        )
        ctx.emit({'kind': 'a'})
        ctx.emit({'kind': 'b'})
        self.assertEqual(got, [1, 2])


class ThrottleTests(SimpleTestCase):
    """The rule: a write goes through when 2 s have passed since the last one; the first
    always does; anything inside the window waits for the next emit or node end. No
    timer, no thread — in-line on emit."""

    def _count(self, stamps, window=2.0):
        clock = iter(stamps)
        writes = []
        flush = throttled(writes.append, window, clock=lambda: next(clock))
        for _ in stamps:
            flush([])
        return len(writes)

    def test_a_burst_inside_the_window_is_one_write(self):
        self.assertEqual(self._count([0.0, 0.1, 0.2, 0.3, 0.4]), 1)

    def test_events_sparser_than_the_window_each_write(self):
        # 25 events evenly over 60 s are 2.5 s apart — wider than the window, so the
        # throttle saves NOTHING here: 25 writes (+ the one at node end). The bound it
        # gives is on rate, not on count: never more than one write per window.
        self.assertEqual(self._count([i * 2.5 for i in range(25)]), 25)

    def test_the_mocks_investigate_step_writes_thirteen_times(self):
        # The mock's 19 rows: the five file reads inside 9 s collapse, the source calls
        # do not. 13 writes where every-emit would be 19 (+ 1 at node end either way).
        self.assertEqual(self._count(_MOCK_T), 13)

    def test_a_write_carries_a_copy_not_the_live_list(self):
        writes = []
        flush = throttled(writes.append, 2.0, clock=lambda: 0.0)
        trace = [{'kind': 'a'}]
        flush(trace)
        trace.append({'kind': 'b'})
        self.assertEqual(writes[0], [{'kind': 'a'}])


class _RunBase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')

    def _run(self, registry, node_ids=('investigate', 'reply')):
        return run_workflow(
            owner=self.user,
            project=self.project,
            nodes=[{'id': nid, 'type': 'emit', 'config': {}} for nid in node_ids],
            edges=[
                {'source': a, 'target': b} for a, b in zip(node_ids, node_ids[1:], strict=False)
            ],
            node_registry=registry,
            trigger_payload={},
        )


class TraceOnDemandTests(_RunBase):
    EVENTS = [{'kind': 'sources', 'servers': ['honeycomb']}, {'kind': 'tool', 'path': 'README.md'}]

    def setUp(self):
        super().setUp()
        self.run = self._run({'emit': _Emitter(self.EVENTS)})
        self.client.force_login(self.user)

    def _detail(self, query=''):
        return self.client.get(f'/api/agent/workflow/runs/{self.run.id}/{query}')

    def test_the_detail_without_trace_serves_no_trace_key_on_any_row(self):
        # Load-bearing omission: the 5 s run poll must not re-download every trace.
        rows = self._detail().json()['node_runs']
        self.assertEqual(len(rows), 2)
        self.assertEqual([r for r in rows if 'trace' in r], [])

    def test_trace_query_serves_exactly_that_rows_trace(self):
        rows = {r['node_id']: r for r in self._detail('?trace=investigate').json()['node_runs']}
        self.assertNotIn('trace', rows['reply'])
        trace = rows['investigate']['trace']
        self.assertEqual([e['kind'] for e in trace], ['sources', 'tool'])
        self.assertEqual(trace[0]['servers'], ['honeycomb'])
        self.assertTrue(all('t' in e for e in trace), trace)
        # The rest of the row is the row as always served.
        self.assertEqual(rows['investigate']['status'], 'done')
        self.assertIsNone(rows['investigate']['metrics'])

    def test_an_unknown_step_is_404_with_a_plain_message(self):
        resp = self._detail('?trace=ghost')
        self.assertEqual(resp.status_code, 404)
        self.assertIn('ghost', resp.json()['detail'])

    def test_a_pre_capture_trace_without_t_is_served_as_is(self):
        NodeRun.objects.filter(run=self.run, node_id='reply').update(trace=[{'kind': 'sources'}])
        rows = {r['node_id']: r for r in self._detail('?trace=reply').json()['node_runs']}
        self.assertEqual(rows['reply']['trace'], [{'kind': 'sources'}])


class LiveTraceWriteTests(_RunBase):
    """The trace used to be written only at node end, so a running step had nothing to
    tail. Now the executor flushes on emit, throttled; the fake step reads its own row
    after every emit, so `seen` is what a poll would have found mid-step."""

    @staticmethod
    def _row_len(ctx):
        return len(NodeRun.objects.get(run=ctx.run, node_id=ctx.node_id).trace)

    def _events(self, n):
        return [{'kind': 'tool', 'path': f'f{i}.py'} for i in range(n)]

    def test_every_emit_is_on_the_row_before_the_step_returns_when_unthrottled(self):
        step = _Emitter(self._events(3), probe=self._row_len)
        with patch.object(executor_mod, 'TRACE_FLUSH_SECONDS', 0):
            run = self._run({'emit': step}, node_ids=('investigate',))
        self.assertEqual(step.seen, [1, 2, 3])
        trace = NodeRun.objects.get(run=run, node_id='investigate').trace
        self.assertEqual(len(trace), 3)
        self.assertTrue(all('t' in e for e in trace), trace)

    def test_the_throttle_holds_a_burst_to_the_first_write_and_node_end_completes_it(self):
        step = _Emitter(self._events(3), probe=self._row_len)
        run = self._run({'emit': step}, node_ids=('investigate',))
        self.assertEqual(step.seen, [1, 1, 1])  # first emit flushed; the burst waited
        self.assertEqual(len(NodeRun.objects.get(run=run, node_id='investigate').trace), 3)
