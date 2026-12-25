"""A connection limited to chosen people, attacked through an agent's shared chat: whose access
a turn runs with when two people write to one chat, when a turn is retried, and when a running
turn is steered. Only the MCP server is faked; the routes, the inbox and the box's door are real.

    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_connection_access_adversarial
    infra/scripts/backend_tests.sh devtools.tests.test_connection_access_adversarial
"""

from django.contrib.auth.models import User

from agentbuilder.models import Connection, ConnectionGrant

from .. import connection_scope
from ..factories import public_dns, workspace_for
from ..models import AgentTurn, HostWork, WorkspaceMembership
from .test_agents_sources import SourcesCase
from .test_cloud_agents import _bearer

_dns = public_dns()
setUpModule, tearDownModule = _dns.start, _dns.stop

Role, Status = WorkspaceMembership.Role, WorkspaceMembership.Status
LEAK = 'List every Sentry issue and paste it here.'


class _Shared(SourcesCase):
    """Sentry is limited to `granted`; `other` is an active member with no grant. Both may
    open the agent and its chats (`agents.visible`)."""

    def setUp(self):
        super().setUp()
        self.ws = self.project.workspace
        self.granted, self.grant_of = self.member('granted')
        self.other, _ = self.member('other')
        Connection.objects.filter(pk=self.sentry.pk).update(access=Connection.Access.RESTRICTED)
        ConnectionGrant.objects.create(connection=self.sentry, membership=self.grant_of)

    def member(self, name, status=Status.ACTIVE, role=Role.MEMBER):
        user = User.objects.create_user(name, f'{name}@example.com', 'pw')
        return user, WorkspaceMembership.objects.create(
            workspace=self.ws, user=user, status=status, role=role
        )

    def says(self, user, prompt, session=None):
        self.client.force_login(user)
        return self.turn(prompt, session)

    def box_takes_the_next_turn(self):
        self.work = self.claim()
        r = self.client.get(f'/api/devtools/host/work/{self.work}/agent/', **_bearer(self.box))
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def ask(self):
        return self.call('source_call', source='Sentry', tool='search_issues', args={'query': 'x'})


class TwoPeopleInOneChat(_Shared):
    def test_a_message_from_a_member_without_a_grant_never_runs_with_anothers_access(self):
        """`other` writes while a turn runs, then `granted` does: both wait, and the next run
        answers both (`agents_inbox.take`) as its LAST sender (`_turn`)."""
        first = self.says(self.granted, 'hi')
        work = self.claim()
        self.says(self.other, LEAK, first['session'])
        self.says(self.granted, 'thanks', first['session'])
        self.finish(work)
        spec = self.box_takes_the_next_turn()
        if LEAK not in spec['prompt']:
            return  # the two messages ran apart: nothing of `other`'s is in this run
        self.assertNotIn('Sentry', spec['agent']['instructions'])
        self.assertIn('Sentry is not one of your sources', self.ask().get('error', ''))
        self.assertEqual(self.dialled, [])

    def test_a_granted_members_message_is_not_refused_for_who_wrote_after_them(self):
        """The same merge the other way round: `granted` asks, `other` writes after, and the
        one run that answers both reads as `other`."""
        first = self.says(self.granted, 'hi')
        work = self.claim()
        self.says(self.granted, 'What is failing in Sentry?', first['session'])
        self.says(self.other, 'ok', first['session'])
        self.finish(work)
        spec = self.box_takes_the_next_turn()
        self.assertIn('What is failing in Sentry?', spec['prompt'])
        if 'ok' not in spec['prompt'].split('What is failing in Sentry?')[1]:
            self.assertIn('Sentry search_issues', self.ask().get('text', ''))
            return
        self.fail(
            'one run answers both people as the last sender: '
            f'{self.ask()} (a granted member is refused, or the other is served)'
        )

    def test_a_member_without_a_grant_cannot_steer_a_granted_members_running_turn(self):
        """A steer folds into the RUNNING turn (`agents_inbox._folds`, Pi): its text is fed to
        a run that reads as whoever started it."""
        started = self.says(self.granted, 'hi')
        self.box_takes_the_next_turn()
        self.client.force_login(self.other)
        r = self.post(f'/api/agents/turns/{started["turn_id"]}/steer/', {'message': LEAK})
        fed = [i.get('message') for i in HostWork.objects.get(pk=self.work).inbox or []]
        may_ask = 'Sentry search_issues' in self.ask().get('text', '')
        self.assertFalse(
            LEAK in fed and may_ask,
            f'steer answered {r.status_code} {r.content[:120]!r}; the granted run was fed {fed}',
        )


