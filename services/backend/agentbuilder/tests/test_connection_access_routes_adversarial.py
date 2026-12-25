"""Attacks on who decides who may use a connection, through the routes: people who stopped
counting, bodies no screen sends, kinds that must stay open, the tracker rule taken the long
way round, and what a member without a grant is sent.

    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh \
        agentbuilder.tests.test_connection_access_routes_adversarial
"""

from urllib.parse import parse_qs, urlsplit

from django.test import TestCase, tag

from credentials_core import INTEGRATIONS
from credentials_core.provenance import AUTH, OAUTH
from devtools import connection_scope, trackers
from devtools.factories import workspace_for
from devtools.models import WorkspaceMembership

from ..mcp_oauth.signin_harness import SignInCase
from ..models import Connection, ConnectionGrant
from .test_connection_access_routes import DB, EVERYONE, MCP, RESTRICTED, People, Status
from .test_workspace_connections import BASE, _member

ADDRESSED = {'url': 'https://addressed.example.com/x'}


class Attack(People):
    def body(self, user, row, body):
        self.client.force_login(user)
        return self.put(self.url(row, 'access/'), body)

    def state(self, row):
        row.refresh_from_db()
        return row.access, self.granted(row)

    def rows(self, user, **params):
        self.client.force_login(user)
        got = self.client.get(BASE, params or {'workspace_id': self.ws.id})
        self.assertEqual(got.status_code, 200, got.content)
        return {r['name']: r for r in got.json()}


@tag('desktop')
class PeopleWhoStoppedCounting(Attack):
    def test_a_suspended_admin_and_a_suspended_creator_find_nothing(self):
        WorkspaceMembership.objects.filter(user__in=(self.admin, self.c)).update(
            status=Status.SUSPENDED
        )
        for user in (self.admin, self.c):
            self.assertEqual(self.read(user, self.db).status_code, 404, user.username)
            self.assertEqual(self.set(user, self.db, EVERYONE).status_code, 404, user.username)
            self.assertEqual(self.set(user, self.db, RESTRICTED, user).status_code, 404)
        self.assertEqual(self.state(self.db), (RESTRICTED, {'a'}))

    def test_a_creator_removed_from_the_workspace_finds_nothing(self):
        self.of(self.c).delete()
        self.assertEqual(self.read(self.c, self.db).status_code, 404)
        self.assertEqual(self.set(self.c, self.db, EVERYONE).status_code, 404)
        self.assertEqual(self.state(self.db), (RESTRICTED, {'a'}))

    def test_a_creator_who_left_leaves_the_owner_able_to_decide(self):
        self.assertEqual(self.set(self.c, self.open, RESTRICTED).status_code, 200)
        self.of(self.c).delete()
        self.assertEqual(self.state(self.open), (RESTRICTED, set()))
        got = self.read(self.o, self.open).json()
        self.assertEqual((got['can_use'], got['can_manage_access']), (True, True))
        self.assertEqual(self.set(self.o, self.open, EVERYONE).status_code, 200)

    def test_an_admin_elsewhere_who_is_a_plain_member_here_does_not_decide(self):
        y = _member(self.ws, 'y')
        workspace_for(y)  # the owner of a workspace of their own
        r = self.set(y, self.db, RESTRICTED, y)
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(self.read(y, self.db).json()['members'], [])
        self.assertEqual(self.state(self.db), (RESTRICTED, {'a'}))

    def test_an_owner_cannot_give_another_workspaces_connection_or_people(self):
        theirs = Connection.objects.create(owner=self.x, workspace=workspace_for(self.x),
                                           integration='database', name='Theirs',
                                           public_config=DB)  # fmt: skip
        self.assertEqual(self.set(self.o, theirs, RESTRICTED, self.o).status_code, 404)
        self.assertEqual(self.read(self.o, theirs).status_code, 404)
        self.assertEqual(self.set(self.x, theirs, RESTRICTED, self.a).status_code, 400)
        self.assertEqual(self.state(theirs), (EVERYONE, set()))

    def test_a_granted_member_is_not_sent_who_else_is_and_cannot_widen_it(self):
        self.assertEqual(self.set(self.o, self.db, RESTRICTED, self.a, self.b).status_code, 200)
        got = self.read(self.a, self.db).json()
        self.assertEqual((got['can_use'], got['members']), (True, []))
        for access, users in ((EVERYONE, ()), (RESTRICTED, (self.a, self.b, self.c))):
            self.assertEqual(self.set(self.a, self.db, access, *users).status_code, 403)
        self.assertEqual(self.state(self.db), (RESTRICTED, {'a', 'b'}))

    def test_a_refusal_says_the_same_for_a_row_that_is_not_there(self):
        self.client.force_login(self.x)
        gone = self.client.get(f'{BASE}999999/access/')
        there = self.client.get(self.url(self.db, 'access/'))
        self.assertEqual((gone.status_code, gone.json()), (there.status_code, there.json()))


