"""A run uses its asker's access: the member who sent it in the app, or the member a Slack or
Teams sender is linked to (vouched, active here), else no person's (SYSTEM). A run nobody asked
for -- a schedule, a webhook, a GitHub event -- uses its agent's builder's while they are an
active member, else SYSTEM. The MCP server is faked; the rows, the seam and the box's door are real.

    infra/scripts/backend_tests.sh devtools.tests.test_asker_access
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_asker_access
"""

from django.contrib.auth.models import User

from .. import agents_inbox, agents_sources, connection_scope, outside_people
from ..connection_scope import SYSTEM
from ..models import Agent, AgentEvent, AgentTurn, WorkspaceMembership
from .test_agents_sources import SourcesCase, _dns
from .test_connection_access import member, restrict

setUpModule, tearDownModule = _dns.start, _dns.stop
Source, Status = AgentEvent.Source, WorkspaceMembership.Status


def turn_of(agent, source, sent_by=None, invoker=None, session=1):
    """A finished run of `agent` answering one event from `source`."""
    t = AgentTurn.objects.create(agent=agent, session=session, prompt='hi', sent_by=sent_by,
                                 status=AgentTurn.Status.DONE)  # fmt: skip
    AgentEvent.objects.create(agent=agent, session=session, turn=t, source=source,
                              status=AgentEvent.Status.DONE,
                              payload={'invoker': invoker} if invoker else {})  # fmt: skip
    return t


class AskerCase(SourcesCase):
    """Sentry is limited to `granted`; Linear is open to everyone. `builder` built the agent."""

    def setUp(self):
        super().setUp()
        self.ws = self.project.workspace
        self.granted, self.grant_of = member(self.ws, 'granted')
        self.other, _ = member(self.ws, 'other')
        self.builder, self.builder_of = member(self.ws, 'builder')
        restrict(self.sentry, self.grant_of)
        self.row = Agent.objects.get(pk=self.agent['id'])
        Agent.objects.filter(pk=self.row.pk).update(created_by=self.builder)
        self.row.refresh_from_db()

    def ids(self, turn):
        actor = agents_sources.actor_of(turn)
        return set(connection_scope.usable(actor, self.project).values_list('id', flat=True))

    def said(self, via, user, vouched=True):
        """A channel's claim for `user`, recorded (and linked by email when vouched)."""
        said = outside_people.claim(via, f'U-{user.username}', user.username, user.email, vouched)
        outside_people.record(self.ws.id, said)
        return said


class AnAppMember(AskerCase):
    def test_uses_their_own_access(self):
        self.assertEqual(self.ids(turn_of(self.row, Source.APP, self.granted)),
                         {self.sentry.id, self.linear.id})  # fmt: skip
        self.assertEqual(self.ids(turn_of(self.row, Source.APP, self.other)), {self.linear.id})


class AChatSender(AskerCase):
    def test_a_linked_member_gets_a_limited_source_in_slack_and_teams(self):
        for via, source in (('slack', Source.SLACK), ('teams', Source.TEAMS)):
            t = turn_of(self.row, source, invoker=self.said(via, self.granted))
            self.assertEqual(agents_sources.actor_of(t), self.granted, via)
            self.assertIn(self.sentry.id, self.ids(t), via)

    def test_a_linked_member_without_access_does_not(self):
        t = turn_of(self.row, Source.SLACK, invoker=self.said('slack', self.other))
        self.assertEqual(self.ids(t), {self.linear.id})

    def test_an_unlinked_sender_uses_no_persons_access_not_the_builders(self):
        restrict(self.sentry, self.builder_of)
        said = outside_people.claim('slack', 'U-stranger', 'Stranger', 'stranger@else.com', True)
        outside_people.record(self.ws.id, said)
        t = turn_of(self.row, Source.SLACK, invoker=said)
        self.assertIs(agents_sources.actor_of(t), SYSTEM)
        self.assertEqual(self.ids(t), {self.linear.id})

    def test_an_unvouched_claim_is_never_its_member(self):
        t = turn_of(self.row, Source.SLACK, invoker=self.said('slack', self.granted, vouched=False))
        self.assertIs(agents_sources.actor_of(t), SYSTEM)

    def test_a_member_suspended_or_of_another_workspace_counts_as_nobody(self):
        said = self.said('slack', self.granted)
        WorkspaceMembership.objects.filter(pk=self.grant_of.pk).update(status=Status.SUSPENDED)
        self.assertIs(
            agents_sources.actor_of(turn_of(self.row, Source.SLACK, invoker=said)), SYSTEM
        )

    def test_an_unvouched_message_from_a_vouched_admin_linked_ref_is_nobody(self):
        self.said('slack', self.granted)
        outside_people.link(
            outside_people.find(self.ws.id, self.said('slack', self.granted)), self.granted
        )
        said = outside_people.claim('slack', 'U-granted', 'granted', 'granted@example.com', False)
        self.assertIs(
            agents_sources.actor_of(turn_of(self.row, Source.SLACK, invoker=said)), SYSTEM
        )
        vouched = {**said, 'vouched': True}
        self.assertEqual(
            agents_sources.actor_of(turn_of(self.row, Source.SLACK, invoker=vouched)), self.granted
        )

    def test_a_chat_message_naming_nobody_uses_no_persons_access(self):
        restrict(self.sentry, self.builder_of)
        for source in (Source.SLACK, Source.TEAMS):
            self.assertIs(agents_sources.actor_of(turn_of(self.row, source)), SYSTEM, source)

    def test_a_claim_never_recorded_is_nobody(self):
        said = outside_people.claim('slack', 'U-new', 'New', 'granted@example.com', True)
        self.assertIs(
            agents_sources.actor_of(turn_of(self.row, Source.SLACK, invoker=said)), SYSTEM
        )

    def test_end_to_end_a_linked_slack_member_may_call_the_limited_source(self):
        said = self.said('slack', self.granted)
        self.spec()
        turn = AgentTurn.objects.latest('id')
        AgentTurn.objects.filter(pk=turn.pk).update(sent_by=None)
        turn.events.update(source=Source.SLACK, payload={'invoker': said})
        got = self.call('source_call', source='Sentry', tool='search_issues', args={'query': 'x'})
        self.assertIn('Sentry search_issues', got.get('text', ''), got)
        turn.events.update(payload={'invoker': self.said('slack', self.other)})
        got = self.call('source_call', source='Sentry', tool='search_issues', args={'query': 'x'})
        self.assertIn('Sentry is not one of your sources', got.get('error', ''))
        self.assertEqual(self.dialled, ['Sentry'])


