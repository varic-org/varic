"""Who decides who may use a connection, through the routes: reading and setting access, what a
member who may not use a limited connection is shown of it, and every route that changes or
dials through one refusing them.

    infra/scripts/backend_tests.sh agentbuilder.tests.test_connection_access_routes
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh \
        agentbuilder.tests.test_connection_access_routes
"""

from urllib.parse import parse_qs, urlsplit

from django.contrib.auth.models import User
from django.test import TestCase, tag

from credentials_core.conflict import CONFLICT, CONFLICT_WINNER_ID
from devtools import connection_scope, trackers
from devtools.factories import workspace_for
from devtools.models import WorkspaceMembership

from ..mcp_oauth.signin_harness import SignInCase
from ..models import Connection, ConnectionGrant
from .test_workspace_connections import BASE, Case, _member

Role, Status = WorkspaceMembership.Role, WorkspaceMembership.Status
EVERYONE, RESTRICTED = Connection.Access.EVERYONE, Connection.Access.RESTRICTED
DB = {'engine': 'postgres', 'host': 'db.example.com', 'port': '5432', 'database': 'payroll',
      'user': 'reader'}  # fmt: skip
MCP = {'url': 'https://mcp.example.com/sse', 'preset': 'sentry'}


class People(Case):
    """O owns the workspace; C connected the rows; A is granted the limited one; B is not."""

    def setUp(self):
        super().setUp()
        self.o = self.user
        self.admin = _member(self.ws, 'admin', Role.ADMIN)
        self.c, self.a, self.b = (_member(self.ws, n) for n in ('c', 'a', 'b'))
        self.s = _member(self.ws, 's')
        WorkspaceMembership.objects.filter(user=self.s).update(status=Status.SUSPENDED)
        self.x = User.objects.create_user('x', 'x@t.com', 'pw')
        workspace_for(self.x)
        self.db = self.made('database', 'Payroll', DB, {'password': 'pw'})
        self.src = self.made('mcp', 'Errors', MCP, {'token': 't'})
        self.open = self.made('database', 'Open', DB, {'password': 'pw'})
        for row in (self.db, self.src):
            Connection.objects.filter(pk=row.pk).update(access=RESTRICTED)
            ConnectionGrant.objects.create(connection=row, membership=self.of(self.a))

    def made(self, integration, name, public, secrets=None):
        row = Connection(owner=self.c, workspace=self.ws, integration=integration, name=name,
                         public_config=dict(public))  # fmt: skip
        row.secret_config = secrets or {}
        row.save()
        return row

    def of(self, user):
        return WorkspaceMembership.objects.get(workspace=self.ws, user=user)

    def url(self, row, tail=''):
        return f'{BASE}{row.pk}/{tail}'

    def read(self, user, row):
        self.client.force_login(user)
        return self.client.get(self.url(row, 'access/'))

    def set(self, user, row, access, *users):
        self.client.force_login(user)
        return self.put(self.url(row, 'access/'), {'access': access, 'user_ids': [u.id for u in users]})  # fmt: skip

    def body(self, user, row, body):
        self.client.force_login(user)
        return self.put(self.url(row, 'access/'), body)

    def granted(self, row):
        return set(row.grants.values_list('membership__user__username', flat=True))


