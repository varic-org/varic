"""Every model pass a cloud workflow step makes writes its numbers (R334, PR-1).

What these prove, and what they cannot. The model is FAKED throughout, so this suite is
evidence about LAYOUT — that a response's usage becomes one `metrics` trace event per
pass, that a retry is two events and never one, that the node sums them into its
`cost_usd` column and the run sums its nodes, and that the row serializer surfaces the
sum and nothing else. It is NOT evidence that a real Anthropic response carries the
four counts these fakes carry, or that the price map matches the invoice
(docs/BUILDING_SMART_FEATURES.md R1). The first uat run after this ships is that proof.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_node_metrics
"""

import json
import types
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, TransactionTestCase

from .. import metrics, run_builder
from ..api_workflow_rows import _node_run_row
from ..contracts import NodeContext
from ..default_skills import ensure_default_skills
from ..fixtures import project_for
from ..llm import _llm_classify
from ..model_access import ModelCall
from ..models import Connection, NodeRun, WorkflowDefinition, WorkflowRun, skills_for
from ..workflow.executor import NodeFailure, run_workflow
from .test_agent_owned_client import _Sourced
from .test_agent_tools import _Base, _FakeAnthropic, _reply, _text, _usage, _use

_FIELDS = ('input_tokens', 'cache_read', 'cache_write', 'output_tokens')


def _events(trace):
    return [e for e in trace if e.get('kind') == 'metrics']


