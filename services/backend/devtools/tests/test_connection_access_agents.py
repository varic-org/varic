"""A connection limited to chosen people, given to an agent: anyone talking to the agent may use it
through it, a turn nobody sent included, and nothing else changes. The MCP server is faked; the
rows, the seam and the routes are real.

    infra/scripts/backend_tests.sh devtools.tests.test_connection_access_agents
"""

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase

from agentbuilder.models import Connection, ConnectionGrant

from .. import connection_scope
from ..connection_scope import SYSTEM, ThroughAgent, through
from ..factories import public_dns, workspace_for
from ..models import Agent, AgentTurn, WorkspaceMembership
from .test_agents_sources import SourcesCase
from .test_connection_access import member, restrict

_dns = public_dns()
setUpModule, tearDownModule = _dns.start, _dns.stop


def give(conn, agent_id):
    return ConnectionGrant.objects.create(connection=conn, agent_id=agent_id)


class _Given(SourcesCase):
    """Sentry is limited to `granted` and given to the agent; Linear to `granted` only."""

    def setUp(self):
        super().setUp()
        ws = self.project.workspace
        self.granted, self.grant_of = member(ws, 'granted')
        self.other, _ = member(ws, 'other')
        restrict(self.sentry, self.grant_of)
        restrict(self.linear, self.grant_of)
        self.row = Agent.objects.get(pk=self.agent['id'])
        give(self.sentry, self.row.pk)

    def ids(self, actor):
        return set(connection_scope.usable(actor, self.project).values_list('id', flat=True))


class TheSeam(_Given):
    def test_an_agent_with_nobody_talking_uses_its_own_and_open_connections_only(self):
        self.assertEqual(self.ids(through(self.row)), {self.sentry.id})
        self.assertEqual(self.ids(SYSTEM), set())

    def test_someone_talking_to_it_uses_theirs_and_the_agents(self):
        self.assertEqual(self.ids(through(self.row, self.other)), {self.sentry.id})
        self.assertEqual(
            self.ids(through(self.row, self.granted)), {self.sentry.id, self.linear.id}
        )
        self.assertEqual(self.ids(self.other), set())

    def test_a_grant_to_an_agent_of_another_workspace_gives_nothing(self):
        stranger = User.objects.create_user('stranger', 's@t.com', 'pw')
        elsewhere = Agent.objects.create(workspace=workspace_for(stranger), name='Far')
        give(self.linear, elsewhere.pk)
        self.assertEqual(self.ids(through(elsewhere)), set())

    def test_an_unknown_actor_still_raises(self):
        for actor in ('someone', self.row, None):
            with self.assertRaises(TypeError, msg=repr(actor)):
                self.ids(actor)

    def test_an_unsaved_agent_holds_nothing(self):
        with self.assertRaises(ValueError):
            through(Agent(workspace=self.project.workspace, name='New'))
        self.assertIsInstance(through(self.row, self.other), ThroughAgent)

    def test_blocked_names_what_still_exists_and_is_closed(self):
        ids = [self.sentry.id, self.linear.id, 987654]
        self.assertEqual(
            connection_scope.blocked(self.other, ids), {self.sentry.id, self.linear.id}
        )
        self.assertEqual(
            connection_scope.blocked_names(through(self.row, self.other), ids), ['Linear']
        )


class TheGrantRow(_Given):
    def test_a_grant_names_one_member_or_one_agent(self):
        for kw in ({}, {'agent_id': self.row.pk, 'membership': self.grant_of}):
            with self.assertRaises(IntegrityError, msg=kw), transaction.atomic():
                ConnectionGrant.objects.create(connection=self.linear, **kw)

    def test_an_agent_is_given_a_connection_once(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            give(self.sentry, self.row.pk)

    def test_deleting_the_agent_takes_its_grants(self):
        self.row.delete()
        self.assertFalse(ConnectionGrant.objects.filter(agent__isnull=False).exists())
        self.assertTrue(ConnectionGrant.objects.filter(membership=self.grant_of).exists())


class ItsTurns(_Given):
    def sent_by(self, user):
        if user is not None:
            self.client.force_login(user)
        spec = self.spec()
        if user is None:
            AgentTurn.objects.filter(agent_id=self.row.pk).update(sent_by=None)
        return spec

    def ask(self, source):
        return self.call('source_call', source=source, tool='search_issues', args={'query': 'x'})

    def test_a_turn_nobody_sent_uses_the_agents_and_not_a_person_only_one(self):
        self.sent_by(None)
        self.assertIn('Sentry search_issues', self.ask('Sentry')['text'])
        self.assertIn('Linear is not one of your sources', self.ask('Linear')['error'])
        self.assertEqual(self.dialled, ['Sentry'])

    def test_someone_without_a_grant_gets_answers_from_the_agents(self):
        brief = self.sent_by(self.other)['agent']['instructions']
        self.assertIn('Sentry (Read only)', brief)
        self.assertNotIn('Linear', brief)
        self.assertIn('Sentry search_issues', self.ask('Sentry')['text'])


class ItsSourcesCard(_Given):
    def card(self, user, agent=True):
        self.client.force_login(user)
        tail = f'&agent_id={self.row.pk}' if agent else ''
        rows = self.client.get(f'/api/agents/sources/?project_id={self.project.id}{tail}').json()
        return {r['name']: (r['agent_given'], r['through_agent']) for r in rows}

    def test_the_card_says_what_the_agent_was_given_and_what_only_it_may_use(self):
        self.assertEqual(self.card(self.other), {'Sentry': (True, True)})
        self.assertEqual(
            self.card(self.granted), {'Sentry': (True, False), 'Linear': (False, False)}
        )
        self.assertEqual(self.card(self.other, agent=False), {})

    def saves(self, user, ids, change=()):
        self.client.force_login(user)
        return self.patch({'ids': [str(i) for i in ids], 'change': [str(i) for i in change]})

    def test_its_grant_lets_someone_without_one_tick_it_but_not_set_read_and_write(self):
        self.saves(self.user, [])
        r = self.saves(self.other, [self.sentry.id])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['sources'], {'ids': [str(self.sentry.id)], 'change': []})
        r = self.saves(self.other, [self.sentry.id], [self.sentry.id])
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn(str(self.sentry.id), r.json()['detail'])

    def test_read_and_write_a_chosen_person_set_stays_through_another_save(self):
        self.saves(self.granted, [self.sentry.id], [self.sentry.id])
        r = self.saves(self.other, [self.sentry.id])
        self.assertEqual(r.json()['sources']['change'], [str(self.sentry.id)])

    def test_a_new_agent_is_saved_with_what_its_maker_may_use(self):
        self.client.force_login(self.other)
        made = self.post('/api/agents/', {
            'name': 'Fresh', 'project_id': self.project.id,
            'sources': {'ids': [self.sentry.id], 'change': []},
        })  # fmt: skip
        self.assertEqual(made.status_code, 400, made.content)


class OpenRowsStayOpen(TestCase):
    def test_a_connection_open_to_everyone_needs_no_grant(self):
        user = User.objects.create_user('solo', 'solo@t.com', 'pw')
        ws = workspace_for(user)
        agent = Agent.objects.create(workspace=ws, name='Solo')
        conn = Connection.objects.create(
            workspace=ws, owner=user, integration='database', name='Open'
        )
        self.assertTrue(connection_scope.may_use(through(agent), conn))
        self.assertEqual(WorkspaceMembership.objects.filter(workspace=ws, user=user).count(), 1)