@tag('desktop')
class ReadingAccess(People):
    def test_whoever_decides_is_sent_who_it_is_given_to_and_who_always_may(self):
        for user in (self.o, self.admin):
            got = self.read(user, self.db).json()
            self.assertEqual((got['access'], got['can_manage_access'], got['refusal']),
                             ('restricted', True, None))  # fmt: skip
            self.assertEqual(got['members'], [{
                'kind': 'member', 'user_id': self.a.id, 'username': 'a', 'email': 'a@t.com',
                'status': 'active',
            }], user.username)  # fmt: skip
            self.assertEqual(got['always'], [
                {'user_id': self.o.id, 'username': 'own', 'email': 'own@t.com', 'role': 'owner'},
                {'user_id': self.admin.id, 'username': 'admin', 'email': 'admin@t.com', 'role': 'admin'},
            ])  # fmt: skip

    def test_another_member_learns_only_whether_they_may_use_it(self):
        for user, may in ((self.a, True), (self.b, False), (self.c, False)):
            got = self.read(user, self.db).json()
            self.assertEqual(got, {'access': 'restricted', 'can_use': may, 'refusal': None,
                                   'can_manage_access': False, 'members': [], 'always': [],
                                   'agents': []})  # fmt: skip

    def test_a_grantee_suspended_since_is_still_listed_as_that(self):
        WorkspaceMembership.objects.filter(user=self.a).update(status=Status.SUSPENDED)
        got = self.read(self.o, self.db).json()
        self.assertEqual([(m['username'], m['status']) for m in got['members']], [('a', 'suspended')])  # fmt: skip

    def test_a_manager_is_told_why_it_cannot_be_restricted(self):
        jira = trackers.tracker_for('jira')
        row = self.made('mcp', 'Jira', {'url': 'https://mcp.example.com/jira', 'preset': jira.preset})  # fmt: skip
        got = self.read(self.o, row).json()
        self.assertEqual(got['can_manage_access'], True)
        self.assertIn('tracker this workspace files and reads tickets with', got['refusal'])
        self.assertIsNone(self.read(self.b, row).json()['refusal'])
        account = self.read(self.o, self.made('github', 'GitHub', {})).json()
        self.assertEqual(account['can_manage_access'], False)
        self.assertIn('Only a source or a database', account['refusal'])
        self.assertIsNone(self.read(self.o, self.open).json()['refusal'])

    def test_nobody_outside_the_workspace_finds_it(self):
        for user in (self.x, self.s):
            self.assertEqual(self.read(user, self.db).status_code, 404, user.username)
            self.assertEqual(self.set(user, self.db, EVERYONE).status_code, 404, user.username)


