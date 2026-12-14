"""A workflow step on a model the catalog cannot price (an OpenRouter gateway id) is costed
at the USD the vendor reported it billed, every round summed; None when any round did not
say. A model the catalog prices keeps the catalog's number.

Run:
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh agentbuilder.tests.test_node_reported_cost
    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_node_reported_cost
"""

from decimal import Decimal
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings, tag

from devtools.models import Project
from devtools.tests.test_openrouter_runs import GATEWAY, KEY, _Project, _step, lit
from llm_core.providers.base import CompletionResult
from llm_core.providers.tests.vendor_stub_harness import VendorStub

from .. import metrics
from ..contracts import NodeContext
from ..model_access import VendorCall
from ..models import NodeRun, WorkflowRun
from ..run_builder import AgentExec

PRICED = 'claude-haiku-4-5'


def _event(model, *rounds):
    usage = metrics.Usage()
    for cost in rounds:
        usage.add_counts(1000, 100, cost=cost)
    return usage.event(model)


class TheEventsCost(SimpleTestCase):
    def test_an_unpriced_model_is_costed_at_the_billed_usd_of_every_round(self):
        self.assertAlmostEqual(_event(GATEWAY, 0.0001, 0.00025)['cost_usd'], 0.00035)

    def test_a_micro_cost_keeps_its_digits(self):
        self.assertEqual(_event(GATEWAY, 0.00000315)['cost_usd'], 3.15e-06)

    def test_a_round_that_did_not_report_makes_it_unknown(self):
        self.assertIsNone(_event(GATEWAY, 0.0001, None)['cost_usd'])
        self.assertIsNone(_event(GATEWAY, None)['cost_usd'])

    def test_a_priced_model_keeps_the_catalogs_number(self):
        self.assertEqual(_event(PRICED, 9.0)['cost_usd'], _event(PRICED, None)['cost_usd'])
        self.assertIsNotNone(_event(PRICED, None)['cost_usd'])

    def test_the_utility_step_passes_the_billed_usd_on(self):
        ctx = NodeContext(node_id='n', node_type='agent', config={}, inputs={})
        billed = CompletionResult('ok', GATEWAY, 10, 5, cost=0.0003)
        with (
            metrics.capturing(ctx),
            patch('devtools.utility_llm.vendor_call', return_value=billed),
        ):
            VendorCall(None, 'openrouter', 'agent').complete(GATEWAY, 's', 'p', max_tokens=10)
        self.assertEqual(metrics.summarize(ctx.trace)['cost_usd'], 0.0003)


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class AnOpenRouterStepsNodeRun(_Project):
    def _node_cost(self, ctx, **stub):
        self.keys(self.project, openrouter=KEY)
        self.project = Project.objects.get(pk=self.project.pk)
        with VendorStub(**stub) as stub, lit(VARIC_OPENROUTER_BASE_URL=stub.url):
            with metrics.capturing(ctx):
                AgentExec(self.project).run(ctx)
        run = WorkflowRun.objects.create(
            owner_id=self.project.owner_id,
            project=self.project,
            spec={'nodes': [], 'edges': []},
            trigger_payload={},
            status=WorkflowRun.Status.DONE,
        )
        node = NodeRun(run=run, node_id='agent', node_type='agent')
        metrics.settle(node, ctx.trace)
        return node.cost_usd

    def test_a_completion_is_costed_at_what_openrouter_billed(self):
        cost = self._node_cost(_step(input='summarize'), cost=0.0123)
        self.assertEqual(cost, Decimal('0.0123'))

    def test_a_micro_cost_reaches_the_column_whole(self):
        cost = self._node_cost(_step(input='summarize'), cost=0.00000315)
        self.assertEqual(cost, Decimal('0.00000315'))

    def test_no_reported_cost_is_none(self):
        self.assertIsNone(self._node_cost(_step(input='summarize')))
