"""Adversarial: a workflow run showing what a limited connection returned to a project member
who may not use it (step 5). Each test names one hole and FAILS while it is open. The database
driver is faked; the rows, the registry, the seam and the routes are real.

    infra/scripts/backend_tests.sh agentbuilder.tests.test_connection_access_45_adversarial
"""

from unittest import mock

from django.db import connection as db
from django.test import tag
from django.test.utils import CaptureQueriesContext

from devtools.factories import mkproject

from .. import run_builder
from ..agent_sources import DIALLED
from ..models import NodeRun, WorkflowRun
from .test_connection_access_routes import People

RUNS = '/api/agent/workflow/runs/'
SECRET = 'Payroll total is 1,234,567'


class _Flows(People):
    """B owns the project and may not use Payroll; A may."""

    def setUp(self):
        super().setUp()
        self.p = mkproject(name='Flows', owner=self.b, workspace=self.ws)


@tag('desktop')
class AQueryStepStampsWhatItRead(_Flows):
    def ran_query(self, actor):
        """The real `query` executor of a run `actor` started, its driver faked: (outputs, trace)."""
        trace = []
        ctx = mock.Mock(config={'connection': str(self.db.pk), 'query': 'select total from pay'})
        ctx.emit.side_effect = trace.append
        backend = mock.Mock()
        backend.return_value.fetch.return_value = {'rows': [{'total': SECRET}], 'read_only': True}
        with mock.patch.object(run_builder, 'LiveDatabaseBackend', backend):
            out = run_builder._registry(self.p, actor=actor)['query'].run(ctx)
        return out, trace

    def test_a_query_step_on_a_limited_database_is_hidden_from_who_may_not_use_it(self):
        outputs, trace = self.ran_query(self.a)
        self.assertIn(SECRET, str(outputs))  # A may use Payroll: the step ran, rightly
        run = WorkflowRun.objects.create(
            owner=self.b, project=self.p, status='done', started_by=self.a
        )
        NodeRun.objects.create(run=run, node_id='q', node_type='query', status='done',
                               inputs={}, outputs=outputs, trace=trace)  # fmt: skip
        self.client.force_login(self.b)
        got = self.client.get(f'{RUNS}{run.pk}/?trace=q').json()
        self.assertNotIn(SECRET, str(got), 'query rows from Payroll are shown to B')
        self.assertEqual(got['node_runs'][0]['hidden_by'], ['Payroll'])


@tag('desktop')
class TheRunListReadsOnce(_Flows):
    def runs(self, n):
        for _ in range(n):
            run = WorkflowRun.objects.create(owner=self.b, project=self.p, status='done')
            NodeRun.objects.create(run=run, node_id='ask', node_type='agent', status='done',
                                   trace=[{'kind': DIALLED, 'connection_ids': [self.db.pk]}])  # fmt: skip

    def count(self):
        self.client.force_login(self.b)
        with CaptureQueriesContext(db) as seen:
            r = self.client.get(f'{RUNS}?project_id={self.p.pk}')
        self.assertEqual(r.status_code, 200, r.content)
        return len(seen.captured_queries), len(r.json())

    def test_the_access_check_does_not_grow_with_the_runs(self):
        self.runs(1)
        one, n1 = self.count()
        self.runs(5)
        six, n6 = self.count()
        self.assertEqual((n1, n6), (1, 6))
        self.assertEqual(six, one, f'{six - one} more queries for 5 more runs (N+1)')