class NodeMetricsTests(TestCase):
    """Through the real executor over an agent step that declares an output shape, then a
    gate, with only the model faked. DIAGNOSIS honours the `Postmortem` skill's shape."""

    DIAGNOSIS = (
        '{"headline": "checkout 500s: an empty basket reaches compute_total", '
        '"diagnosis": "cart.py:88 indexes items[0] on an empty basket", '
        '"confidence": "confirmed", '
        '"evidence": ["POST /checkout 500s from 14:02", "deploy abc123 touched cart.py"], '
        '"suspected_files": ["cart.py:88"], '
        '"not_reached": []}'
    )

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')
        Connection.objects.create(
            project=self.project,
            owner=self.user,
            integration='anthropic',
            name='a',
            secret_config={'api_key': 'x'},
        )
        ensure_default_skills(self.project.workspace, self.user, self.project)
        skill = skills_for(self.project).get(name='Postmortem')
        self.definition = WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='diagnose',
            nodes=[
                {'id': 'incident', 'type': 'trigger', 'config': {'cfg': {}}},
                {
                    'id': 'investigate',
                    'type': 'agent',
                    'config': {
                        'cfg': {
                            'model': run_builder._AGENT_DEFAULT_MODEL,
                            'skills': json.dumps([skill.id]),
                            'instructions': 'Find the root cause and report it.',
                        }
                    },
                },
                {
                    'id': 'debuggate',
                    'type': 'gate',
                    'config': {'cfg': {'input': '{{ investigate.output }}'}},
                },
            ],
            edges=[
                {'source': 'incident', 'target': 'investigate'},
                {'source': 'investigate', 'target': 'debuggate'},
            ],
        )
        self.client.force_login(self.user)

    def _run(self, replies):
        with patch('anthropic.Anthropic', return_value=_FakeAnthropic(replies)):
            resp = self.client.post(
                f'/api/agent/workflow/definitions/{self.definition.id}/run/',
                data='{}',
                content_type='application/json',
            )
        self.assertEqual(resp.status_code, 200)
        run = WorkflowRun.objects.get(id=resp.json()['id'])
        return run, {nr.node_id: nr for nr in run.node_runs.all()}, resp.json()

    def test_a_shaped_step_writes_its_metrics_and_the_run_rolls_them_up(self):
        run, by_id, body = self._run(
            [_reply([_text(self.DIAGNOSIS)], usage=_usage(1200, 80, cache_read=300))]
        )
        step = by_id['investigate']
        self.assertEqual(step.status, NodeRun.Status.DONE)
        events = _events(step.trace)
        self.assertEqual(len(events), 1, step.trace)
        got = events[0]
        self.assertEqual(
            {k: got[k] for k in _FIELDS},
            {'input_tokens': 1200, 'cache_read': 300, 'cache_write': 0, 'output_tokens': 80},
        )
        self.assertEqual(got['passes'], 1)
        self.assertEqual(got['turns'], 1)
        self.assertEqual(got['calls'], 0)  # nothing besides the model was called
        self.assertIsInstance(got['model'], str)
        self.assertIsInstance(got['cost_usd'], float)
        self.assertGreater(got['cost_usd'], 0)
        # priced from the ONE seam, tokens summed the way the invoice sums them
        self.assertEqual(
            got['cost_usd'],
            metrics.cost_usd(got['model'], {k: got[k] for k in _FIELDS}),
        )
        # a metric is never a binding target
        self.assertNotIn('metrics', step.outputs)
        self.assertNotIn('cost_usd', step.outputs)
        # the node column carries the sum, the run column carries the sum of its nodes
        self.assertEqual(
            step.cost_usd, Decimal(str(got['cost_usd'])).quantize(Decimal('0.00000001'))
        )
        run.refresh_from_db()
        spent = [nr.cost_usd for nr in by_id.values() if nr.cost_usd is not None]
        self.assertEqual(spent, [step.cost_usd])
        self.assertEqual(run.cost_usd, sum(spent))
        # and the wire carries both — the summed object on the step, the total on the run
        rows = {r['node_id']: r for r in body['node_runs']}
        self.assertEqual(rows['investigate']['metrics'], metrics.summarize(step.trace))
        self.assertEqual(rows['investigate']['metrics']['passes'], 1)
        # the wire serves the six-place sum of the traces (here: the step's own price);
        # only the column is four places (PR-2 §7)
        self.assertEqual(body['cost_usd'], got['cost_usd'])
        # the gate made no model call: null, not zeros
        self.assertIsNone(rows['debuggate']['metrics'])

    def test_a_shape_miss_retry_is_two_passes_never_one(self):
        run, by_id, body = self._run(
            [
                _reply([_text('Sure! Here is my diagnosis in prose.')], usage=_usage(500, 40)),
                _reply([_text(self.DIAGNOSIS)], usage=_usage(700, 90)),
            ]
        )
        step = by_id['investigate']
        self.assertEqual(step.status, NodeRun.Status.DONE)
        events = _events(step.trace)
        self.assertEqual(len(events), 2, step.trace)
        summed = metrics.summarize(step.trace)
        self.assertEqual(summed['passes'], 2)
        self.assertEqual(summed['turns'], 2)
        self.assertEqual(summed['calls'], 0)
        self.assertEqual(summed['input_tokens'], 1200)
        self.assertEqual(summed['output_tokens'], 130)
        self.assertEqual(summed['cost_usd'], events[0]['cost_usd'] + events[1]['cost_usd'])
        rows = {r['node_id']: r for r in body['node_runs']}
        self.assertEqual(rows['investigate']['metrics']['passes'], 2)
        run.refresh_from_db()
        self.assertEqual(run.cost_usd, step.cost_usd)

    def test_a_failed_step_still_writes_what_it_spent(self):
        """A step that missed its shape twice FAILED — and it still spent money twice.
        The fail exit path settles the node like the done path does."""
        run, by_id, _body = self._run(
            [
                _reply([_text('prose, not JSON')], usage=_usage(500, 40)),
                _reply([_text('prose again')], usage=_usage(500, 40)),
            ]
        )
        step = by_id['investigate']
        self.assertEqual(step.status, NodeRun.Status.FAILED)
        self.assertEqual(len(_events(step.trace)), 2)
        self.assertIsNotNone(step.cost_usd)
        run.refresh_from_db()
        self.assertEqual(run.cost_usd, step.cost_usd)


