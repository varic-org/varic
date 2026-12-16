"""DB-GATED: an agent's MongoDB source (a server Varic runs) — listed beside its other sources,
and a pipeline that writes goes through `source_change` even though the server marks its
`aggregate` read-only. Only the MCP server is faked (`test_agents_sources.SourcesCase`).

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_sources_hosted"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from agentbuilder.models import Connection
from devtools import agents_sources_call as call_mod
from devtools.tests.test_agents_sources import READS, SourcesCase, _dns, _Server  # noqa: F401

setUpModule, tearDownModule = _dns.start, _dns.stop
OUT = {'collection': 'orders', 'pipeline': [{'$match': {}}, {'$out': 'copy'}]}


class _Mongo(_Server):
    def __init__(self, name):
        super().__init__(name)
        self._tools = [
            {'name': 'aggregate', 'description': '', 'input_schema': {}, 'annotations': READS}
        ]


class HostedSourceTests(SourcesCase):
    def setUp(self):
        super().setUp()
        self.mongo = Connection.objects.create(
            project=self.project, owner=self.user, integration='mongodb', name='Orders',
            public_config={'hosted': 'mongodb', 'read_only': False, 'hosts': 'db.example'},
        )  # fmt: skip
        self.mongo.secret_config = {'connection_string': 'mongodb://rw:pw@db.example/shop'}
        self.mongo.save()
        self.servers['Orders'] = _Mongo('Orders')

    def test_the_card_lists_it_with_its_hosts(self):
        got = self.client.get(f'/api/agents/sources/?project_id={self.project.id}').json()
        row = next(r for r in got if r['name'] == 'Orders')
        self.assertEqual(
            (row['host'], row['mark'], row['database'], row['problem']),
            ('db.example', 'mongodb', False, ''),
        )

    def test_a_pipeline_write_through_source_call_is_sent_to_source_change(self):
        self.patch({'ids': None, 'change': [self.mongo.id]})
        self.spec()
        got = self.call('source_call', source='Orders', tool='aggregate', args=OUT)
        self.assertEqual(
            got['error'], call_mod.USE_CHANGE.format(tool='aggregate', source='Orders')
        )
        self.assertEqual(self.servers['Orders'].calls, [])
        self.call('source_change', source='Orders', tool='aggregate', args=OUT)
        self.assertEqual(self.servers['Orders'].calls, [('aggregate', OUT)])

    def test_a_read_through_source_call_runs(self):
        self.patch({'ids': None, 'change': [self.mongo.id]})
        self.spec()
        args = {'collection': 'orders', 'pipeline': [{'$match': {}}]}
        got = self.call('source_call', source='Orders', tool='aggregate', args=args)
        self.assertNotIn('error', got)
        self.assertEqual(self.servers['Orders'].calls, [('aggregate', args)])

    def test_the_brief_and_the_sources_tool_name_it_as_a_mongodb_database(self):
        """e2e A1: the agent read "orders (Read only)", one more server, beside two databases."""
        self.patch({'ids': None, 'change': []})
        spec = self.spec()
        self.assertIn('Orders (MongoDB database, Read only)', spec['agent']['instructions'])
        self.assertIn('Orders (MongoDB database, Read only)', str(self.call('sources')))

    def test_one_database_beside_other_servers_is_not_called_split(self):
        self.patch({'ids': None, 'change': []})
        self.assertNotIn('THE DATA MAY BE SPLIT', self.spec()['agent']['instructions'])

    def test_an_agent_with_several_databases_is_told_the_data_may_be_split(self):
        Connection.objects.create(
            project=self.project, owner=self.user, integration='mongodb', name='Billing',
            public_config={'hosted': 'mongodb', 'read_only': True, 'hosts': 'db2.example'},
            secret_config={'connection_string': 'mongodb://ro:pw@db2.example/billing'},
        )  # fmt: skip
        self.servers['Billing'] = _Mongo('Billing')
        self.patch({'ids': None, 'change': []})
        self.assertIn('THE DATA MAY BE SPLIT', self.spec()['agent']['instructions'])
