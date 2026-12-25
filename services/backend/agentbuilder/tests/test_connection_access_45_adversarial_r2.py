"""Adversarial, round 2: a workflow run still showing what a limited connection returned to a
project member who may not use it (step 5). Each test names one hole and FAILS while it is
open. The database driver is faked; the rows, the registry, the seam and the routes are real.

    infra/scripts/backend_tests.sh agentbuilder.tests.test_connection_access_45_adversarial_r2
"""

from unittest import mock

from django.test import tag

from devtools.factories import mkproject

from .. import run_builder
from ..agent_sources import DIALLED
from ..models import NodeRun, WorkflowDefinition, WorkflowRun
from .test_connection_access_routes import People

RUNS = '/api/agent/workflow/runs/'
DEFS = '/api/agent/workflow/definitions/'
SECRET = 'Payroll total is 1,234,567'


class _Flows(People):
    """B owns the project and may not use Payroll; A may."""

    def setUp(self):
        super().setUp()
        self.p = mkproject(name='Flows', owner=self.b, workspace=self.ws)


@tag('desktop')
class TheRunErrorComesFromALaterStep(_Flows):
    """`run.error` is the step that STOPPED the run (`executor._fail_run`); `workflow_seen.run_row`
    hides it only when the FIRST failed step is hidden. An earlier step that failed and was
    routed on (`on_failure: continue`) is first, and shows."""

    def setUp(self):
        super().setUp()
        self.d = WorkflowDefinition.objects.create(owner=self.b, project=self.p, name='Pay',
                                                   nodes=[], edges=[])  # fmt: skip
        self.run = WorkflowRun.objects.create(owner=self.b, project=self.p, definition=self.d,
                                              status='failed', started_by=self.a,
                                              error=f"node 'ask' failed: {SECRET}")  # fmt: skip
        NodeRun.objects.create(run=self.run, node_id='lint', node_type='transform',
                               status='failed', error='no input')  # fmt: skip
        NodeRun.objects.create(run=self.run, node_id='ask', node_type='agent', status='failed',
                               error=SECRET,
                               trace=[{'kind': DIALLED, 'connection_ids': [self.db.pk]}])  # fmt: skip

    def test_the_run_detail_does_not_show_the_hidden_steps_error(self):
        self.client.force_login(self.b)
        got = self.client.get(f'{RUNS}{self.run.pk}/').json()
        self.assertNotIn(SECRET, str(got), "run.error repeats the hidden step's error to B")

    def test_the_run_list_does_not_show_the_hidden_steps_error(self):
        self.client.force_login(self.b)
        got = self.client.get(f'{RUNS}?project_id={self.p.pk}').json()
        self.assertNotIn(SECRET, str(got), "the run list's error repeats the hidden step's")

    def test_the_last_run_chip_does_not_show_the_hidden_steps_error(self):
        self.client.force_login(self.b)
        got = self.client.get(f'{DEFS}?project_id={self.p.pk}').json()
        self.assertNotIn(SECRET, str(got), 'the last-run summary is run.error, unhidden')


@tag('desktop')
class TheQueryStampReadsTheIdLikeTheResolver(_Flows):
    """`rb_nodes._dialled` stamps only a `str.isdigit()` id; the resolver it guards reads
    `int(cid)`, which takes ' 12', '12\\n' and '+12' too."""

    def ran_query(self, cid):
        trace = []
        ctx = mock.Mock(config={'connection': cid, 'query': 'select total from pay'})
        ctx.emit.side_effect = trace.append
        backend = mock.Mock()
        backend.return_value.fetch.return_value = {'rows': [{'total': SECRET}], 'read_only': True}
        with mock.patch.object(run_builder, 'LiveDatabaseBackend', backend):
            out = run_builder._registry(self.p, actor=self.a)['query'].run(ctx)
        return out, trace

    def test_a_padded_connection_id_is_stamped_when_it_is_read(self):
        for cid in (f' {self.db.pk}', f'{self.db.pk}\n', f'+{self.db.pk}'):
            outputs, trace = self.ran_query(cid)
            self.assertIn(SECRET, str(outputs), repr(cid))  # the resolver read Payroll
            dialled = [e for e in trace if e.get('kind') == DIALLED]
            self.assertEqual(dialled, [{'kind': DIALLED, 'connection_ids': [self.db.pk]}],
                             f'{cid!r}: Payroll rows read, step unstamped')  # fmt: skip


@tag('desktop')
class TheRunListBatchIsPerRun(_Flows):
    """One access check for the page must still hide per run: a hidden run beside a shown one."""

    def test_a_hidden_run_and_a_shown_run_on_one_page(self):
        shown = WorkflowRun.objects.create(owner=self.b, project=self.p, status='done')
        NodeRun.objects.create(run=shown, node_id='q', node_type='query', status='done',
                               outputs={'rows': 'open rows'},
                               trace=[{'kind': DIALLED, 'connection_ids': [self.open.pk]}])  # fmt: skip
        hidden = WorkflowRun.objects.create(owner=self.b, project=self.p, status='failed')
        NodeRun.objects.create(run=hidden, node_id='q', node_type='query', status='failed',
                               error=SECRET,
                               trace=[{'kind': DIALLED, 'connection_ids': [self.db.pk]}])  # fmt: skip
        self.client.force_login(self.b)
        rows = {r['id']: r for r in self.client.get(f'{RUNS}?project_id={self.p.pk}').json()}
        self.assertEqual(rows[shown.pk]['hidden_by'], [])
        self.assertEqual(rows[hidden.pk]['hidden_by'], ['Payroll'])
        self.assertNotIn(SECRET, str(rows))
        one = self.client.get(f'{RUNS}?project_id={self.p.pk}&limit=1').json()
        self.assertEqual([r['id'] for r in one], [hidden.pk])
        self.assertEqual(one[0]['hidden_by'], ['Payroll'])
