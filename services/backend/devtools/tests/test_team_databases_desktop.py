"""On the desktop, chat and agents query the databases the TEAM connected on its Varic server,
through that server on the team pass (`team_databases`): the same `query_database` tool and the
names the hosted page shows. A local connection of the same name wins; unticked, one is not asked;
every failure of the server is a sentence the model reads, never a dead turn.

The pass is faked at `credresolve.team.team_databases` and the server at `requests`; no model and
no network is called.

    infra/scripts/backend_tests.sh devtools.tests.test_team_databases_desktop
"""

from unittest import mock

import requests
from django.contrib.auth.models import User
from django.test import TestCase

from agentbuilder.models import Connection
from devtools import chat_sources, team_databases
from devtools.credresolve import team as team_resolve
from devtools.factories import mkproject
from integrations.database import chat_tool as chat_db

from .test_agents_sources_db import CFG, DatabaseCase

PASS = 'vmp_' + 's3cr3t' * 8
URL = 'https://varic.test/llm/databases/read'
LISTED = {
    'items': [
        {'connection_id': 31, 'name': 'billing', 'engine': 'postgres', 'usable': True, 'state': 'valid'},
        {'connection_id': 32, 'name': 'broken', 'engine': 'mysql', 'usable': False, 'state': 'invalid'},
    ],
    'url': URL,
    'rev': 'd1',
}  # fmt: skip
ROWS = {'rows': [{'n': 42}], 'read_only': True}
#: The real pass lookups, before any test patches them.
REAL = {'team_databases': team_resolve.team_databases, 'team_live': team_resolve.team_live}


class _Resp:
    def __init__(self, status, body):
        self.status_code, self.body = status, body

    def json(self):
        if self.body is None:
            raise ValueError('no body')
        return self.body


class _Server:
    """The team's Varic server, faked at the `requests` module `TeamBackend` posts with."""

    RequestException = requests.RequestException

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def post(self, url, json=None, headers=None, timeout=None, allow_redirects=True):
        self.calls.append({'url': url, 'json': json, 'headers': headers, 'timeout': timeout})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def _signed_in(test, listed=LISTED):
    """A live team pass of workspace Acme that lists `listed`."""
    got = {**listed, 'token': PASS, 'workspace': 'Acme'} if listed else {}
    for p in (
        mock.patch('devtools.credresolve.team.team_databases', return_value=got),
        mock.patch('devtools.credresolve.team.team_live', return_value=bool(listed)),
    ):
        p.start()
        test.addCleanup(p.stop)


def _offline(test):
    """The pass is not live (offline, expired, signed out): the team's list is unknown."""
    for p in (
        mock.patch('devtools.credresolve.team.team_databases', return_value={}),
        mock.patch('devtools.credresolve.team.team_live', return_value=False),
    ):
        p.start()
        test.addCleanup(p.stop)


def _serve(test, *answers):
    server = _Server(*answers)
    p = mock.patch.object(team_databases, 'requests', server)
    p.start()
    test.addCleanup(p.stop)
    return server


def _refused(status, message):
    return _Resp(status, {'type': 'error', 'error': {'type': 'x', 'message': message}})