class PassCaptureTests(_Base):
    """The capture itself, one call site at a time, with the step bound the way the
    executor binds it."""

    def _ctx(self, cfg):
        return NodeContext(node_id='n1', node_type='agent', config=dict(cfg), inputs={})

    def test_a_response_without_usage_writes_none_not_zero(self):
        """An SDK object with no `usage` — or a usage with a missing count — must not be
        read as "zero tokens": that is a confident number where the API said nothing."""
        bare = types.SimpleNamespace(content=[_text('yes')], stop_reason='end_turn')
        ctx = self._ctx({})
        with (
            metrics.capturing(ctx),
            patch('anthropic.Anthropic', return_value=_FakeAnthropic([bare])),
        ):
            _llm_classify(ModelCall(None, 'x'), 'is it?', 'data', ['yes', 'no'], 'claude-haiku-5-5')
        (got,) = _events(ctx.trace)
        self.assertEqual({k: got[k] for k in _FIELDS}, dict.fromkeys(_FIELDS))
        self.assertIsNone(got['cost_usd'])
        self.assertEqual(got['model'], 'claude-haiku-5-5')
        self.assertEqual(got['passes'], 1)

    def test_a_free_form_step_names_the_model_it_was_actually_sent(self):
        """The event names the id on the wire — the step's own, never swapped."""
        ctx = self._ctx({'input': {'value': 1}, 'instructions': 'go', 'model': 'claude-sonnet-5-5'})
        client = _FakeAnthropic([_reply([_text('ok')])])
        with metrics.capturing(ctx), patch('anthropic.Anthropic', return_value=client):
            run_builder.AgentExec(self.project).run(ctx)
        (got,) = _events(ctx.trace)
        self.assertEqual(got['model'], client.messages.calls[-1]['model'])
        self.assertEqual(got['model'], 'claude-sonnet-5-5')
        self.assertIsInstance(got['cost_usd'], float)
        self.assertIsInstance(got['input_tokens'], int)

    def test_nothing_is_written_when_no_step_is_bound(self):
        """A model call outside a step (no executor around it) has nowhere to write, and
        must not raise or leak into another step's trace."""
        with patch('anthropic.Anthropic', return_value=_FakeAnthropic([_reply([_text('yes')])])):
            self.assertEqual(
                _llm_classify(
                    ModelCall(None, 'x'),
                    'is it?',
                    'data',
                    ['yes', 'no'],
                    'claude-haiku-5-5',
                ),
                'yes',
            )


class SourcedPassCaptureTests(_Sourced):
    """The Anthropic loop with a source is ONE pass with TWO round trips, and the source
    call is OUR call (the owned client): the tokens of both trips add up, the call is
    counted beside the model's turns, and one event is written."""

    def test_the_tool_loop_sums_both_round_trips_and_counts_the_source_call(self):
        self._source()
        ctx = self._ctx(
            {
                'input': 'why is it broken',
                'instructions': 'find it',
                'model': 'claude-haiku-5-5',
                'use_project_sources': True,
            }
        )
        replies = [
            _reply(
                [_use('t1', 'acme-logs__search_logs', query='500s')],
                stop_reason='tool_use',
                usage=_usage(100, 10, cache_write=50),
            ),
            _reply([_text('found it')], usage=_usage(200, 20, cache_read=50)),
        ]
        client = _FakeAnthropic(replies)
        with metrics.capturing(ctx), patch('anthropic.Anthropic', return_value=client):
            out = run_builder.AgentExec(self.project).run(ctx)
        self.assertIn('found it', str(out))
        (got,) = _events(ctx.trace)
        self.assertEqual(
            {k: got[k] for k in _FIELDS},
            {'input_tokens': 300, 'cache_read': 50, 'cache_write': 50, 'output_tokens': 30},
        )
        self.assertEqual(got['turns'], 2)  # the tool round trip is a second turn
        self.assertEqual(got['calls'], 1)  # one source call, made by the owned client
        # the model NAMED is the model SENT — after the step's own resolution, not the
        # config string (a bare alias resolves to a dated catalog id before the call)
        self.assertEqual(got['model'], client.messages.calls[-1]['model'])
        self.assertEqual(
            got['cost_usd'], metrics.cost_usd(got['model'], {k: got[k] for k in _FIELDS})
        )