@tag('desktop')
class BodiesNoScreenSends(Attack):
    def test_an_id_too_large_for_the_database_is_a_refusal_not_a_crash(self):
        for huge in (2**63, 10**30, -(2**63) - 1):
            r = self.body(self.o, self.db, {'access': RESTRICTED, 'user_ids': [huge]})
            self.assertIn(r.status_code, (400, 422), f'{huge}: {r.status_code} {r.content[:200]}')
        self.assertEqual(self.state(self.db), (RESTRICTED, {'a'}))

    def test_a_connection_id_too_large_for_the_database_is_not_found(self):
        self.client.force_login(self.o)
        for path in (f'{BASE}{2**63}/access/', f'{BASE}{10**30}/access/'):
            self.assertEqual(self.client.get(path).status_code, 404, path)
            r = self.put(path, {'access': EVERYONE})
            self.assertEqual(r.status_code, 404, path)

    def test_ids_that_name_nobody_are_refused_and_nothing_is_written(self):
        for ids in ([0], [-1], [-self.b.id], [self.b.id, 987654]):
            r = self.body(self.o, self.db, {'access': RESTRICTED, 'user_ids': ids})
            self.assertEqual(r.status_code, 400, f'{ids}: {r.content[:200]}')
        r = self.body(self.o, self.db, {'access': EVERYONE, 'user_ids': [987654]})
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(self.state(self.db), (RESTRICTED, {'a'}))

    def test_an_id_that_is_not_a_whole_number_is_refused(self):
        for bad in ('b', None, 1.5, [self.b.id], {'id': self.b.id}):
            r = self.body(self.o, self.db, {'access': RESTRICTED, 'user_ids': [bad]})
            self.assertEqual(r.status_code, 422, f'{bad!r}: {r.status_code}')
        for bad in ('everyone', self.b.id, None, {str(self.b.id): True}):
            r = self.body(self.o, self.db, {'access': RESTRICTED, 'user_ids': bad})
            self.assertEqual(r.status_code, 422, f'{bad!r}: {r.status_code}')
        self.assertEqual(self.state(self.db), (RESTRICTED, {'a'}))

    def test_true_is_not_the_user_whose_id_is_one(self):
        r = self.body(self.o, self.open, {'access': RESTRICTED, 'user_ids': [True]})
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(self.state(self.open), (EVERYONE, set()))

    def test_the_same_id_many_times_is_one_grant(self):
        ids = [self.b.id] * 500 + [self.a.id] * 500
        r = self.body(self.o, self.db, {'access': RESTRICTED, 'user_ids': ids})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(r.json()['members']), 2)
        self.assertEqual(ConnectionGrant.objects.filter(connection=self.db).count(), 2)

    def test_a_very_long_list_of_strangers_is_a_refusal_not_a_crash(self):
        ids = list(range(1_000_000, 1_040_000))
        r = self.body(self.o, self.db, {'access': RESTRICTED, 'user_ids': ids})
        self.assertEqual(r.status_code, 400, f'{r.status_code} {r.content[:200]}')
        self.assertEqual(self.state(self.db), (RESTRICTED, {'a'}))

    def test_access_left_out_or_spelled_another_way_is_refused(self):
        for body in ({}, {'user_ids': [self.b.id]}, {'access': None}):
            self.assertEqual(self.body(self.o, self.db, body).status_code, 422, body)
        for access in ('Restricted', 'EVERYONE', ' everyone', 'everyone ', '', 'restricted\n'):
            r = self.body(self.o, self.db, {'access': access, 'user_ids': [self.b.id]})
            self.assertEqual(r.status_code, 400, repr(access))
        self.assertEqual(self.state(self.db), (RESTRICTED, {'a'}))

    def test_a_refused_set_leaves_the_one_before_whole(self):
        r = self.set(self.o, self.db, EVERYONE, self.b, self.s)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(self.state(self.db), (RESTRICTED, {'a'}))

    def test_opening_it_to_everyone_keeps_no_grant_to_come_back_later(self):
        """Named members sent with "everyone" must not sit there unseen: whoever opens it and
        later limits it by another road would hand them the connection again."""
        r = self.set(self.o, self.db, EVERYONE, self.a, self.b)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.state(self.db), (EVERYONE, set()))

    def test_a_creator_who_limits_it_to_themself_is_granted_once(self):
        for _ in range(2):
            r = self.set(self.c, self.open, RESTRICTED, self.c)
            self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(ConnectionGrant.objects.filter(connection=self.open).count(), 1)
        self.assertEqual(self.state(self.open), (RESTRICTED, {'c'}))

    def test_a_creator_who_opens_it_is_given_no_grant(self):
        ConnectionGrant.objects.create(connection=self.db, membership=self.of(self.c))
        self.assertEqual(self.set(self.c, self.db, EVERYONE).status_code, 200)
        self.assertEqual(self.state(self.db), (EVERYONE, set()))

    def test_a_grant_kept_through_a_new_set_keeps_who_gave_it(self):
        self.assertEqual(self.set(self.admin, self.db, RESTRICTED, self.a, self.b).status_code, 200)
        self.assertEqual(self.set(self.o, self.db, RESTRICTED, self.b).status_code, 200)
        self.assertEqual(self.state(self.db), (RESTRICTED, {'b'}))
        grant = ConnectionGrant.objects.get(connection=self.db)
        self.assertEqual(grant.granted_by_id, self.admin.id)

    def test_a_suspended_members_old_grant_does_not_outlive_a_new_set(self):
        """A grant held by someone suspended since is not in the set an admin sends (they
        cannot be named), so the set that replaces it takes it away: it must not come back
        with them when they are let in again."""
        WorkspaceMembership.objects.filter(user=self.a).update(status=Status.SUSPENDED)
        self.assertEqual(self.set(self.o, self.db, RESTRICTED, self.b).status_code, 200)
        WorkspaceMembership.objects.filter(user=self.a).update(status=Status.ACTIVE)
        self.assertFalse(connection_scope.may_use(self.a, self.db))
        self.assertEqual(self.state(self.db), (RESTRICTED, {'b'}))


