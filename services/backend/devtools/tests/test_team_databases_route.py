"""A member's desktop queries the team's SQL databases through the Varic server
(`boxlink/database_read`): the pass lists them with no secret, the team pass opens the route as it
opens the model proxy, only a database of the pass's workspace that is switched on is run, and the
statement runs on the owned engine's read-only path. The password never leaves the server.

Only the DRIVER is faked (`_fakes.FakePostgres`); nothing leaves this process.

    infra/scripts/backend_tests.sh devtools.tests.test_team_databases_route
"""

import json
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.utils import timezone

from agentbuilder.models import Connection
from credentials_core import VALIDATION_ERROR
from devtools import llm_tokens, team_databases, team_pass
from devtools.factories import mkproject, workspace_for
from devtools.models import HostWork, JobLlmToken, WorkspaceMembership
from integrations.database import postgres
from integrations.database._fakes import Conn, Cursor, FakePostgres, resolving

from .test_llm_proxy_member import MemberPassTestCase

PASSWORD = 'hunter2-SECRET'
CFG = {'engine': 'postgres', 'host': 'db.example', 'port': '5433', 'database': 'app', 'user': 'ro'}
READ = '/llm/databases/read'


def _database(workspace, owner, name='billing', **over):
    row = Connection(workspace=workspace, owner=owner, integration='database', name=name,
                     public_config=CFG, **over)  # fmt: skip
    row.secret_config = {'password': PASSWORD}
    row.save()
    return row


class _Route(MemberPassTestCase):
    def setUp(self):
        super().setUp()
        self.project = mkproject(name='P', owner=self.user)
        self.db = _database(self.ws, self.user)
        self.conn = Conn(Cursor())
        self.driver = FakePostgres(self.conn)
        for p in (mock.patch.object(postgres, '_driver', lambda: self.driver), resolving()):
            p.start()
            self.addCleanup(p.stop)

    def read(self, sql='select id, name from users', cid=None, token=None, **body):
        return self.http.post(
            READ,
            headers={'authorization': f'Bearer {token or self.token}'},
            content=json.dumps({'connection_id': cid or self.db.id, 'sql': sql, **body}),
        )

    def words(self, got):
        return got.json()['error']['message']


class TheListingCarriesNoSecret(_Route):
    def test_the_pass_lists_name_id_engine_and_usable_never_the_password_or_host(self):
        Connection.objects.create(workspace=self.ws, owner=self.user, integration='database',
                                  name='parked', public_config=CFG, enabled=False)  # fmt: skip
        # A project's database is not the team's.
        _database(self.ws, self.user, name='mine', project=self.project)
        minted = team_pass.mint(self.user, self.ws)
        listed = minted['databases']
        self.assertEqual(
            listed['items'],
            [{'connection_id': self.db.id, 'name': 'billing', 'engine': 'postgres',
              'usable': True, 'state': listed['items'][0]['state']}],
        )  # fmt: skip
        self.assertTrue(listed['url'].endswith(READ))
        said = json.dumps(listed)
        for secret in (PASSWORD, 'db.example', '5433', 'ro'):
            self.assertNotIn(secret, said.replace(READ, ''))
        self.assertEqual(team_databases.rev(self.ws), listed['rev'])
        self.assertEqual(team_databases.revs([self.ws.id]), {self.ws.id: listed['rev']})
        # The workspace list carries the same string, so the desktop sees it move.
        self.client.force_login(self.user)
        listed_ws = self.client.get('/api/devtools/workspaces/').json()
        (mine,) = [w for w in listed_ws if w['id'] == self.ws.id]
        self.assertEqual(mine['databases_rev'], listed['rev'])
        self.db.name = 'billing-eu'
        self.db.save()
        self.assertNotEqual(team_databases.rev(self.ws), listed['rev'])

    def test_none_is_an_empty_listing_and_no_rev(self):
        self.db.delete()
        self.assertEqual(team_databases.listing(self.ws), {})
        self.assertEqual(team_databases.revs([self.ws.id]), {})