class SumAndRowTests(SimpleTestCase):
    def test_no_metrics_events_is_null_not_zeros(self):
        self.assertIsNone(metrics.summarize([]))
        self.assertIsNone(metrics.summarize([{'kind': 'tool', 'tool': 'read_file'}]))

    def test_a_none_in_any_pass_makes_the_sum_none(self):
        """A total with an unknown term is not a total. Two passes, one of which the API
        did not price: the node's cost is unknown, not the known half."""
        trace = [
            metrics.Usage().event('claude-haiku-5-5'),  # nothing reported
            {
                'kind': 'metrics',
                'passes': 1,
                'turns': 1,
                'calls': 0,
                'model': 'claude-haiku-5-5',
                'input_tokens': 10,
                'cache_read': 0,
                'cache_write': 0,
                'output_tokens': 5,
                'cost_usd': 0.00004,
            },
        ]
        summed = metrics.summarize(trace)
        self.assertEqual(summed['passes'], 2)
        self.assertIsNone(summed['input_tokens'])
        self.assertIsNone(summed['cost_usd'])

    def test_cache_tokens_are_priced_from_the_seam(self):
        """Headline tokens are input + cache read + cache write + output. A cache read is
        cheaper than an input token and a cache write is priced as one (the seam has no
        write rate — noted in the plan)."""
        base = {'input_tokens': 1000, 'cache_read': 0, 'cache_write': 0, 'output_tokens': 0}
        plain = metrics.cost_usd('claude-haiku-5-5', base)
        read = metrics.cost_usd('claude-haiku-5-5', {**base, 'input_tokens': 0, 'cache_read': 1000})
        write = metrics.cost_usd(
            'claude-haiku-5-5', {**base, 'input_tokens': 0, 'cache_write': 1000}
        )
        self.assertEqual(plain, 0.0001)
        self.assertLess(read, plain)
        self.assertEqual(write, plain * 1.25)  # Anthropic bills a 5-minute cache write at 1.25x
        self.assertIsNone(metrics.cost_usd('claude-x', base))
        self.assertIsNone(metrics.cost_usd('claude-haiku-5-5', dict.fromkeys(_FIELDS)))

    def test_run_44_is_priced_as_the_invoice_will_price_it(self):
        """The one live run of the caching PR on claude-sonnet-4-6: 6 uncached, 8787 read,
        3090 written, 226 out. $3/MTok in, reads at 0.1x, writes at 1.25x, $15/MTok out."""
        got = metrics.cost_usd(
            'claude-sonnet-4-6',
            {'input_tokens': 6, 'cache_read': 8787, 'cache_write': 3090, 'output_tokens': 226},
        )
        self.assertEqual(got, 0.0176316)

    def test_add_counts_carries_the_vendor_wires_cache_counts(self):
        usage = metrics.Usage()
        usage.add_counts(50, 5, 3000, 700)
        usage.add_counts(10, 5)  # a wire that reports no cache count makes the field None
        self.assertEqual(usage.tokens['input_tokens'], 60)
        self.assertIsNone(usage.tokens['cache_read'])
        usage = metrics.Usage()
        usage.add_counts(50, 5, 3000, 700)
        usage.add_counts(10, 5, 0, 0)
        self.assertEqual(
            usage.tokens,
            {'input_tokens': 60, 'cache_read': 3000, 'cache_write': 700, 'output_tokens': 10},
        )

    def test_an_action_row_serializes_null_metrics(self):
        nr = NodeRun(id=1, node_id='reply', node_type='action', status='done', trace=[])
        self.assertIsNone(_node_run_row(nr)['metrics'])


class RunTotalTests(TestCase):
    """The run's bill is a sum only when every model-calling step could be priced.
    The first version summed the priced steps and called it the total — a confident
    under-count, which the shard forbids more than it forbids a None."""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')
        self.run = WorkflowRun.objects.create(
            owner=self.user,
            project=self.project,
            spec={'nodes': [], 'edges': []},
            trigger_payload={},
            status=WorkflowRun.Status.DONE,
        )

    def _event(self, cost, **tokens):
        base = {'input_tokens': 100, 'cache_read': 0, 'cache_write': 0, 'output_tokens': 10}
        return {
            'kind': 'metrics',
            'passes': 1,
            'turns': 1,
            'calls': 0,
            'model': 'm',
            **{**base, **tokens},
            'cost_usd': cost,
        }

    def _node(self, node_id, trace):
        return self.run.node_runs.create(
            node_id=node_id, node_type='agent', status=NodeRun.Status.DONE, trace=trace
        )

    def test_two_priced_steps_and_an_action_sum_to_the_two(self):
        self._node('a', [self._event(0.10)])
        self._node('b', [self._event(0.25)])
        self._node('reply', [{'kind': 'action', 'posted': True}])
        self.assertEqual(metrics.run_total(self.run), Decimal('0.3500'))

    def test_one_unpriced_step_makes_the_run_total_none_not_smaller(self):
        """A step on a model the seam does not know, beside one it does: the bill is
        unknown, not the known half."""
        self._node('a', [self._event(0.10)])
        self._node('b', [self._event(None)])
        self.assertIsNone(metrics.run_total(self.run))

    def test_settle_counts_the_step_being_settled_before_its_row_is_saved(self):
        self._node('a', [self._event(0.10)])
        pending = NodeRun(run=self.run, node_id='b', node_type='agent', status=NodeRun.Status.DONE)
        metrics.settle(pending, [self._event(0.05)])
        self.assertEqual(pending.cost_usd, Decimal('0.0500'))
        self.run.refresh_from_db()
        self.assertEqual(self.run.cost_usd, Decimal('0.1500'))

    def test_a_step_that_cannot_be_priced_still_resets_the_run_total(self):
        """Settling the unpriceable step is what turns the run's number from a partial
        sum into None — it must not return early just because its own cost is None."""
        self._node('a', [self._event(0.10)])
        metrics.settle(NodeRun(run=self.run, node_id='b', node_type='agent'), [self._event(None)])
        self.run.refresh_from_db()
        self.assertIsNone(self.run.cost_usd)