@tag('desktop')
class KindsThatStayOpen(Attack):
    #: Every kind Varic reads for itself: the AI accounts, GitHub and Slack.
    KINDS = sorted({*INTEGRATIONS, 'openai', 'github', 'slack'})

    def test_no_kind_but_a_source_or_a_database_is_limited(self):
        for kind in self.KINDS:
            row = self.made(kind, f'plain {kind}', {})
            r = self.set(self.o, row, RESTRICTED, self.a)
            self.assertEqual(r.status_code, 400, f'{kind}: {r.content[:200]}')
            self.assertEqual(self.state(row), (EVERYONE, set()), kind)

    def test_an_address_in_its_details_does_not_make_an_account_a_source(self):
        """GitHub, Slack and an AI account are read by Varic itself, for everyone. A `url`
        among their details must not let one be limited: it would be hidden from, and locked
        against, the members it still acts for."""
        opened = []
        for kind in self.KINDS:
            row = self.made(kind, f'addressed {kind}', ADDRESSED)
            if self.set(self.o, row, RESTRICTED, self.a).status_code != 400:
                opened.append(kind)
        self.assertEqual(opened, [])

    def test_a_member_cannot_close_an_ai_account_they_saved_with_an_address(self):
        """Through the routes alone: a plain member saves the workspace an AI account with a
        `url` beside its key, then limits it to themself. It still acts for everyone, and no
        other member may see what it is, turn it off or remove it."""
        self.client.force_login(self.c)
        made = self.post(BASE, {'integration': 'anthropic', 'name': 'Claude', 'workspace_id': self.ws.id,
                                'public_config': ADDRESSED, 'secrets': {'api_key': 'sk-ant-x'}})  # fmt: skip
        self.assertEqual(made.status_code, 200, made.content)
        row = Connection.objects.get(pk=made.json()['id'])
        limited = self.set(self.c, row, RESTRICTED)
        sent = self.rows(self.b)['Claude']
        removed = self.client.delete(self.url(row))
        self.assertEqual(
            (limited.status_code, sent['acts'], sent['can_use'], removed.status_code),
            (400, True, True, 200),
        )


