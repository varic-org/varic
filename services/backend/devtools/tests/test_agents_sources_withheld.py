"""DB-GATED: an agent knows a source exists that its run may not use (whoever asked, or its
builder when nobody did), and nothing more. It is told only the source's kind and who to ask; the row is never read, listed, offered or dialled
for them, and naming it is refused exactly as a name that is no source at all.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_sources_withheld"""

import json
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import User

from agentbuilder.models import Connection
from devtools import agents_sources, agents_sources_withheld
from devtools.models import Agent, AgentEvent, WorkspaceMembership

from .test_agents_sources import SourcesCase, _dns
from .test_asker_access import turn_of
from .test_connection_access import member, restrict

setUpModule, tearDownModule = _dns.start, _dns.stop
Role = WorkspaceMembership.Role


class WithheldCase(SourcesCase):
    """Payroll DB (a database) and Errors (a Sentry preset) are limited to `granted`; Sentry and
    Linear are open to everyone."""

    def setUp(self):
        super().setUp()
        self.user.first_name, self.user.last_name = 'Vera', 'Kumar'
        self.user.save()
        self.ws = self.project.workspace
        self.granted, self.grant_of = member(self.ws, 'granted')
        self.other, _ = member(self.ws, 'other')
        self.payroll = Connection.objects.create(
            project=self.project, owner=self.user, integration='database', name='Payroll DB',
            public_config={'engine': 'postgres', 'host': 'payroll.internal', 'database': 'pay'},
        )  # fmt: skip
        self.payroll.secret_config = {'password': 'hunter2'}
        self.payroll.save()
        self.errors = self.source('Errors', preset='sentry')
        restrict(self.payroll, self.grant_of)
        restrict(self.errors, self.grant_of)

    def agent_row(self):
        return Agent.objects.get(pk=self.agent['id'])

    def line(self, user):
        return agents_sources_withheld.line(SimpleNamespace(agent=self.agent_row(), sent_by=user))


class WhatTheAgentIsTold(WithheldCase):
    def test_a_member_without_access_is_told_the_kinds_and_who_to_ask(self):
        self.assertEqual(
            self.line(self.other),
            agents_sources_withheld.WITHHELD.format(kinds='a database, Sentry', who='Vera Kumar (admin)'),
        )  # fmt: skip

    def test_only_kinds_ever_appear(self):
        self.client.force_login(self.other)
        spec = self.spec()
        brief = spec['agent']['instructions']
        self.assertIn('a database, Sentry', brief)
        whole = json.dumps(spec)
        for detail in ('Payroll DB', 'payroll.internal', 'Errors', 'hunter2', 'mcp.errors.dev'):
            self.assertNotIn(detail, whole)

    def test_nothing_is_said_to_someone_who_may_use_them(self):
        admin, _ = member(self.ws, 'admin', role=Role.ADMIN)
        for user in (self.granted, self.user, admin):
            self.assertEqual(self.line(user), '', user.username)

    def unasked(self):
        return agents_sources_withheld.line(turn_of(self.agent_row(), AgentEvent.Source.SCHEDULE))

    def test_a_run_nobody_asked_for_names_its_builder_not_an_asker(self):
        User.objects.filter(pk=self.other.pk).update(first_name='Otto', last_name='Lee')
        Agent.objects.filter(pk=self.agent['id']).update(created_by=self.other)
        self.assertEqual(self.unasked(), agents_sources_withheld.BUILDER.format(
            kinds='a database, Sentry', who='Vera Kumar (admin)', builder='Otto Lee'))  # fmt: skip
        self.assertNotIn('whoever asked', self.unasked())
        User.objects.filter(pk=self.other.pk).update(first_name='', last_name='')
        self.assertIn('the person who built you', self.unasked())
        self.assertNotIn('other', self.unasked())

    def test_a_run_whose_builder_is_gone_says_nobody_asked(self):
        Agent.objects.filter(pk=self.agent['id']).update(created_by=None)
        self.assertEqual(self.unasked(), agents_sources_withheld.NOBODY.format(
            kinds='a database, Sentry', who='Vera Kumar (admin)'))  # fmt: skip

    def test_a_run_its_builder_may_use_everything_for_says_nothing(self):
        Agent.objects.filter(pk=self.agent['id']).update(created_by=self.granted)
        self.assertEqual(self.unasked(), '')

    def test_one_turned_off_or_not_ticked_is_not_mentioned(self):
        Connection.objects.filter(pk=self.payroll.pk).update(enabled=False)
        self.assertIn(': Sentry.', self.line(self.other))
        self.patch({'ids': [self.sentry.id, self.payroll.id], 'change': []})
        self.assertEqual(self.line(self.other), '')

    def test_kinds_are_sorted_and_said_once(self):
        cube = self.source('Cube', preset='cubeapm', url='https://cube.example.com/mcp')
        raw = self.source('Raw')
        other_db = Connection.objects.create(
            project=self.project, owner=self.user, integration='database', name='HR DB',
            public_config={'engine': 'mysql', 'host': 'hr.internal', 'database': 'hr'},
        )  # fmt: skip
        for c in (cube, raw, other_db):
            restrict(c)
        got = self.line(self.other)
        self.assertIn(': a database, an MCP server, CubeAPM, Sentry.', got)

    def test_at_most_two_names_owners_first(self):
        User.objects.filter(pk=self.user.pk).update(first_name='', last_name='')
        member(self.ws, 'admin-a', role=Role.ADMIN)
        member(self.ws, 'owner-b', role=Role.OWNER)
        member(self.ws, 'owner-gone', role=Role.OWNER, status=WorkspaceMembership.Status.SUSPENDED)
        for name, first in (
            ('agents-u', 'Vera'),
            ('owner-b', 'Omar'),
            ('admin-a', 'Ada'),
            ('owner-gone', 'Gone'),
        ):
            User.objects.filter(username=name).update(first_name=first)
        self.assertIn('ask Vera or Omar (admins).', self.line(self.other))

    def test_an_admin_with_no_name_is_skipped_never_shown_by_username(self):
        User.objects.filter(pk=self.user.pk).update(
            first_name='', last_name='', username='boss@acme.com'
        )
        self.assertIn('ask a workspace admin.', self.line(self.other))
        self.assertNotIn('boss@acme.com', self.line(self.other))
        member(self.ws, 'admin-a', role=Role.ADMIN)
        User.objects.filter(username='admin-a').update(first_name='Ada')
        self.assertIn('ask Ada (admin).', self.line(self.other))