class ReviewLaneIsMeteredTests(SimpleTestCase):
    """The PR-review lane is the highest-spend workflow in the product, and it was the one
    call site left unmetered — its row would have read "no model call"."""

    def test_the_reviewer_writes_a_metrics_event_to_the_bound_step(self):
        from ..review_claude import ClaudeReviewer

        ctx = NodeContext(node_id='review', node_type='agent', config={}, inputs={}, run=None)
        review = (
            '{"summary": "one real bug", "findings": [{"body": "x", "path": "a.py", "line": 3}]}'
        )
        client = _FakeAnthropic([_reply([_text(review)], usage=_usage(900, 120, cache_read=400))])
        with metrics.capturing(ctx), patch('anthropic.Anthropic', return_value=client):
            got = ClaudeReviewer(ModelCall(None, 'k'), model='claude-haiku-5-5').review(
                'diff', 'look'
            )
        self.assertEqual(got.summary, 'one real bug')
        (event,) = _events(ctx.trace)
        self.assertEqual(event['input_tokens'], 900)
        self.assertEqual(event['cache_read'], 400)
        self.assertEqual(event['model'], 'claude-haiku-5-5')
        self.assertGreater(event['cost_usd'], 0)


class ParallelFailureKeepsItsSpendTests(TransactionTestCase):
    """A parallel step's trace used to be discarded when it raised — the worker handed
    back only the error. Its row then said "no model call" and the run's bill left out
    exactly the step that cost the most. The trace now rides the exception."""

    class _Spender:
        def run(self, ctx):
            ctx.emit(
                {
                    'kind': 'metrics',
                    'passes': 1,
                    'turns': 2,
                    'calls': 0,
                    'model': 'm',
                    'input_tokens': 500,
                    'cache_read': 0,
                    'cache_write': 0,
                    'output_tokens': 40,
                    'cost_usd': 0.42,
                }
            )
            if ctx.node_id == 'b1':
                raise NodeFailure('the model did not return the declared shape, twice')
            return {'value': ctx.node_id}

    class _Trigger:
        def run(self, ctx):
            return {}

    def test_a_failed_parallel_step_still_writes_what_it_spent(self):
        user = get_user_model().objects.create_user(username='dev', password='pw')
        project = project_for(user, name='p')
        nodes = [{'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}}]
        edges = []
        for i in range(2):
            nodes.append({'id': f'b{i}', 'type': 'work', 'config': {'cfg': {}}})
            edges.append({'source': 'start', 'target': f'b{i}'})
        run = run_workflow(
            owner=user,
            project=project,
            nodes=nodes,
            edges=edges,
            node_registry={'trigger': self._Trigger(), 'work': self._Spender()},
            trigger_payload={},
            parallel=True,
        )
        by_id = {nr.node_id: nr for nr in run.node_runs.all()}
        failed = by_id['b1']
        self.assertEqual(failed.status, NodeRun.Status.FAILED)
        self.assertEqual(len(_events(failed.trace)), 1, failed.trace)
        self.assertEqual(failed.cost_usd, Decimal('0.4200'))
        self.assertEqual(_node_run_row(failed)['metrics']['turns'], 2)
        run.refresh_from_db()
        self.assertEqual(run.cost_usd, Decimal('0.8400'))
