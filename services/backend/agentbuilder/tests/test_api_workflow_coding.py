"""The coding ticket's spend on the workflow run row — NODE_OBSERVABILITY decision 4.

Split out of `test_api_workflow.py` at the domain seam when that module reached the
500-line ceiling. The desktop twin is `orchestrator/tests/test_node_coding.py`; both
planes answer the same `coding` / `coding_cost_usd` shape and are kept in lockstep.

Run: infra/scripts/backend_tests.sh agentbuilder.tests.test_api_workflow_coding
"""

from decimal import Decimal

from agentbuilder.models import WorkflowRun
from devtools.models import DevToolsTicket

from .test_api_workflow import BASE, _Base


class CodingSpendOnTheRunRowTests(_Base):
    """The coding ticket's cost rides the run row LINKED beside the model spend and is
    never summed into it (NODE_OBSERVABILITY decision 4, PR-5). On this plane the ticket's
    `WF-<run>-<n>` key IS its primary key, so `key` equals `ticket_id`."""

    PR = 'https://github.com/o/checkout-sim/pull/2'

    def setUp(self):
        super().setUp()
        self.run = WorkflowRun.objects.create(
            owner=self.user,
            project=self.project,
            spec={'nodes': [], 'edges': []},
            trigger_payload={},
            status=WorkflowRun.Status.DONE,
            cost_usd=Decimal('0.1840'),
        )
        # The wire's `cost_usd` is computed from the steps' metrics events (the parity PR),
        # not echoed from the column — so the model spend lives in a trace event here.
        self.run.node_runs.create(
            node_id='investigate',
            node_type='agent',
            status='done',
            trace=[
                {
                    'kind': 'metrics',
                    'passes': 1,
                    'turns': 1,
                    'calls': 0,
                    'model': 'm',
                    'input_tokens': 100,
                    'cache_read': 0,
                    'cache_write': 0,
                    'output_tokens': 10,
                    'cost_usd': 0.184,
                }
            ],
        )

    def _launch(self, ticket_id, cost):
        DevToolsTicket.objects.create(
            id=ticket_id,
            type='feature',
            what_to_do='fix it',
            owner=self.user,
            project=self.project,
            last_cost_usd=cost,
        )
        self.run.node_runs.create(
            node_id='fix',
            node_type='launch_run',
            status='done',
            outputs={'ticket_id': ticket_id, 'pr_url': self.PR, 'branch': 'codeagent/x'},
        )

    def _launch_parked(self, ticket_id, cost):
        """The launch node WHILE the coding run is going: outputs is the park's proposals
        list and nothing has written `ticket_id` yet (executor._run park vs tasks resume)."""
        DevToolsTicket.objects.create(
            id=ticket_id,
            type='feature',
            what_to_do='fix it',
            owner=self.user,
            project=self.project,
            last_cost_usd=cost,
        )
        self.run.node_runs.create(
            node_id='fix',
            node_type='launch_run',
            status='awaiting_approval',
            outputs={'proposals': [{'params': {'ticket_id': ticket_id}}]},
        )

    def _row(self):
        resp = self.client.get(f'{BASE}/runs/{self.run.id}/')
        self.assertEqual(resp.status_code, 200)
        return resp.json()

    def test_a_launched_ticket_is_linked_beside_the_model_spend_not_added_to_it(self):
        self._launch(f'WF-{self.run.id}-1', 1.24)
        row = self._row()
        self.assertEqual(
            row['coding'],
            [
                {
                    'ticket_id': f'WF-{self.run.id}-1',
                    'key': f'WF-{self.run.id}-1',
                    'cost_usd': 1.24,
                    'pr_url': self.PR,
                }
            ],
        )
        self.assertEqual(row['coding_cost_usd'], 1.24)
        self.assertEqual(row['cost_usd'], 0.184)  # model spend only

    def test_a_ticket_the_runner_has_not_priced_is_null_never_zero(self):
        self._launch(f'WF-{self.run.id}-1', None)
        row = self._row()
        self.assertIsNone(row['coding'][0]['cost_usd'])
        self.assertIsNone(row['coding_cost_usd'])

    def test_a_parked_launch_is_already_in_the_list_the_id_is_on_the_proposal(self):
        # Mid-run is exactly when someone opens the run. An empty `coding` there is what
        # made the dock's pointer read "ticket —" for the life of the coding run.
        self._launch_parked(f'WF-{self.run.id}-1', 1.24)
        row = self._row()
        self.assertEqual(
            row['coding'],
            [
                {
                    'ticket_id': f'WF-{self.run.id}-1',
                    'key': f'WF-{self.run.id}-1',
                    'cost_usd': 1.24,
                    'pr_url': '',
                }
            ],
        )

    def test_a_half_built_park_names_no_ticket_and_never_raises(self):
        for outputs in (
            {},
            {'proposals': []},
            {'proposals': [{}]},
            {'proposals': 'nope'},
            {'proposals': [{'params': {}}]},
            {'proposals': [None]},
        ):
            self.run.node_runs.all().filter(node_id='half').delete()
            self.run.node_runs.create(
                node_id='half', node_type='launch_run', status='awaiting_approval', outputs=outputs
            )
            self.assertEqual(self._row()['coding'], [], outputs)

    def test_a_run_that_launched_nothing_has_no_entries_and_no_total(self):
        row = self._row()
        self.assertEqual(row['coding'], [])
        self.assertIsNone(row['coding_cost_usd'])
        self.assertEqual(row['cost_usd'], 0.184)