@tag('desktop')
class SettingAccess(People):
    def test_the_set_sent_replaces_the_one_before_and_names_who_gave_it(self):
        r = self.set(self.o, self.db, RESTRICTED, self.b, self.c)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.granted(self.db), {'b', 'c'})
        self.assertEqual({m['username'] for m in r.json()['members']}, {'b', 'c'})
        self.assertNotIn('membership_id', r.json()['members'][0])
        self.assertEqual(set(self.db.grants.values_list('granted_by', flat=True)), {self.o.id})
        self.assertFalse(connection_scope.may_use(self.a, self.db))
        self.assertTrue(connection_scope.may_use(self.b, self.db))

    def test_opening_it_to_everyone(self):
        r = self.set(self.admin, self.db, EVERYONE)
        self.assertEqual((r.status_code, r.json()['access'], r.json()['members']), (200, 'everyone', []))  # fmt: skip
        self.db.refresh_from_db()
        self.assertEqual((self.db.access, self.granted(self.db)), (EVERYONE, set()))
        self.assertTrue(connection_scope.may_use(self.b, self.db))

    def test_only_an_owner_an_admin_or_its_creator_may(self):
        for user in (self.a, self.b):
            r = self.set(user, self.open, RESTRICTED, user)
            self.assertEqual(r.status_code, 403, user.username)
        self.open.refresh_from_db()
        self.assertEqual((self.open.access, self.granted(self.open)), (EVERYONE, set()))
        for user in (self.o, self.admin, self.c):
            self.assertEqual(self.set(user, self.open, EVERYONE).status_code, 200, user.username)

    def test_a_creator_who_restricts_keeps_their_own_use(self):
        r = self.set(self.c, self.open, RESTRICTED, self.a)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.granted(self.open), {'a', 'c'})
        self.assertTrue(r.json()['can_use'])
        self.assertEqual(self.set(self.c, self.open, RESTRICTED).json()['can_use'], True)
        self.assertEqual(self.granted(self.open), {'c'})

    def test_its_creator_decides_only_while_they_may_use_it(self):
        self.assertEqual(self.set(self.c, self.db, RESTRICTED, self.c).status_code, 403)
        self.assertEqual(self.set(self.o, self.db, RESTRICTED, self.a, self.c).status_code, 200)
        got = self.read(self.c, self.db).json()
        self.assertEqual((got['can_manage_access'], len(got['members'])), (True, 2))
        self.assertEqual(self.set(self.c, self.db, RESTRICTED, self.b).status_code, 200)
        self.assertEqual(self.granted(self.db), {'b', 'c'})

    def test_an_admin_taking_the_creators_grant_away_sticks(self):
        self.assertEqual(self.set(self.c, self.open, RESTRICTED, self.a).status_code, 200)
        self.assertEqual(self.set(self.admin, self.open, RESTRICTED, self.a).status_code, 200)
        self.assertEqual(self.granted(self.open), {'a'})
        for access, users in ((RESTRICTED, (self.c,)), (EVERYONE, ())):
            self.assertEqual(self.set(self.c, self.open, access, *users).status_code, 403)
        got = self.read(self.c, self.open).json()
        self.assertEqual((got['can_use'], got['can_manage_access'], got['members'], got['always']),
                         (False, False, [], []))  # fmt: skip
        self.assertEqual(self.granted(self.open), {'a'})

    def test_a_set_left_out_stays_as_it_is(self):
        r = self.body(self.o, self.db, {'access': RESTRICTED})
        self.assertEqual((r.status_code, self.granted(self.db)), (200, {'a'}))
        r = self.body(self.c, self.open, {'access': RESTRICTED})
        self.assertEqual((r.status_code, self.granted(self.open)), (200, {'c'}))
        r = self.body(self.o, self.db, {'access': EVERYONE})
        self.assertEqual((r.status_code, self.granted(self.db)), (200, set()))

    def test_opening_it_keeps_no_grant_whoever_was_named(self):
        r = self.set(self.o, self.db, EVERYONE, self.a, self.b)
        self.assertEqual((r.status_code, r.json()['members']), (200, []))
        self.assertEqual(self.granted(self.db), set())
        self.assertEqual(self.set(self.o, self.db, RESTRICTED).json()['members'], [])

    def test_a_grantee_suspended_since_does_not_block_a_save_and_stays_until_left_out(self):
        WorkspaceMembership.objects.filter(user=self.a).update(status=Status.SUSPENDED)
        r = self.set(self.o, self.db, RESTRICTED, self.a, self.b)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.granted(self.db), {'a', 'b'})
        self.assertFalse(connection_scope.may_use(self.a, self.db))
        self.assertEqual(self.set(self.o, self.open, RESTRICTED, self.a).status_code, 400)
        self.assertEqual(self.set(self.o, self.db, RESTRICTED, self.b).status_code, 200)
        self.assertEqual(self.set(self.o, self.db, RESTRICTED, self.a, self.b).status_code, 400)
        self.assertEqual(self.granted(self.db), {'b'})

    def test_an_admin_who_restricts_is_given_no_grant(self):
        for user in (self.o, self.admin):
            r = self.set(user, self.open, RESTRICTED)
            self.assertEqual((r.json()['can_use'], self.granted(self.open)), (True, set()))

    def test_only_active_members_of_its_workspace_can_be_given_it(self):
        for stranger in (self.s, self.x):
            r = self.set(self.o, self.db, RESTRICTED, self.b, stranger)
            self.assertEqual(r.status_code, 400, r.content)
            self.assertNotIn(str(stranger.id), r.json()['detail'])
            self.assertEqual(self.granted(self.db), {'a'})

    def test_an_unknown_access_is_refused(self):
        r = self.set(self.o, self.db, 'admins')
        self.assertEqual(r.status_code, 400, r.content)
        self.db.refresh_from_db()
        self.assertEqual(self.db.access, RESTRICTED)


