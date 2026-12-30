"""A connection limited to chosen people: who AI Chat and an agent's turn may ask it for.
An owner or admin always may, a member only with a grant, and a turn nobody sent never does.
The model rounds and the MCP server are scripted; the rows, the routes and the resolver are real.

    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_connection_access
    infra/scripts/backend_tests.sh devtools.tests.test_connection_access
"""

import json

from django.contrib.auth.models import User
from django.test import tag

from agentbuilder.agent_sources import _rows
from agentbuilder.models import Connection, ConnectionGrant

from .. import connection_scope
from ..connection_scope import SYSTEM
from ..factories import public_dns, vendor_model
from ..models import Agent, AgentTurn, WorkspaceMembership
from .test_agents_sources import SourcesCase
from .test_chat_github_source import LUNA, _answer, _Scope

_dns = public_dns()
setUpModule, tearDownModule = _dns.start, _dns.stop

Status = WorkspaceMembership.Status


def member(ws, name, status=Status.ACTIVE, role=WorkspaceMembership.Role.MEMBER):
    user = User.objects.create_user(name, f'{name}@example.com', 'pw')
    return user, WorkspaceMembership.objects.create(
        workspace=ws, user=user, status=status, role=role
    )


def restrict(conn, *memberships):
    Connection.objects.filter(pk=conn.pk).update(access=Connection.Access.RESTRICTED)
    for m in memberships:
        ConnectionGrant.objects.create(connection=conn, membership=m)


class _Chat(_Scope):
    def setUp(self):
        super().setUp()
        self.owner = self.user
        self.granted, self.grant_of = member(self.ws, 'granted')
        self.other, _ = member(self.ws, 'other')
        self.billing = self.database('Billing')
        self.open = self.database('Open')
        restrict(self.billing, self.grant_of)

    def database(self, name):
        return Connection.objects.create(
            workspace=self.ws, owner=self.owner, integration='database', name=name,
            public_config={'engine': 'postgres', 'host': 'db.example.com', 'database': name},
        )  # fmt: skip

    def told(self, user, **body):
        """What the model is told it can query on `user`'s turn."""
        self.client.force_login(user)
        _frames, rnd = self.turn([_answer()], **body)
        return rnd.call_args.kwargs['system']

    def ids(self, user):
        return set(connection_scope.usable(user, None, self.ws).values_list('id', flat=True))