@tag('desktop')
class TheTrackerRule(Attack):
    def setUp(self):
        super().setUp()
        self.jira = trackers.tracker_for('jira')
        self.linear = trackers.tracker_for('linear')

    def source(self, t, name, **public):
        url = f'https://mcp.example.com/{name.lower().replace(" ", "-")}'
        return self.made('mcp', name, {'url': url, 'preset': t.preset, **public})

    def pick(self, tracker):
        self.ws.issue_tracker = tracker
        self.ws.save(update_fields=['issue_tracker'])

    def effective(self):
        t = trackers.effective(None, self.ws).tracker
        return t and t.id

    def test_the_only_tracker_connected_is_the_tracker_without_being_picked(self):
        row = self.source(self.jira, 'Jira')
        self.assertEqual(self.effective(), 'jira')
        self.assertEqual(self.set(self.o, row, RESTRICTED, self.a).status_code, 400)
        self.assertEqual(self.state(row), (EVERYONE, set()))

    def test_a_limited_source_cannot_be_picked_as_the_tracker(self):
        row = self.source(self.jira, 'Jira')
        self.source(self.linear, 'Linear')
        self.assertEqual(self.effective(), None)  # two connected, none picked: it asks
        self.assertEqual(self.set(self.o, row, RESTRICTED, self.a).status_code, 200)
        self.client.force_login(self.o)
        got = self.client.get(f'/api/devtools/workspaces/{self.ws.id}/naming/').json()
        self.assertNotIn('jira', [t['id'] for t in got['trackers']])
        self.pick('jira')
        self.assertNotEqual(self.effective(), 'jira')

    def test_another_source_of_another_tracker_can_be_limited(self):
        self.source(self.jira, 'Jira')
        other = self.source(self.linear, 'Linear')
        self.pick('jira')
        self.assertEqual(self.set(self.o, other, RESTRICTED, self.a).status_code, 200)
        self.assertEqual(self.effective(), 'jira')

    def test_turning_the_tracker_off_first_does_not_get_it_limited(self):
        """Off, limited, on again: three clicks any admin can make, and the workspace is
        left with no tracker while Settings still names the one it picked."""
        row = self.source(self.jira, 'Jira')
        self.pick('jira')
        self.client.force_login(self.o)
        self.assertEqual(self.post(self.url(row, 'enabled/'), {'enabled': False}).status_code, 200)
        limited = self.set(self.o, row, RESTRICTED, self.a)
        self.assertEqual(self.post(self.url(row, 'enabled/'), {'enabled': True}).status_code, 200)
        self.assertEqual(
            (limited.status_code, self.effective()), (400, 'jira'), limited.content[:200]
        )