class ChatQueriesTheTeamsDatabase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ada', 'ada@example.com', 'pw')
        self.project = mkproject(name='P', owner=self.user)
        _signed_in(self)

    def offered(self, selected=None):
        return chat_sources.databases_for(self.project, selected)

    def test_a_usable_team_database_is_offered_by_its_hosted_name_never_its_pass(self):
        dbs = self.offered()
        self.assertEqual([r['name'] for r in dbs.rows], ['billing'])
        self.assertEqual(dbs.rows[0]['id'], 'team-31')
        self.assertIn('DATABASES you can query, by name: billing', dbs.brief())
        self.assertNotIn(PASS, dbs.brief())
        self.assertTrue(chat_sources.has_any(self.project))

    def test_a_query_runs_on_the_server_with_the_pass_and_reads_as_any_other(self):
        server = _serve(self, _Resp(200, ROWS))
        dbs = self.offered()
        text, _ = dbs.run({'connection': 'billing', 'sql': 'select count(*) as n from invoices'})
        self.assertEqual(text, f'billing — 1 row ({chat_db.CALL_LABEL}).\n\nn\n---\n42')
        (call,) = server.calls
        self.assertEqual(call['url'], URL)
        self.assertEqual(
            call['json'],
            {'connection_id': 31, 'sql': 'select count(*) as n from invoices', 'limit': chat_db.ROW_CAP},
        )  # fmt: skip
        self.assertEqual(call['headers'], {'Authorization': f'Bearer {PASS}'})
        self.assertEqual(call['timeout'], team_databases.WAIT)
        self.assertEqual(dbs.names(), ['billing'])
        self.assertEqual(dbs.call_log()[0]['tool'], chat_db.CALL_LABEL)

    def test_every_failure_of_the_server_is_a_sentence_and_the_turn_lives(self):
        server = _serve(
            self,
            requests.ConnectionError('boom'),
            _refused(401, 'This team pass is not valid any more.'),
            _refused(404, 'Connection 31 is not a database of this workspace that is switched on.'),
            _refused(409, 'billing is invalid on your Varic server.'),
            _refused(429, 'Too many calls for this pass.'),
            _Resp(502, None),
            _Resp(200, {'error': 'permission denied for table invoices'}),
        )
        dbs = self.offered()
        said = [dbs.run({'connection': 'billing', 'sql': 'select 1'})[0] for _ in server.answers[:]]
        self.assertEqual(said, [
            'billing: could not reach Acme’s Varic server (ConnectionError): this computer may be '
            'offline. Try once more.',
            'billing: Acme’s Varic server refused this computer’s team pass (401): This team pass '
            'is not valid any more. Sign in to it again in the app.',
            'billing: Connection 31 is not a database of this workspace that is switched on.',
            'billing: billing is invalid on your Varic server.',
            'billing: Acme’s Varic server is rate-limiting queries for you. Ask again in a minute.',
            'billing: Acme’s Varic server could not run the query (HTTP 502). Try once more.',
            'billing: permission denied for table invoices',
        ])  # fmt: skip
        self.assertEqual(dbs.names(), [])
        self.assertEqual([u['name'] for u in dbs.unreached()], ['billing'])
        self.assertNotIn(PASS, ' '.join(said))

    def test_a_local_connection_with_the_same_name_wins(self):
        mine = Connection(project=self.project, owner=self.user, integration='database',
                          name='Billing', public_config=CFG)  # fmt: skip
        mine.secret_config = {'password': 'pw'}
        mine.save()
        dbs = self.offered()
        self.assertEqual([r['id'] for r in dbs.rows], [mine.id])

    def test_the_selection_governs_it_like_any_database(self):
        self.assertEqual(chat_sources.selection(self.project, ['team-31']), {'team-31'})
        self.assertEqual([r['name'] for r in self.offered({'team-31'}).rows], ['billing'])
        self.assertEqual(self.offered(set()).rows, [])
        self.assertEqual(self.offered({'999'}).rows, [])

    def test_unusable_or_none_is_not_offered(self):
        with mock.patch('devtools.credresolve.team.team_databases', return_value={}):
            self.assertEqual(self.offered().rows, [])
            self.assertFalse(chat_sources.has_any(self.project))
        self.assertNotIn('broken', [r['name'] for r in self.offered().rows])


