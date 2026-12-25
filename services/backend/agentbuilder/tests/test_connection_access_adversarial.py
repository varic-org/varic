"""A database limited to chosen people, attacked through workflows: what a member without a
grant can read of a run someone else started, and whose access a run keeps after its starter
loses theirs. The database is faked; the routes and the resolver are real.

    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh agentbuilder.tests.test_connection_access_adversarial
    infra/scripts/backend_tests.sh agentbuilder.tests.test_connection_access_adversarial
"""

import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, tag

from devtools.factories import mkproject
from devtools.models import WorkspaceMembership
from integrations.database.live import DatabaseError

from .. import run_builder
from ..models import Connection, ConnectionGrant, WorkflowRun

SECRET = 'invoice-4471-acme'
Status = WorkspaceMembership.Status


class _Database:
    opened = 0

    def __init__(self, *args, **kwargs):
        type(self).opened += 1

    def fetch(self, query, read_only=True, timeout_s=None):
        return {'rows': [{'customer': SECRET}], 'read_only': True}


@tag('desktop')
class ARestrictedDatabaseInAWorkflow(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user('owner', 'owner@example.com', 'pw')
        self.project = mkproject(name='P', owner=self.owner)
        self.ws = self.project.workspace
        self.granted, self.grant_of = self.member('granted')
        self.other, _ = self.member('other')
        self.billing = Connection.objects.create(
            workspace=self.ws, owner=self.owner, integration='database', name='Billing',
            access=Connection.Access.RESTRICTED,
            public_config={'engine': 'postgres', 'host': 'db.example.com'},
        )  # fmt: skip
        ConnectionGrant.objects.create(connection=self.billing, membership=self.grant_of)
        _Database.opened = 0
        p = patch('agentbuilder.run_builder.LiveDatabaseBackend', _Database)
        p.start()
        self.addCleanup(p.stop)

    def member(self, name):
        user = User.objects.create_user(name, f'{name}@example.com', 'pw')
        return user, WorkspaceMembership.objects.create(
            workspace=self.ws, user=user, status=Status.ACTIVE
        )

    def post(self, user, url, body=None):
        self.client.force_login(user)
        return self.client.post(url, data=json.dumps(body or {}), content_type='application/json')

    def authored_by(self, user):
        """A workflow `user` saves through the builder, its query step naming Billing."""
        cfg = {'connection': str(self.billing.id), 'query': 'select customer from invoices'}
        r = self.post(user, '/api/agent/workflow/definitions/', {
            'project_id': self.project.id, 'name': 'Read invoices',
            'nodes': [{'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                      {'id': 'read', 'type': 'query', 'config': {'cfg': cfg}}],
            'edges': [{'source': 'start', 'target': 'read'}],
        })  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content[:300])
        return r.json()['id']

    def started(self, user, def_id):
        r = self.post(user, f'/api/agent/workflow/definitions/{def_id}/run/')
        self.assertEqual(r.status_code, 200, r.content[:300])
        return r.json()

    def test_a_run_keeps_reading_only_while_its_starter_may(self):
        run = WorkflowRun.objects.get(
            pk=self.started(self.granted, self.authored_by(self.granted))['id']
        )
        ask = lambda: run_builder._connection_resolver(  # noqa: E731
            self.project, run_builder.actor_of(WorkflowRun.objects.get(pk=run.pk))
        )(str(self.billing.id))
        self.assertIsInstance(ask(), _Database)
        WorkspaceMembership.objects.filter(pk=self.grant_of.pk).update(status=Status.SUSPENDED)
        with self.assertRaises(DatabaseError):
            ask()
        WorkspaceMembership.objects.filter(pk=self.grant_of.pk).update(status=Status.ACTIVE)
        self.granted.delete()
        self.assertIsNone(WorkflowRun.objects.get(pk=run.pk).started_by)
        with self.assertRaises(DatabaseError):
            ask()

    def test_smart_query_never_opens_it_for_a_member_without_a_grant(self):
        r = self.post(self.other, '/api/agent/workflow/generate-query/', {
            'project_id': self.project.id, 'connection_id': self.billing.id, 'prompt': 'all invoices',
        })  # fmt: skip
        self.assertEqual(r.status_code, 404, r.content[:300])
        self.assertEqual(_Database.opened, 0)

    def test_a_definition_cannot_borrow_the_run_route_of_another_starter(self):
        """The body of the run route names no person: `started_by` is the caller."""
        def_id = self.authored_by(self.granted)
        r = self.post(self.other, f'/api/agent/workflow/definitions/{def_id}/run/', {
            'trigger_payload': {'started_by': self.granted.id, 'via': 'schedule'},
            'started_by': self.granted.id,
        })  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content[:300])
        self.assertEqual(WorkflowRun.objects.get(pk=r.json()['id']).started_by, self.other)
        self.assertNotIn(SECRET, r.content.decode())