class NothingIsReachable(WithheldCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.other)
        self.spec_ = self.spec()

    def test_only_withheld_ticked_offers_no_sources_group(self):
        self.client.force_login(self.user)
        self.patch({'ids': [self.payroll.id, self.errors.id], 'change': []})
        self.client.force_login(self.other)
        Agent.objects.get(pk=self.agent['id']).turns.update(status='done')
        spec = self.spec()
        self.assertNotIn('sources', spec['varic_tools'])
        self.assertIn('a database, Sentry', spec['agent']['instructions'])

    def test_the_sources_tool_lists_none_of_them(self):
        text = self.call('sources')['text']
        for name in ('Payroll DB', 'Errors'):
            self.assertNotIn(name, text)

    def test_naming_one_is_refused_like_a_name_that_is_no_source(self):
        for door, extra in (
            ('source_call', {'tool': 'search_issues', 'args': {}}),
            ('source_tools', {}),
        ):
            withheld = self.call(door, source='Errors', **extra)['error']
            unknown = self.call(door, source='Nowhere', **extra)['error']
            self.assertEqual(withheld, unknown.replace('Nowhere', 'Errors'), door)
            withheld = self.call(door, source='Payroll DB', **extra)['error']
            self.assertEqual(withheld, unknown.replace('Nowhere', 'Payroll DB'), door)
        self.assertEqual(self.dialled, [])

    def test_no_withheld_secret_is_decrypted(self):
        read, real = [], Connection.secret_config

        def spy(conn):
            read.append(conn.pk)
            return real.fget(conn)

        turn = SimpleNamespace(agent=self.agent_row(), sent_by=self.other)
        with mock.patch.object(Connection, 'secret_config', property(spy)):
            agents_sources.brief(turn)
            agents_sources_withheld.line(turn)
            self.call('sources')
            self.call('source_call', source='Payroll DB', tool='x', args={})
        self.assertNotIn(self.payroll.pk, read)
        self.assertNotIn(self.errors.pk, read)