class AMemberQueriesTheTeamsDatabase(_Route):
    def test_rows_come_back_read_only_and_the_password_stays_here(self):
        got = self.read()
        self.assertEqual(got.status_code, 200, got.content)
        self.assertEqual(got.json(), {'rows': [{'id': 1, 'name': 'a'}, {'id': 2, 'name': 'b'}],
                                      'read_only': True})  # fmt: skip
        self.assertEqual(self.conn.commits, 0)
        self.assertEqual(self.conn.rollbacks, 1)
        self.assertEqual(self.driver.connect_kwargs['password'], PASSWORD)
        self.assertNotIn(PASSWORD, got.text)
        self.assertEqual(got.headers['cache-control'], 'no-store')

    def test_a_refusal_of_the_database_is_a_sentence(self):
        with mock.patch.object(team_databases, 'fetch', return_value={'error': 'boom: refused'}):
            got = self.read()
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.json(), {'error': 'boom: refused'})

    def test_the_limit_never_passes_the_tools_cap(self):
        with mock.patch('integrations.database.live.LiveDatabaseBackend.fetch',
                        return_value={'rows': [], 'read_only': True}) as fetch:  # fmt: skip
            self.read(limit=10_000)
        self.assertEqual(fetch.call_args.kwargs, {'read_only': True, 'limit': 200})

    def test_the_bucket_is_the_members(self):
        self.read()
        self.assertEqual(self.buckets, [f'llmproxy:bucket:m{self.user.id}:w{self.ws.id}'])
        self.redis.wait_ms = 3000
        self.assertEqual(self.read().status_code, 429)


class WhoAndWhatIsRefused(_Route):
    def test_another_workspaces_database_is_not_run(self):
        other = User.objects.create(username='other')
        theirs = _database(workspace_for(other), other, name='theirs')
        got = self.read(cid=theirs.id)
        self.assertEqual(got.status_code, 404)
        self.assertIn(
            f'Connection {theirs.id} is not a database of this workspace', self.words(got)
        )
        self.assertIsNone(self.driver.connect_kwargs)

    def test_a_switched_off_or_unusable_one_is_not_run(self):
        Connection.objects.filter(pk=self.db.pk).update(enabled=False)
        self.assertEqual(self.read().status_code, 404)
        Connection.objects.filter(pk=self.db.pk).update(
            enabled=True, public_config={**CFG, VALIDATION_ERROR: 'password refused'}
        )
        got = self.read()
        self.assertEqual(got.status_code, 409)
        self.assertIn('billing is invalid', self.words(got))
        self.assertIsNone(self.driver.connect_kwargs)

    def test_a_projects_database_is_not_the_teams(self):
        mine = _database(self.ws, self.user, name='mine', project=self.project)
        self.assertEqual(self.read(cid=mine.id).status_code, 404)

    def test_an_unknown_expired_revoked_or_left_pass_is_401(self):
        self.assertEqual(self.read(token='vmp_' + 'x' * 43).status_code, 401)
        JobLlmToken.objects.update(expires_at=timezone.now())
        self.assertIn('Sign in to your Varic server again', self.words(self.read()))
        JobLlmToken.objects.update(expires_at=timezone.now() + timedelta(hours=1))
        WorkspaceMembership.objects.filter(user=self.user).update(
            status=WorkspaceMembership.Status.SUSPENDED
        )
        self.assertEqual(self.words(self.read()), 'You are no longer in this workspace.')
        self.assertIsNone(self.driver.connect_kwargs)

    def test_a_job_token_does_not_open_it(self):
        work = HostWork.objects.create(project=self.project, workspace=self.ws,
                                       kind=HostWork.Kind.TICKETS)  # fmt: skip
        self.assertEqual(self.read(token=llm_tokens.mint(work, ['anthropic'])).status_code, 403)

    def test_a_body_that_is_not_one_query_is_400(self):
        for body in ({'connection_id': self.db.id}, {'connection_id': str(self.db.id), 'sql': 'x'},
                     {'connection_id': True, 'sql': 'x'}, {'connection_id': self.db.id, 'sql': ' '},
                     {'connection_id': self.db.id, 'sql': 'x', 'limit': 'all'}):  # fmt: skip
            got = self.http.post(READ, headers={'authorization': f'Bearer {self.token}'},
                                 content=json.dumps(body))  # fmt: skip
            self.assertEqual(got.status_code, 400, body)
        self.assertIsNone(self.driver.connect_kwargs)
