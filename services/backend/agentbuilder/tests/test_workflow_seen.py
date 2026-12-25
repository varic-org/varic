"""What a workflow run's steps returned from a limited connection is shown only to someone who
may use it: that step and every step after it are hidden for anyone else, the run's reason too,
and a gate waiting in a hidden step cannot be answered by them.

    infra/scripts/backend_tests.sh agentbuilder.tests.test_workflow_seen
"""

from unittest import mock

from django.test import tag

from devtools.factories import mkproject

from ..agent_sources import DIALLED, for_step
from ..models import NodeRun, WorkflowRun
from .test_connection_access_routes import People

RUNS = '/api/agent/workflow/runs/'
SECRET = 'Payroll total is 1,234,567'


@tag('desktop')
class ARunThatDialledALimitedConnection(People):
    """B owns the project and may not use Payroll; A may. `ask` dialled Payroll and failed;
    `fetch` ran before it, `sum` after it."""

    def setUp(self):
        super().setUp()
        self.p = mkproject(name='Flows', owner=self.b, workspace=self.ws)
        self.run = WorkflowRun.objects.create(owner=self.b, project=self.p, status='failed',
                                              error=f'node ask: {SECRET}')  # fmt: skip
        self.fetch = self.node('fetch', [], {'rows': 3})
        self.ask = self.node('ask', [{'kind': DIALLED, 'connection_ids': [self.db.pk]}],
                             {'text': SECRET}, status='failed', error=SECRET)  # fmt: skip
        self.sum = self.node('sum', [], {'text': f'summed {SECRET}'})

    def node(self, node_id, trace, outputs, status='done', error=''):
        return NodeRun.objects.create(run=self.run, node_id=node_id, node_type='agent', status=status,
                                      inputs={'input': outputs}, outputs=outputs, trace=trace, error=error)  # fmt: skip

    def detail(self, user):
        self.client.force_login(user)
        r = self.client.get(f'{RUNS}{self.run.pk}/?trace=sum')
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_the_step_and_every_one_after_it_are_hidden_and_earlier_ones_show(self):
        got = self.detail(self.b)
        rows = {r['node_id']: r for r in got['node_runs']}
        self.assertEqual(rows['fetch']['hidden_by'], [])
        self.assertEqual(rows['fetch']['outputs'], {'rows': 3})
        for step in ('ask', 'sum'):
            r = rows[step]
            self.assertEqual((r['hidden_by'], r['outputs'], r['inputs'], r['error']),
                             (['Payroll'], {}, {}, ''), step)  # fmt: skip
        self.assertEqual(rows['sum']['trace'], [])
        self.assertEqual((got['reason'], got['error'], got['hidden_by']), ('', '', ['Payroll']))
        self.assertNotIn(SECRET, str(got))

    def test_someone_who_may_use_it_sees_the_whole_run(self):
        got = self.detail(self.a)
        self.assertIn(SECRET, got['reason'])
        self.assertTrue(all(r['hidden_by'] == [] for r in got['node_runs']))

    def test_the_run_list_hides_the_reason(self):
        self.client.force_login(self.b)
        rows = self.client.get(f'{RUNS}?project_id={self.p.pk}').json()
        self.assertEqual((rows[0]['reason'], rows[0]['hidden_by']), ('', ['Payroll']))

    def test_a_gate_waiting_in_a_hidden_step_cannot_be_answered(self):
        WorkflowRun.objects.filter(pk=self.run.pk).update(status='awaiting_approval')
        NodeRun.objects.filter(pk=self.sum.pk).update(status='awaiting_approval')
        self.client.force_login(self.b)
        r = self.post(f'{RUNS}{self.run.pk}/gate/approve/', {'verdict': 'approve'})
        self.assertEqual(r.status_code, 404, r.content)


class AStepStampsWhatItDials(People):
    def test_the_stamp_is_on_the_trace_before_the_dial(self):
        ctx = mock.Mock(config={})
        sources = [{'id': str(self.src.pk), 'name': 'Errors'}]
        with mock.patch('agentbuilder.agent_sources.project_sources', return_value=(sources, [])), \
                mock.patch('agentbuilder.agent_sources.sources_mod.build', side_effect=RuntimeError('dial')):  # fmt: skip
            with self.assertRaises(RuntimeError):
                for_step(ctx, self.one, actor=self.a)
        ctx.emit.assert_called_once_with({'kind': DIALLED, 'connection_ids': [self.src.pk]})