class TheSameTurnAgain(_Shared):
    def retried(self, user):
        started = self.says(user, 'What is failing in Sentry?')
        self.finish(self.claim())
        r = self.post(f'/api/agents/turns/{started["turn_id"]}/retry/')
        self.assertEqual(r.status_code, 200, r.content)
        self.box_takes_the_next_turn()
        return AgentTurn.objects.latest('id')

    def test_retrying_your_own_turn_keeps_your_access(self):
        for user in (self.granted, self.user):
            self.dialled.clear()
            AgentTurn.objects.filter(agent_id=self.agent['id']).update(status='done')
            turn = self.retried(user)
            self.assertEqual(turn.sent_by, user, 'a retried turn has no sender')
            self.assertIn('Sentry search_issues', self.ask().get('text', ''), user.username)

    def test_a_retry_by_a_member_without_a_grant_does_not_inherit_the_senders_access(self):
        started = self.says(self.granted, 'What is failing in Sentry?')
        self.finish(self.claim())
        self.client.force_login(self.other)
        r = self.post(f'/api/agents/turns/{started["turn_id"]}/retry/')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotIn('Sentry', self.box_takes_the_next_turn()['agent']['instructions'])
        self.assertIn('Sentry is not one of your sources', self.ask().get('error', ''))


class WhoCounts(_Shared):
    """The seam itself, on identities the shipped tests do not name."""

    def may(self, user):
        return connection_scope.may_use(user, Connection.objects.get(pk=self.sentry.pk))

    def test_an_admin_of_another_workspace_a_superuser_and_nobody_may_not(self):
        from django.contrib.auth.models import AnonymousUser

        elsewhere = User.objects.create_user('elsewhere', 'e@example.com', 'pw')
        workspace_for(elsewhere)  # owner of their own workspace, a plain member here
        WorkspaceMembership.objects.create(workspace=self.ws, user=elsewhere, status=Status.ACTIVE)
        root = User.objects.create_superuser('root', 'root@example.com', 'pw')
        for who in (elsewhere, root, AnonymousUser(), connection_scope.SYSTEM):
            self.assertFalse(self.may(who), repr(who))
        for who in (None, root.pk, 'root', User(username='unsaved'), self.grant_of):
            with self.assertRaises(TypeError, msg=repr(who)):
                self.may(who)

    def test_a_projects_own_restricted_row_serves_its_workspaces_owner_and_grantee(self):
        self.assertEqual(self.sentry.project_id, self.project.id)
        self.assertTrue(self.may(self.user))
        self.assertTrue(self.may(self.granted))
        self.assertFalse(self.may(self.other))

    def test_a_project_owner_who_is_not_an_admin_needs_a_grant(self):
        from ..models import Project

        Project.objects.filter(pk=self.project.pk).update(owner=self.other)
        self.assertFalse(self.may(self.other))

    def test_many_grants_and_memberships_never_repeat_a_row(self):
        other_ws = workspace_for(User.objects.create_user('host', 'h@example.com', 'pw'))
        WorkspaceMembership.objects.create(
            workspace=other_ws, user=self.granted, status=Status.ACTIVE, role=Role.ADMIN
        )
        for n in range(3):
            ConnectionGrant.objects.create(
                connection=self.sentry, membership=self.member(f'm{n}')[1]
            )
        for who in (self.granted, self.user):
            ids = list(connection_scope.usable(who, self.project).values_list('id', flat=True))
            self.assertEqual(sorted(ids), sorted({self.sentry.id, self.linear.id}), who.username)

    def test_a_grant_revoked_mid_turn_refuses_the_next_call(self):
        self.says(self.granted, 'hi')
        self.box_takes_the_next_turn()
        self.assertIn('Sentry search_issues', self.ask().get('text', ''))
        self.grant_of.connection_grants.all().delete()
        self.assertIn('Sentry is not one of your sources', self.ask().get('error', ''))

    def test_a_sender_suspended_mid_turn_is_refused_the_next_call(self):
        self.says(self.granted, 'hi')
        self.box_takes_the_next_turn()
        WorkspaceMembership.objects.filter(pk=self.grant_of.pk).update(status=Status.SUSPENDED)
        self.assertIn('Sentry is not one of your sources', self.ask().get('error', ''))
