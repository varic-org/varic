"""A database limited to chosen people, named by a workflow's query step: the run reads it
only as the person who started it by hand. A run nobody started (a schedule) never does.
The database itself is faked; the run route, the task and the resolver are real.

    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh agentbuilder.tests.test_connection_access
    infra/scripts/backend_tests.sh agentbuilder.tests.test_connection_access
"""

from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, tag

from devtools.factories import mkproject
from devtools.models import WorkspaceMembership
from integrations.database import nodes as db_nodes

from ..models import Connection, ConnectionGrant, WorkflowDefinition, WorkflowRun
from ..tasks import run_workflow_task


class _Database:
    def __init__(self, *args, **kwargs):
        pass

    def fetch(self, query, read_only=True, timeout_s=None):
        return {'rows': [{'n': 1}], 'read_only': True}


@tag('desktop')
class AQueryStepReadsAsWhoStartedTheRun(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user('owner', 'owner@example.com', 'pw')
        self.project = mkproject(name='P', owner=self.owner)
        self.ws = self.project.workspace
        self.granted, grant_of = self.member('granted')
        self.other, _ = self.member('other')
        self.billing = self.database('Billing', access=Connection.Access.RESTRICTED)
        self.open = self.database('Open')
        ConnectionGrant.objects.create(connection=self.billing, membership=grant_of)
        p = patch('agentbuilder.run_builder.LiveDatabaseBackend', _Database)
        p.start()
        self.addCleanup(p.stop)

    def member(self, name):
        user = User.objects.create_user(name, f'{name}@example.com', 'pw')
        return user, WorkspaceMembership.objects.create(
            workspace=self.ws, user=user, status=WorkspaceMembership.Status.ACTIVE
        )

    def database(self, name, **fields):
        return Connection.objects.create(
            workspace=self.ws, owner=self.owner, integration='database', name=name,
            public_config={'engine': 'postgres', 'host': 'db.example.com'}, **fields,
        )  # fmt: skip

    def workflow(self, conn):
        cfg = {'connection': str(conn.id), 'query': 'select 1 as n'}
        return WorkflowDefinition.objects.create(
            owner=self.owner, project=self.project, name=f'wf {conn.name}', is_active=True,
            nodes=[{'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                   {'id': 'read', 'type': 'query', 'config': {'cfg': cfg}}],
            edges=[{'source': 'start', 'target': 'read'}],
        )  # fmt: skip

    def started_by(self, user, conn):
        """The query step of a run `user` started by hand."""
        self.client.force_login(user)
        url = f'/api/agent/workflow/definitions/{self.workflow(conn).id}/run/'
        res = self.client.post(url, data='{}', content_type='application/json')
        self.assertEqual(res.status_code, 200, res.content[:300])
        return WorkflowRun.objects.get(id=res.json()['id']).node_runs.get(node_id='read')

    def on_a_schedule(self, conn):
        run_workflow_task(self.workflow(conn).id)
        return WorkflowRun.objects.latest('id').node_runs.get(node_id='read')

    def test_a_member_without_a_grant_starts_a_run_that_cannot_read_it(self):
        step = self.started_by(self.other, self.billing)
        self.assertEqual(step.status, 'failed')
        self.assertIn(db_nodes.MISSING_OR_OFF, step.error)

    def test_a_run_nobody_started_cannot_read_it(self):
        step = self.on_a_schedule(self.billing)
        self.assertEqual(step.status, 'failed')
        self.assertIn(db_nodes.MISSING_OR_OFF, step.error)
        self.assertIsNone(step.run.started_by)

    def test_a_granted_member_and_the_owner_start_runs_that_read_it(self):
        for user in (self.granted, self.owner):
            step = self.started_by(user, self.billing)
            self.assertEqual((step.status, step.outputs['count']), ('done', 1), user.username)
            self.assertEqual(step.run.started_by, user)

    def test_a_database_open_to_everyone_is_read_by_every_run(self):
        for user in (self.granted, self.other, self.owner):
            self.assertEqual(self.started_by(user, self.open).status, 'done', user.username)
        self.assertEqual(self.on_a_schedule(self.open).status, 'done')

    def after_its_gate(self, starter):
        """The query step of a run `starter` started, once the project's owner let it past
        the gate before it."""
        cfg = {'connection': str(self.billing.id), 'query': 'select 1 as n'}
        d = WorkflowDefinition.objects.create(
            owner=self.owner, project=self.project, name=f'gated {starter.username}',
            nodes=[{'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                   {'id': 'gate', 'type': 'gate', 'config': {'cfg': {}}},
                   {'id': 'read', 'type': 'query', 'config': {'cfg': cfg}}],
            edges=[{'source': 'start', 'target': 'gate'}, {'source': 'gate', 'target': 'read'}],
        )  # fmt: skip
        self.client.force_login(starter)
        url = f'/api/agent/workflow/definitions/{d.id}/run/'
        run = self.client.post(url, data='{}', content_type='application/json').json()
        self.assertEqual(run['status'], 'awaiting_approval', run)
        self.assertFalse(WorkflowRun.objects.get(id=run['id']).node_runs.filter(node_id='read'))
        self.client.force_login(self.owner)
        res = self.client.post(
            f'/api/agent/workflow/runs/{run["id"]}/gate/approve/',
            data='{"approved_indices": [0]}',
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200, res.content[:300])
        return WorkflowRun.objects.get(id=run['id']).node_runs.get(node_id='read')

    def test_a_run_resumed_past_its_gate_still_reads_as_who_started_it(self):
        refused = self.after_its_gate(self.other)  # the owner approving lends no access
        self.assertEqual(refused.status, 'failed')
        self.assertIn(db_nodes.MISSING_OR_OFF, refused.error)
        self.assertEqual(self.after_its_gate(self.granted).status, 'done')

    def test_a_steps_sources_leave_it_out_for_a_run_nobody_started(self):
        from devtools.connection_scope import SYSTEM

        from ..agent_sources import project_sources

        mcp = Connection.objects.create(
            workspace=self.ws, owner=self.owner, integration='http', name='Sentry',
            access=Connection.Access.RESTRICTED,
            public_config={'transport': 'http', 'url': 'https://mcp.sentry.dev/mcp'},
        )  # fmt: skip
        ConnectionGrant.objects.create(
            connection=mcp, membership=self.granted.workspace_memberships.get()
        )
        with patch('devtools.local_box.on_this_computer', return_value=True):
            names = lambda actor: [s['name'] for s in project_sources(self.project, actor=actor)[0]]  # noqa: E731
            self.assertEqual(names(SYSTEM), [])
            self.assertEqual(names(self.other), [])
            self.assertEqual(names(self.granted), ['Sentry'])
            self.assertEqual(names(self.owner), ['Sentry'])