class ARunNobodyAskedFor(AskerCase):
    def test_a_schedule_and_other_unattended_runs_use_the_builders_access(self):
        restrict(self.sentry, self.builder_of)
        for source in (Source.SCHEDULE, Source.PROACTIVE, Source.CHECK, Source.REVIEW):
            t = turn_of(self.row, source)
            self.assertEqual(agents_sources.actor_of(t), self.builder, source)
            self.assertIn(self.sentry.id, self.ids(t), source)

    def test_a_run_with_no_event_uses_the_builders_access(self):
        t = AgentTurn.objects.create(agent=self.row, session=9, prompt='x', status='done')
        self.assertEqual(agents_sources.actor_of(t), self.builder)

    def test_a_webhook_or_github_run_uses_the_builders_even_naming_a_member(self):
        for via in ('webhook', 'github'):
            t = turn_of(self.row, Source.WEBHOOK, invoker=self.said(via, self.granted))
            self.assertEqual(agents_sources.actor_of(t), self.builder, via)
            self.assertEqual(self.ids(t), {self.linear.id}, via)

    def test_a_builder_suspended_removed_or_deleted_leaves_no_persons_access(self):
        restrict(self.sentry, self.builder_of)
        WorkspaceMembership.objects.filter(pk=self.builder_of.pk).update(status=Status.SUSPENDED)
        self.assertIs(agents_sources.actor_of(turn_of(self.row, Source.SCHEDULE)), SYSTEM)
        WorkspaceMembership.objects.filter(pk=self.builder_of.pk).delete()
        self.assertIs(agents_sources.actor_of(turn_of(self.row, Source.SCHEDULE)), SYSTEM)
        Agent.objects.filter(pk=self.row.pk).update(created_by=None)
        self.row.refresh_from_db()
        self.assertIs(agents_sources.actor_of(turn_of(self.row, Source.SCHEDULE)), SYSTEM)

    def test_a_deactivated_builder_leaves_no_persons_access(self):
        User.objects.filter(pk=self.builder.pk).update(is_active=False)
        self.assertIs(agents_sources.actor_of(turn_of(self.row, Source.SCHEDULE)), SYSTEM)

    def test_end_to_end_a_scheduled_run_is_briefed_with_the_builders_sources(self):
        restrict(self.sentry, self.builder_of)
        self.client.force_login(self.other)
        self.spec()
        turn = AgentTurn.objects.latest('id')
        AgentTurn.objects.filter(pk=turn.pk).update(sent_by=None)
        turn.events.update(source=Source.SCHEDULE)
        got = self.call('sources')
        self.assertIn('Sentry (Read only)', got.get('text', ''), got)


class Steering(AskerCase):
    def test_a_steer_folds_only_into_its_own_askers_run(self):
        t = turn_of(self.row, Source.SLACK, invoker=self.said('slack', self.granted))
        self.assertEqual(agents_inbox._asker_of(t), (None, 'slack', 'U-granted'))
        same = AgentEvent(
            source=Source.SLACK, payload={'invoker': self.said('slack', self.granted)}
        )
        self.assertEqual(agents_inbox.asker(same), agents_inbox._asker_of(t))
        for e in (AgentEvent(source=Source.APP, sent_by_id=self.granted.pk),
                  AgentEvent(source=Source.SLACK, payload={'invoker': self.said('slack', self.other)})):  # fmt: skip
            self.assertNotEqual(agents_inbox.asker(e), agents_inbox._asker_of(t))