class AgentsQueryTheTeamsDatabaseReadOnly(DatabaseCase):
    def setUp(self):
        super().setUp()
        _signed_in(self)

    def test_the_card_lists_it_as_a_read_only_database_of_the_server(self):
        got = {r['name']: r for r in self.card()}
        self.assertEqual(
            {k: got['billing'][k] for k in ('id', 'database', 'host', 'mark', 'problem')},
            {'id': 'team-31', 'database': True, 'host': 'Acme’s Varic server', 'mark': 'postgres',
             'problem': ''},
        )  # fmt: skip
        r = self.patch({'ids': ['team-31'], 'change': ['team-31']})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['sources'], {'ids': ['team-31'], 'change': []})

    def test_a_query_goes_to_the_server_and_an_unticked_one_is_not_asked(self):
        server = _serve(self, _Resp(200, ROWS))
        spec = self.spec()
        self.assertIn('billing', spec['agent']['instructions'])
        got = self.call('query_database', connection='billing', sql='select count(*) as n from t')
        self.assertIn('billing — 1 row', got['text'])
        self.assertEqual(len(server.calls), 1)
        self.patch({'ids': [self.db.id], 'change': []})
        spec = self.spec()
        self.assertNotIn('billing', spec['agent']['instructions'])
        got = self.call('query_database', connection='billing', sql='select 1')
        self.assertIn('billing is not a database this turn can query', got['text'])
        self.assertEqual(len(server.calls), 1)


class AnUnreadableTeamListKeepsWhatWasTicked(DatabaseCase):
    """Offline, expired or signed out, the team's list is unknown, not empty: a save or a detach
    then must not drop a team database the agent ticked."""

    def setUp(self):
        super().setUp()
        _signed_in(self)
        self.both = {'ids': sorted([str(self.db.id), 'team-31']), 'change': []}
        self.assertEqual(
            self.patch({'ids': ['team-31', self.db.id], 'change': []}).json()['sources'], self.both
        )

    def stored(self):
        from devtools.models import Agent

        return Agent.objects.get(pk=self.agent['id']).sources

    def test_a_save_while_offline_keeps_it_and_an_untick_still_drops_it(self):
        _offline(self)
        r = self.patch({'ids': ['team-31', self.db.id], 'change': []})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['sources'], self.both)
        r = self.patch({'ids': [self.db.id], 'change': []})
        self.assertEqual(r.json()['sources'], {'ids': [str(self.db.id)], 'change': []})
        self.assertEqual(self.patch({'ids': ['team-31'], 'change': []}).status_code, 400)

    def test_a_save_while_live_drops_one_the_team_removed(self):
        _signed_in(self, {**LISTED, 'items': LISTED['items'][1:]})
        r = self.patch({'ids': ['team-31', self.db.id], 'change': []})
        self.assertEqual(r.json()['sources'], {'ids': [str(self.db.id)], 'change': []})

    def detach(self, link):
        from django.test import override_settings

        from devtools import agents, team_link
        from devtools.models import Agent, Project

        Agent.objects.filter(pk=self.agent['id']).update(cloud_workspace_id=7)
        links = {7: link}  # the agent's workspace; the one the page shows (None) has no pass
        with (
            override_settings(VARIC_HOST_TOKEN='t' * 40),
            mock.patch.multiple(team_resolve, **REAL),  # the real lookup, via `team_link.of`
            mock.patch.object(team_link, 'of', lambda tag: links.get(tag)),
        ):
            agents.leave_project(Project.objects.get(pk=self.project.id), 'detach')
        return self.stored()['ids']

    def test_detach_reads_the_agents_own_workspace(self):
        from devtools import team_link

        link = team_link.Link(7, 'Acme', token=PASS, databases={**LISTED})
        self.assertEqual(self.detach(link), ['team-31'])

    def test_detach_while_its_pass_is_not_live_keeps_it(self):
        from devtools import team_link

        self.assertEqual(self.detach(team_link.Link(7, 'Acme', reason='expired')), ['team-31'])


class ThePageListsThem(TestCase):
    def test_the_picker_reads_id_name_and_engine_never_the_pass(self):
        from devtools import team_link
        from devtools.api import this_computer

        _signed_in(self)
        link = team_link.Link(7, 'Acme', token=PASS)
        with mock.patch.object(team_link, 'current', return_value=link):
            team = this_computer.status()['team']
        self.assertEqual(
            team['databases'], [{'id': 'team-31', 'name': 'billing', 'engine': 'postgres'}]
        )
        self.assertNotIn(PASS, str(team))