@tag('desktop')
class WhatCannotBeRestricted(People):
    def test_a_connection_varic_itself_reads_cannot(self):
        for integration in ('github', 'slack', 'anthropic'):
            row = self.made(integration, integration, {})
            r = self.set(self.o, row, RESTRICTED, self.a)
            self.assertEqual(r.status_code, 400, integration)
            self.assertIn('Only a source or a database', r.json()['detail'])
            row.refresh_from_db()
            self.assertEqual((row.access, self.granted(row)), (EVERYONE, set()))
            self.assertEqual(self.set(self.o, row, EVERYONE).status_code, 200)

    def test_the_source_serving_as_the_workspaces_tracker_cannot(self):
        jira = trackers.tracker_for('jira')
        row = self.made('mcp', 'Jira', {'url': 'https://mcp.example.com/jira', 'preset': jira.preset})  # fmt: skip
        self.ws.issue_tracker = 'jira'
        self.ws.save(update_fields=['issue_tracker'])
        r = self.set(self.o, row, RESTRICTED, self.a)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('tracker this workspace files and reads tickets with', r.json()['detail'])
        row.refresh_from_db()
        self.assertEqual(row.access, EVERYONE)
        self.assertEqual(self.set(self.o, self.src, RESTRICTED, self.a).status_code, 200)

    def test_a_limited_source_is_named_as_that_when_picked_as_the_tracker(self):
        jira, linear = trackers.tracker_for('jira'), trackers.tracker_for('linear')
        row = self.made('mcp', 'Jira', {'url': 'https://mcp.example.com/jira', 'preset': jira.preset})  # fmt: skip
        self.made('mcp', 'Linear', {'url': 'https://mcp.example.com/linear', 'preset': linear.preset})  # fmt: skip
        self.assertEqual(self.set(self.o, row, RESTRICTED, self.a).status_code, 200)
        with self.assertRaisesMessage(Exception, 'limited to chosen people'):
            trackers.validate_choice(self.ws, 'jira', 'UF')
        self.client.force_login(self.o)
        r = self.post(f'/api/devtools/issue-tracker/?project_id={self.one.id}', {'tracker': 'jira', 'scope': 'UF'})  # fmt: skip
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn('limited to chosen people', r.json()['detail'])
        self.assertEqual(trackers.validate_choice(self.ws, 'linear', 'ENG'), ('linear', 'ENG'))


@tag('desktop')
class TheListHidesWhatACallerMayNotUse(People):
    def rows(self, user):
        self.client.force_login(user)
        return {r['name']: r for r in self.client.get(BASE, {'workspace_id': self.ws.id}).json()}

    def test_a_member_without_a_grant_sees_it_is_there_and_nothing_of_it(self):
        rows = self.rows(self.b)
        db, src = rows['Payroll'], rows['Errors']
        for row in (db, src):
            self.assertEqual((row['access'], row['can_use'], row['can_manage_access']),
                             ('restricted', False, False))  # fmt: skip
            self.assertEqual(row['secret_keys'], [])
            for key in ('id', 'name', 'integration', 'state', 'enabled'):
                self.assertIn(key, row)
        self.assertEqual(db['public_config'], {'engine': 'postgres'})
        for key in ('host', 'port', 'database', 'user'):
            self.assertNotIn(key, db['public_config'])
        self.assertEqual(src['public_config'], {'preset': 'sentry'})
        self.assertNotIn('url', src['public_config'])
        self.assertNotIn('db.example.com', str(db))
        self.assertNotIn('mcp.example.com', str(src))

    def test_an_open_one_is_whole_for_everybody(self):
        row = self.rows(self.b)['Open']
        self.assertEqual((row['access'], row['can_use']), ('everyone', True))
        self.assertEqual(row['public_config']['host'], 'db.example.com')
        self.assertEqual(row['secret_keys'], ['password'])

    def test_whoever_may_use_it_is_sent_it_whole(self):
        for user, manages in ((self.a, False), (self.o, True), (self.admin, True)):
            row = self.rows(user)['Payroll']
            self.assertEqual((row['can_use'], row['can_manage_access']), (True, manages))
            self.assertEqual(row['public_config']['host'], 'db.example.com', user.username)
            self.assertEqual(row['secret_keys'], ['password'])

    def test_its_creator_without_a_grant_neither_decides_nor_is_sent_it(self):
        row = self.rows(self.c)['Payroll']
        self.assertEqual((row['can_use'], row['can_manage_access']), (False, False))
        self.assertNotIn('host', row['public_config'])
        self.assertEqual(self.rows(self.c)['Open']['can_manage_access'], True)

    def test_every_row_says_its_kind_whole_or_not(self):
        self.made('github', 'GitHub', {'url': 'https://ghe.example.com'})
        self.made('anthropic', 'Claude', {})
        for user in (self.b, self.o):
            rows = self.rows(user)
            kinds = {n: rows[n]['kind'] for n in ('Payroll', 'Errors', 'Open', 'GitHub', 'Claude')}
            self.assertEqual(kinds, {'Payroll': 'database', 'Errors': 'source', 'Open': 'database',
                                     'GitHub': '', 'Claude': ''}, user.username)  # fmt: skip
        self.assertEqual([rows[n]['can_manage_access'] for n in ('GitHub', 'Claude', 'Open')],
                         [False, False, True])  # fmt: skip