@tag('desktop')
class WhatAMemberWithoutAGrantIsSent(Attack):
    OPEN_KEYS = {'id', 'integration', 'name', 'acts', 'state', 'can_check', 'enabled',
                 'kind', 'access', 'can_use', 'can_manage_access'}  # fmt: skip

    def setUp(self):
        super().setUp()
        signed = {**MCP, AUTH: 'oauth', 'tools': ['read_issue', 'delete_issue'],
                  OAUTH: {'connected_by_name': 'Priya Admin', 'connected_by': self.o.id,
                          'scope': 'org:read', 'account': 'acme-corp'},
                  'validation_error': 'token rejected for acme-corp at mcp.example.com',
                  'headers': ['X-Api-Key'], 'transport': 'sse', 'hosted': 'mcp'}  # fmt: skip
        Connection.objects.filter(pk=self.src.pk).update(public_config=signed)
        Connection.objects.filter(pk=self.db.pk).update(
            public_config={**DB, 'schema': 'hr', 'sslmode': 'require', 'validated_at': None,
                           'validation_error': 'FATAL: role "reader" at db.example.com'}
        )  # fmt: skip

    def test_every_field_but_the_ones_named_is_empty_for_them(self):
        closed, whole = self.rows(self.b), self.rows(self.a)
        for name, shown_config in (('Payroll', {'engine': 'postgres'}), ('Errors', {'preset': 'sentry'})):  # fmt: skip
            row, full = closed[name], whole[name]
            self.assertEqual(set(row), set(full), name)
            self.assertEqual(row['public_config'], shown_config)
            self.assertEqual(row['secret_keys'], [])
            for key in set(row) - self.OPEN_KEYS - {'public_config', 'secret_keys'}:
                self.assertIn(row[key], ('', False, [], {}, None), f'{name}.{key}={row[key]!r}')
            for key in ('id', 'integration', 'name', 'acts', 'can_check', 'enabled', 'access'):
                self.assertEqual(row[key], full[key], f'{name}.{key}')
            text = str(row)
            for secret in ('example.com', 'payroll', 'reader', 'acme', 'Priya', 'delete_issue',
                           'X-Api-Key', 'org:read', 'hr', '5432'):  # fmt: skip
                self.assertNotIn(secret, text, f'{name}: {secret}')

    def test_the_same_through_a_projects_list_and_a_kind_filter(self):
        for params in ({'project_id': self.one.id}, {'workspace_id': self.ws.id, 'integration': 'mcp'}):  # fmt: skip
            row = self.rows(self.b, **params)['Errors']
            self.assertEqual((row['can_use'], row['public_config'], row['secret_keys']),
                             (False, {'preset': 'sentry'}, []))  # fmt: skip

    def test_a_creator_without_a_grant_is_sent_no_more(self):
        row = self.rows(self.c)['Errors']
        self.assertEqual((row['can_use'], row['can_manage_access']), (False, False))
        self.assertEqual((row['public_config'], row['secret_keys']), ({'preset': 'sentry'}, []))

    def test_a_refused_save_under_its_name_says_nothing_of_it(self):
        self.client.force_login(self.b)
        made = self.post(BASE, {'integration': 'database', 'name': 'Payroll', 'public_config': {
            **DB, 'host': 'other.example.org'}})  # fmt: skip
        self.assertNotIn('db.example.com', made.content.decode())
        start = self.post(f'{BASE}oauth/start/', {'url': 'https://new.example.org/mcp', 'name': 'Errors'})  # fmt: skip
        for leak in ('mcp.example.com', 'acme', 'Priya', 'restricted', 'limited'):
            self.assertNotIn(leak, start.content.decode())

    def test_every_route_on_it_answers_as_if_it_were_not_there(self):
        self.client.force_login(self.b)
        gone = Connection.objects.order_by('-pk').first().pk + 50
        for tail, send in (('', self.client.delete), ('oauth/status/', self.client.get),
                           ('validate/', lambda u: self.post(u, {})),
                           ('oauth/disconnect/', lambda u: self.post(u, {})),
                           ('oauth/cancel/', lambda u: self.post(u, {})),
                           ('enabled/', lambda u: self.post(u, {'enabled': False})),
                           ('resolve-conflict/', lambda u: self.post(u, {'winner_id': 1}))):  # fmt: skip
            here, nowhere = send(self.url(self.src, tail)), send(f'{BASE}{gone}/{tail}')
            self.assertEqual((here.status_code, here.content), (nowhere.status_code, nowhere.content), tail)  # fmt: skip
        self.assertTrue(Connection.objects.filter(pk=self.src.pk, enabled=True).exists())


@tag('desktop')
class ASignInBegunByAMemberWhoThenStoppedCounting(SignInCase, TestCase):
    def setUp(self):
        super().setUp()
        self.conn = Connection.objects.get(id=self.start(preset_id='sentry').json()['conn_id'])
        self.a = _member(self.workspace, 'a')
        self.mine = WorkspaceMembership.objects.get(workspace=self.workspace, user=self.a)
        Connection.objects.filter(pk=self.conn.pk).update(access=RESTRICTED)
        self.grant = ConnectionGrant.objects.create(connection=self.conn, membership=self.mine)
        self.client.force_login(self.a)
        started = self.start(conn_id=self.conn.id)
        self.assertEqual(started.status_code, 200, started.content)
        self.state = parse_qs(urlsplit(started.json()['authorize_url']).query)['state'][0]

    def finished(self):
        back = self.client.get('/api/agent/workflow/connections/oauth/callback/',
                               {'state': self.state, 'iss': 'https://mcp.sentry.dev', 'code': 'c1'})  # fmt: skip
        signed = 'oauth' in Connection.objects.get(pk=self.conn.pk).secret_config
        return 'signin=error' not in back['Location'], signed

    def test_their_grant_taken_away_before_the_vendor_sends_them_back(self):
        self.grant.delete()
        self.assertEqual(self.finished(), (False, False))

    def test_suspended_before_the_vendor_sends_them_back(self):
        WorkspaceMembership.objects.filter(pk=self.mine.pk).update(status=Status.SUSPENDED)
        self.assertEqual(self.finished(), (False, False))

    def test_still_granted_they_finish(self):
        self.assertEqual(self.finished(), (True, True))