@tag('desktop')
class ChatAsksOnlyWhatItsSenderMayUse(_Chat):
    def test_ticking_a_connection_you_may_not_use_is_refused_before_the_stream(self):
        self.client.force_login(self.other)
        res = self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/chat/stream/',
            data=json.dumps({'message': 'hi', 'model': LUNA, 'sources': [str(self.billing.id)]}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 400, res.content[:300])
        self.assertEqual(res.json()['detail'],
                         'You can no longer use Billing. Untick it in Sources and send again.')  # fmt: skip
        self.assertNotIn('db.example.com', res.content.decode())

    def test_several_are_named_together(self):
        more = [self.database(name) for name in ('Audit', 'Zeta')]
        for row in more:
            restrict(row, self.grant_of)
        self.client.force_login(self.other)
        said = []
        for rows in (more[:1], more):
            res = self.client.post(
                f'/api/devtools/workspaces/{self.ws.id}/chat/stream/',
                data=json.dumps({'message': 'hi', 'model': LUNA,
                                 'sources': [str(r.id) for r in (self.billing, *rows)]}),
                content_type='application/json',
            )  # fmt: skip
            said.append(res.json()['detail'])
        self.assertEqual(said, [
            'You can no longer use Audit and Billing. Untick them in Sources and send again.',
            'You can no longer use Audit, Billing and Zeta. Untick them in Sources and send again.',
        ])  # fmt: skip

    def test_an_id_that_is_no_connection_here_is_still_named_as_that(self):
        self.client.force_login(self.other)
        res = self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/chat/stream/',
            data=json.dumps({'message': 'hi', 'model': LUNA, 'sources': ['987654']}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 400, res.content[:300])
        self.assertIn('not connections of this project: 987654', res.json()['detail'])

    def test_all_on_leaves_it_out_for_a_member_without_a_grant(self):
        system = self.told(self.other)
        self.assertIn('Open', system)
        self.assertNotIn('Billing', system)

    def test_a_granted_member_and_the_owner_are_offered_it(self):
        for user in (self.granted, self.owner):
            self.assertIn('Billing', self.told(user), user.username)
            ticked = self.told(user, sources=[str(self.billing.id)])
            self.assertIn('Billing', ticked, user.username)

    def test_an_admin_is_offered_it_without_a_grant(self):
        admin, _ = member(self.ws, 'admin', role=WorkspaceMembership.Role.ADMIN)
        self.assertIn('Billing', self.told(admin))

    def test_access_is_read_on_every_turn(self):
        self.assertIn('Billing', self.told(self.granted))
        self.grant_of.connection_grants.all().delete()
        self.assertNotIn('Billing', self.told(self.granted))

    def test_a_grant_taken_away_through_the_route_is_gone_on_their_next_turn(self):
        self.assertIn('Billing', self.told(self.granted))
        self.client.force_login(self.owner)
        r = self.client.put(
            f'/api/agent/workflow/connections/{self.billing.id}/access/',
            data=json.dumps({'access': 'restricted', 'user_ids': [self.other.id]}),
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotIn('Billing', self.told(self.granted))
        self.assertIn('Billing', self.told(self.other))

    def test_a_connection_open_to_everyone_is_offered_to_all_of_them(self):
        for user in (self.granted, self.other, self.owner):
            self.assertIn('Open', self.told(user, sources=[str(self.open.id)]), user.username)


@tag('desktop')
class WhoMayUseARestrictedConnection(_Chat):
    def test_a_suspended_member_with_a_grant_may_not(self):
        for status in (Status.SUSPENDED, Status.INVITED, Status.REQUESTED):
            user, m = member(self.ws, f'was-{status}', status=status)
            ConnectionGrant.objects.create(connection=self.billing, membership=m)
            self.assertNotIn(self.billing.id, self.ids(user), status)
            self.assertFalse(connection_scope.may_use(user, self.billing))

    def test_a_suspended_admin_may_not(self):
        admin, _ = member(self.ws, 'x', Status.SUSPENDED, WorkspaceMembership.Role.ADMIN)
        self.assertFalse(connection_scope.may_use(admin, self.billing))

    def test_a_removed_members_grant_goes_with_the_membership(self):
        self.assertTrue(connection_scope.may_use(self.granted, self.billing))
        self.grant_of.delete()
        self.assertFalse(ConnectionGrant.objects.filter(connection=self.billing).exists())
        self.assertFalse(connection_scope.may_use(self.granted, self.billing))
        # Back in the workspace is a new membership: the old grant does not return with it.
        WorkspaceMembership.objects.create(
            workspace=self.ws, user=self.granted, status=Status.ACTIVE
        )
        self.assertEqual(self.ids(self.granted), {self.open.id})

    def test_a_grant_in_another_workspace_counts_for_nothing(self):
        from ..factories import workspace_for

        outsider = User.objects.create_user('outsider', 'o@example.com', 'pw')
        theirs = WorkspaceMembership.objects.get(workspace=workspace_for(outsider), user=outsider)
        ConnectionGrant.objects.create(connection=self.billing, membership=theirs)
        self.assertFalse(connection_scope.may_use(outsider, self.billing))

    def test_a_turn_nobody_sent_uses_only_what_is_open_to_everyone(self):
        self.assertEqual(self.ids(SYSTEM), {self.open.id})
        self.assertEqual(self.ids(self.owner), {self.open.id, self.billing.id})
        self.assertEqual(self.ids(self.granted), {self.open.id, self.billing.id})
        self.assertEqual(self.ids(self.other), {self.open.id})
        # Many grants on one connection still read as one row.
        for n in range(3):
            ConnectionGrant.objects.create(
                connection=self.billing, membership=member(self.ws, f'm{n}')[1]
            )
        self.assertEqual(connection_scope.usable(self.owner, None, self.ws).count(), 2)

    def test_reading_the_rows_without_saying_for_whom_is_an_error(self):
        with self.assertRaises(TypeError):
            _rows(None, self.ws)
        self.assertEqual([r['name'] for r in _rows(None, self.ws, actor=SYSTEM)], ['Open'])


class AnAgentAsksOnlyWhatItsSenderMayUse(SourcesCase):
    """Sentry is limited to `granted`; Linear is open to everyone."""

    def setUp(self):
        super().setUp()
        ws = self.project.workspace
        self.granted, grant_of = member(ws, 'granted')
        self.other, _ = member(ws, 'other')
        restrict(self.sentry, grant_of)

    def sent_by(self, user):
        """A turn `user` sent (None: nobody did, as a trigger's), claimed by the box."""
        if user is not None:
            self.client.force_login(user)
        spec = self.spec()
        if user is None:
            AgentTurn.objects.filter(agent_id=self.agent['id']).update(sent_by=None)
        return spec

    def ask(self):
        return self.call('source_call', source='Sentry', tool='search_issues', args={'query': 'x'})

    def test_a_member_without_a_grant_is_not_told_of_it_and_a_call_is_refused(self):
        brief = self.sent_by(self.other)['agent']['instructions']
        self.assertIn('Linear (Read only)', brief)
        self.assertNotIn('Sentry', brief)
        self.assertNotIn('Sentry', self.call('sources')['text'])
        self.assertIn('Sentry is not one of your sources', self.ask()['error'])
        self.assertIn('Sentry is not one of your sources', self.call('source_tools', source='Sentry')['error'])  # fmt: skip
        self.assertEqual(self.dialled, [])

    def test_a_turn_nobody_sent_uses_its_builders_access(self):
        Agent.objects.filter(pk=self.agent['id']).update(created_by=self.other)
        self.sent_by(None)
        self.assertNotIn('Sentry', self.call('sources')['text'])
        self.assertIn('Sentry is not one of your sources', self.ask()['error'])
        self.assertEqual(self.dialled, [])
        Agent.objects.filter(pk=self.agent['id']).update(created_by=self.granted)
        self.assertIn('Sentry search_issues', self.ask()['text'])

    def test_a_granted_member_and_the_owner_may_call_it(self):
        for user in (self.granted, self.user):
            self.dialled.clear()
            AgentTurn.objects.filter(agent_id=self.agent['id']).update(status='done')
            self.assertIn('Sentry (Read only)', self.sent_by(user)['agent']['instructions'])
            self.assertIn('Sentry search_issues', self.ask()['text'], user.username)
            self.assertEqual(self.dialled, ['Sentry'])

    def test_a_source_open_to_everyone_answers_whoever_sent_the_turn(self):
        self.sent_by(None)
        got = self.call('source_call', source='Linear', tool='search_issues', args={'query': 'x'})
        self.assertIn('Linear search_issues', got['text'])

    def test_the_sources_card_marks_what_the_person_may_not_use(self):
        url = f'/api/agents/sources/?project_id={self.project.id}'
        for user, closed in ((self.other, {'Sentry'}), (self.granted, set()), (self.user, set())):
            self.client.force_login(user)
            rows = self.client.get(url).json()
            self.assertEqual({r['name'] for r in rows}, {'Sentry', 'Linear'}, user.username)
            self.assertEqual({r['name'] for r in rows if r['no_access']}, closed, user.username)


class SavingAnAgentsSources(SourcesCase):
    """Sentry is limited to `granted`; Linear is open to everyone."""

    def setUp(self):
        super().setUp()
        self.granted, grant_of = member(self.project.workspace, 'granted')
        self.other, _ = member(self.project.workspace, 'other')
        restrict(self.sentry, grant_of)
        self.both = [str(self.sentry.id), str(self.linear.id)]

    def stored(self):
        from devtools.models import Agent

        return Agent.objects.get(pk=self.agent['id']).sources

    def saves(self, user, ids, change=()):
        self.client.force_login(user)
        return self.patch({'ids': ids, 'change': list(change)})

    def test_a_member_without_a_grant_cannot_add_it(self):
        self.saves(self.user, [])
        r = self.saves(self.other, [self.linear.id])
        self.assertEqual(r.status_code, 200, r.content)
        r = self.saves(self.other, self.both)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn(str(self.sentry.id), r.json()['detail'])
        made = self.post('/api/agents/', {
            'name': 'Fresh', 'project_id': self.project.id,
            'sources': {'ids': [self.sentry.id], 'change': []},
        })  # fmt: skip
        self.assertEqual(made.status_code, 400, made.content)

    def test_a_granted_member_and_the_owner_can_add_it(self):
        for user in (self.granted, self.user):
            self.saves(self.user, [])
            r = self.saves(user, self.both, [self.sentry.id])
            self.assertEqual(r.status_code, 200, r.content)
            want = {'ids': sorted(self.both), 'change': [str(self.sentry.id)]}
            self.assertEqual(r.json()['sources'], want, user.username)

    def test_another_members_save_never_drops_or_changes_it(self):
        self.saves(self.granted, self.both, [self.sentry.id])
        kept = {'ids': sorted(self.both), 'change': [str(self.sentry.id)]}
        # What their form sends: the stored ids, the ones they cannot see, or neither.
        for ids in (self.both, [self.linear.id], []):
            r = self.saves(self.other, ids)
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual(self.stored()['change'], kept['change'], ids)
            self.assertIn(str(self.sentry.id), self.stored()['ids'], ids)
        self.assertEqual(self.saves(self.granted, [self.linear.id]).json()['sources'],
                         {'ids': [str(self.linear.id)], 'change': []})  # fmt: skip

    def test_narrowing_every_source_keeps_the_one_the_saver_cannot_use(self):
        self.assertIsNone(self.agent['sources']['ids'])
        r = self.saves(self.other, [self.linear.id])
        self.assertEqual(self.stored()['ids'], sorted(self.both))
        self.assertEqual(r.json()['sources']['ids'], sorted(self.both))

    def test_every_member_is_sent_the_whole_setting_to_show_it_locked(self):
        self.saves(self.granted, self.both, [self.sentry.id])
        full = {'ids': sorted(self.both), 'change': [str(self.sentry.id)]}
        url = f'/api/agents/{self.agent["id"]}/'
        for user in (self.granted, self.user, self.other):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).json()['sources'], full, user.username)
            listed = self.client.get(f'/api/agents/?workspace_id={self.project.workspace_id}')
            mine = next(a for a in listed.json() if a['id'] == self.agent['id'])
            self.assertEqual(mine['sources'], full, user.username)
        self.assertEqual(self.saves(self.other, [self.linear.id]).json()['sources'], full)
        self.assertEqual(self.stored(), full)

    def test_a_member_who_cannot_use_it_cannot_untick_it_either(self):
        self.saves(self.granted, self.both, [self.sentry.id])
        for ids in ([self.linear.id], []):
            self.saves(self.other, ids)
            self.assertIn(str(self.sentry.id), self.stored()['ids'], ids)
            self.assertEqual(self.stored()['change'], [str(self.sentry.id)], ids)

    def test_sending_back_a_tick_they_cannot_use_is_no_change(self):
        r = self.saves(self.other, self.both)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.stored()['ids'], sorted(self.both))

    def test_the_sources_card_says_which_rows_are_limited(self):
        url = f'/api/agents/sources/?project_id={self.project.id}'
        self.client.force_login(self.granted)
        rows = {r['name']: r['limited'] for r in self.client.get(url).json()}
        self.assertEqual((rows['Sentry'], rows['Linear']), (True, False))
        self.client.force_login(self.other)
        rows = {r['name']: r['limited'] for r in self.client.get(url).json()}
        self.assertEqual(rows, {'Sentry': True, 'Linear': False})

    def test_listing_agents_reads_what_the_viewer_may_use_once(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.saves(self.granted, self.both)
        body = {'project_id': self.project.id, 'sources': {'ids': [self.linear.id], 'change': []}}
        for n in range(3):
            made = self.post('/api/agents/', {**body, 'name': f'Extra {n}'})
            self.assertEqual(made.status_code, 200, made.content)
        self.client.force_login(self.other)
        with CaptureQueriesContext(connection) as seen:
            listed = self.client.get(f'/api/agents/?workspace_id={self.project.workspace_id}')
        self.assertEqual(len([a for a in listed.json() if a['sources']['ids']]), 4)
        reads = [q for q in seen.captured_queries if 'FROM "agentbuilder_connection"' in q['sql']]
        self.assertEqual(len(reads), 1, [q['sql'][:120] for q in reads])


class DraftingAnAgentNamesOnlyWhatThePersonMayUse(SourcesCase):
    def setUp(self):
        super().setUp()
        self.granted, grant_of = member(self.project.workspace, 'granted')
        self.other, _ = member(self.project.workspace, 'other')
        self.payroll = self.source('Payroll')
        restrict(self.payroll, grant_of)
        self.project.model = vendor_model('openai')
        self.project.save(update_fields=['model'])
        cred = self.project.credential
        cred.extra_provider_keys = {**cred.extra_provider_keys, 'openai': 'sk-project-openai'}
        cred.save()
        self.body = {'project_id': self.project.id, 'agent_id': self.agent['id'],
                     'form': {'name': 'Helper', 'model': 'acme/m:free'}}  # fmt: skip

    def told(self, user):
        """What the drafting model is told is connected, on `user`'s turn."""
        from unittest import mock

        from llm_core.providers.base import CompletionResult

        seen = {}

        def complete(provider, model, key, prompt, system='', **_):
            seen['system'] = system
            return CompletionResult('Which sources should it ask?', model)

        self.client.force_login(user)
        messages = [{'role': 'user', 'text': 'Watch our errors'}]
        with mock.patch('llm_core.providers.vendor_complete.complete', side_effect=complete):
            r = self.post('/api/agents/draft/turn/', {**self.body, 'messages': messages})
        self.assertEqual(r.status_code, 200, r.content)
        return seen['system']

    def connected(self, user):
        self.client.force_login(user)
        r = self.post('/api/agents/draft/needs/', {**self.body, 'needs': []})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()['connected']

    def test_the_model_is_told_of_it_only_on_a_turn_of_someone_who_may_use_it(self):
        self.assertIn('Linear', self.told(self.other))
        self.assertNotIn('Payroll', self.told(self.other))
        for user in (self.granted, self.user):
            self.assertIn('Payroll', self.told(user), user.username)

    def test_a_recheck_counts_it_only_for_someone_who_may_use_it(self):
        payroll, linear = f'source:{self.payroll.id}', f'source:{self.linear.id}'
        self.assertIn(linear, self.connected(self.other))
        self.assertNotIn(payroll, self.connected(self.other))
        self.assertIn(payroll, self.connected(self.granted))