@tag('desktop')
class ChangingOrDialingALimitedConnection(People):
    def calls(self, row):
        """Every route that changes `row` or dials through it, named, as `() -> response`."""
        body = {'integration': row.integration, 'name': row.name, 'public_config': row.public_config}  # fmt: skip
        query = {'project_id': self.one.id, 'connection_id': row.pk, 'prompt': ''}
        return {
            'update': lambda: self.put(self.url(row), body),
            'enabled': lambda: self.post(self.url(row, 'enabled/'), {'enabled': False}),
            'validate': lambda: self.post(self.url(row, 'validate/'), {}),
            'resolve-conflict': lambda: self.post(
                self.url(row, 'resolve-conflict/'), {'winner_id': row.pk}
            ),  # fmt: skip
            'generate-query': lambda: self.post('/api/agent/workflow/generate-query/', query),
            'oauth start': lambda: self.post(f'{BASE}oauth/start/', {'conn_id': row.pk}),
            'oauth status': lambda: self.client.get(self.url(row, 'oauth/status/')),
            'oauth disconnect': lambda: self.post(self.url(row, 'oauth/disconnect/'), {}),
            'oauth cancel': lambda: self.post(self.url(row, 'oauth/cancel/'), {}),
            'delete': lambda: self.client.delete(self.url(row)),
        }

    def refused(self, response):
        return response.status_code == 404 and response.json()['detail'] == 'Connection not found'

    def test_a_member_without_a_grant_is_refused_on_every_one(self):
        self.client.force_login(self.b)
        for row in (self.db, self.src):
            for name, call in self.calls(row).items():
                self.assertTrue(self.refused(call()), f'{name} {row.name}')
            kept = Connection.objects.get(pk=row.pk)
            self.assertEqual((kept.enabled, kept.public_config, kept.secret_config),
                             (True, row.public_config, row.secret_config))  # fmt: skip

    def test_the_creator_without_a_grant_is_refused_too(self):
        self.client.force_login(self.c)
        for name, call in self.calls(self.db).items():
            self.assertTrue(self.refused(call()), name)

    def test_the_same_member_is_let_through_on_an_open_one(self):
        self.client.force_login(self.b)
        for name, call in self.calls(self.open).items():
            self.assertFalse(self.refused(r := call()), f'{name} {r.status_code} {r.content[:200]}')
        self.assertFalse(Connection.objects.filter(pk=self.open.pk).exists())

    def test_whoever_may_use_it_is_let_through(self):
        for user in (self.a, self.admin, self.o):
            self.client.force_login(user)
            for name, call in self.calls(self.db).items():
                if name != 'delete':
                    self.assertFalse(self.refused(call()), f'{name} {user.username}')

    def test_resolving_a_conflict_never_deletes_a_limited_one_for_them(self):
        Connection.objects.filter(pk=self.open.pk).update(
            public_config={**DB, CONFLICT: True, CONFLICT_WINNER_ID: self.db.pk}
        )
        self.client.force_login(self.b)
        r = self.post(self.url(self.open, 'resolve-conflict/'), {'winner_id': self.open.pk})
        self.assertEqual(r.status_code, 404, r.content)
        self.assertTrue(Connection.objects.filter(pk=self.db.pk).exists())


