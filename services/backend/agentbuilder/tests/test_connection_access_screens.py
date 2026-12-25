"""What the screens for connection access lean on: a database a server Varic runs reaches is a
database to a member it is closed to, and a refused person is named and never numbered.

    infra/scripts/backend_tests.sh agentbuilder.tests.test_connection_access_screens
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh \
        agentbuilder.tests.test_connection_access_screens
"""

from django.test import tag

from ..models import Connection
from .test_connection_access_routes import RESTRICTED, People
from .test_workspace_connections import BASE

MONGO = {'hosted': 'mongodb', 'hosts': 'cluster0.example.net', 'database': 'orders'}


@tag('desktop')
class AHostedDatabaseClosedToItsReader(People):
    def test_it_is_a_database_and_keeps_only_what_names_its_kind(self):
        row = self.made('mongodb', 'Orders', MONGO, {'uri': 'mongodb://u:p@cluster0.example.net'})
        Connection.objects.filter(pk=row.pk).update(access=RESTRICTED)
        for user, config in ((self.b, {'hosted': 'mongodb'}), (self.o, MONGO)):
            self.client.force_login(user)
            listed = self.client.get(BASE, {'workspace_id': self.ws.id}).json()
            sent = next(r for r in listed if r['name'] == 'Orders')
            self.assertEqual((sent['kind'], sent['public_config']), ('database', config))

    def test_a_source_that_only_claims_to_be_hosted_keeps_nothing_of_it(self):
        Connection.objects.filter(pk=self.src.pk).update(
            public_config={**self.src.public_config, 'hosted': 'mcp'}
        )
        self.client.force_login(self.b)
        listed = self.client.get(BASE, {'workspace_id': self.ws.id}).json()
        sent = next(r for r in listed if r['name'] == 'Errors')
        self.assertEqual((sent['kind'], sent['public_config']), ('source', {'preset': 'sentry'}))


@tag('desktop')
class ARefusedPersonIsNamed(People):
    def test_someone_of_the_workspace_by_name_and_a_stranger_by_count(self):
        r = self.set(self.o, self.db, RESTRICTED, self.b, self.s)
        self.assertEqual(r.json()['detail'], 's is not an active member of this workspace.')
        r = self.set(self.o, self.db, RESTRICTED, self.x)
        self.assertEqual(r.json()['detail'], '1 of the people sent is not in this workspace.')
        r = self.body(
            self.o, self.db, {'access': RESTRICTED, 'user_ids': [self.s.id, self.x.id, 987654]}
        )
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()['detail'], 's is not an active member of this workspace. '
                                             '2 of the people sent are not in this workspace.')  # fmt: skip
        for told in (str(self.x.id), str(self.s.id), 'x@t.com'):
            self.assertNotIn(told, r.json()['detail'])