class ALocalWorkspacesOwner(Case):
    """One person, no team: nothing about access is in their way."""

    @tag('desktop')
    def test_can_do_everything(self):
        made = self.create(integration='database', name='Mine', public_config=DB)
        self.assertEqual((made['access'], made['can_use'], made['can_manage_access']),
                         ('everyone', True, True))  # fmt: skip
        url = f'{BASE}{made["id"]}/'
        r = self.put(f'{url}access/', {'access': RESTRICTED, 'user_ids': []})
        got = r.json()
        self.assertEqual((got['access'], got['can_use'], got['can_manage_access'], got['members']),
                         ('restricted', True, True, []))  # fmt: skip
        self.assertEqual([a['username'] for a in got['always']], ['own'])
        row = next(r for r in self.client.get(BASE).json() if r['id'] == made['id'])
        self.assertEqual((row['can_use'], row['public_config']['host']), (True, 'db.example.com'))
        body = {'integration': 'database', 'name': 'Renamed', 'public_config': DB}
        self.assertEqual(self.put(url, body).json()['name'], 'Renamed')
        self.assertEqual(self.post(f'{url}enabled/', {'enabled': False}).json()['enabled'], False)
        self.assertEqual(self.put(f'{url}access/', {'access': EVERYONE}).json()['access'], 'everyone')  # fmt: skip
        self.assertEqual(self.client.delete(url).status_code, 200)


@tag('desktop')
class SigningInToALimitedSource(SignInCase, TestCase):
    """A member without a grant can neither start nor finish a sign-in on it."""

    def setUp(self):
        super().setUp()
        self.conn = Connection.objects.get(id=self.start(preset_id='sentry').json()['conn_id'])
        self.a, self.b = (_member(self.workspace, n) for n in ('a', 'b'))
        self.cb = '/api/agent/workflow/connections/oauth/callback/'

    def restrict(self):
        Connection.objects.filter(pk=self.conn.pk).update(access=RESTRICTED)
        ConnectionGrant.objects.create(
            connection=self.conn,
            membership=WorkspaceMembership.objects.get(workspace=self.workspace, user=self.a),
        )

    def begun(self, user):
        self.client.force_login(user)
        r = self.start(conn_id=self.conn.id)
        self.assertEqual(r.status_code, 200, r.content)
        return parse_qs(urlsplit(r.json()['authorize_url']).query)['state'][0]

    def back(self, state):
        return self.client.get(self.cb, {'state': state, 'iss': 'https://mcp.sentry.dev', 'code': 'c1'})  # fmt: skip

    def signed_in(self):
        return 'oauth' in Connection.objects.get(pk=self.conn.pk).secret_config

    def test_starting_is_refused_without_a_grant_and_allowed_with_one(self):
        self.restrict()
        self.client.force_login(self.b)
        self.assertEqual(self.start(conn_id=self.conn.id).status_code, 404)
        self.begun(self.a)
        self.begun(self.user)

    def test_a_sign_in_begun_before_it_was_limited_cannot_finish(self):
        state = self.begun(self.b)
        self.restrict()
        self.assertIn('signin=error', self.back(state)['Location'])
        self.assertFalse(self.signed_in())

    def test_a_granted_member_finishes(self):
        self.restrict()
        resp = self.back(self.begun(self.a))
        self.assertNotIn('signin=error', resp['Location'])
        self.assertTrue(self.signed_in())

    def test_anyone_finishes_on_an_open_one(self):
        resp = self.back(self.begun(self.b))
        self.assertNotIn('signin=error', resp['Location'])
        self.assertTrue(self.signed_in())
