"""Who started each run: the usage row's person, the per-agent "By person" group, and the
workspace's usage per person."""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from decimal import Decimal  # noqa: E402
from unittest import mock  # noqa: E402

from django.contrib.auth.models import User  # noqa: E402
from django.test import tag  # noqa: E402
from django.utils import timezone  # noqa: E402

from devtools import outside_people, slack_own_app  # noqa: E402
from devtools.agents_slack import _name as real_name  # noqa: E402
from devtools.factories import workspace_for  # noqa: E402
from devtools.models import (  # noqa: E402
    AgentEvent,
    AgentTrigger,
    AgentTurn,
    AgentUsage,
    EmailVerification,
    OutsidePerson,
    WorkspaceMembership,
)
from devtools.tests.test_agent_usage import UsageCase  # noqa: E402
from devtools.tests.test_cloud_agents_slack import SlackCase, addressed  # noqa: E402
from devtools.tests.test_cloud_agents_slack_watch import jev  # noqa: E402

Source, Via = AgentEvent.Source, AgentUsage.Via
NISHIT = {'via': 'slack', 'ref': 'U1', 'name': 'Nishit', 'email': 'Nishit@Acme.io', 'vouched': True}


class SlackInvokerTests(SlackCase):
    def setUp(self):
        super().setUp()
        emails = {'U1': 'nishit@acme.io', 'U2': 'ash@acme.io'}

        def name(conn, uid, names):
            names[f'email:{uid}'] = emails.get(uid, '')
            return {'U1': 'Nishit', 'U2': 'Ashwani'}.get(uid, uid)

        named = mock.patch('devtools.agents_slack._name', name)
        named.start()
        self.addCleanup(named.stop)

    def test_a_slack_message_keeps_its_sender_on_the_event_never_on_the_turn(self):
        self.trigger('mention')
        self.mention()
        turn = AgentTurn.objects.get()
        self.assertEqual(turn.events.get().payload['invoker'],
                         {'via': 'slack', 'ref': 'U1', 'name': 'Nishit', 'email': 'nishit@acme.io',
                          'vouched': True})  # fmt: skip
        self.assertNotIn('invoker', turn.settings)
        self.assertIsNone(turn.sent_by_id)

    def test_talk_in_a_watched_channel_invokes_no_one(self):
        from devtools.tasks import agent_slack_message

        self.trigger('watch', prompt='errors')
        with jev(0.9):
            agent_slack_message({'team_id': 'T1', 'channel': 'C9', 'user': 'U1', 'ts': '1.0',
                                 'text': 'checkout 500s'})  # fmt: skip
        self.assertNotIn('invoker', addressed()[0].payload)

    def test_users_info_keeps_the_email_with_the_name(self):
        user = {'real_name': 'Nishit', 'tz': 'Asia/Kolkata', 'profile': {'email': 'n@acme.io'}}
        names = {}
        with mock.patch('devtools.agents_slack._api', return_value={'user': user}):
            self.assertEqual(real_name(self.conn, 'U1', names), 'Nishit')
        self.assertEqual((names['tz:U1'], names['email:U1']), ('Asia/Kolkata', 'n@acme.io'))

    def test_a_token_without_users_read_email_still_connects(self):
        granted = ','.join(s for s in slack_own_app.SCOPES if s != 'users:read.email')
        slack_own_app.check_scopes(granted)
        self.assertIn('users:read.email', slack_own_app.SCOPES)


class PersonCase(UsageCase):
    def run_of(self, event=None, *payloads, **fields):
        turn = self.mkturn(**fields)
        for payload in payloads or ([{}] if event else []):
            AgentEvent.objects.create(source=event, agent_id=self.agent['id'], session=1,
                                      turn=turn, status=AgentEvent.Status.RUNNING, payload=payload)  # fmt: skip
        self.settle(turn, usage={'input': 10, 'output': 2, 'cost': 0.25, 'model': 'm'})
        return AgentUsage.objects.get(turn=turn)

    def member(self, username, email, status=WorkspaceMembership.Status.ACTIVE):
        u = User.objects.create_user(username, email, 'pw', first_name=username.title())
        WorkspaceMembership.objects.create(workspace=self.project.workspace, user=u, status=status)
        return u

    def person(self, row):
        p = row.person
        return (row.invoked_by_id, p.name if p else '', p.email if p else '', p.ref if p else '',
                row.via)  # fmt: skip


@tag('desktop')
class RowPersonTests(PersonCase):
    def test_an_app_message_is_its_sender_s(self):
        self.user.first_name, self.user.last_name = 'Ana', 'Rao'
        self.user.save()
        row = self.run_of(Source.APP, sent_by=self.user)
        self.assertEqual(self.person(row), (self.user.pk, '', '', '', Via.APP))

    def test_an_extension_build_is_its_builder_s(self):
        row = self.run_of(Source.EXTENSION, sent_by=self.user, source='trigger')
        self.assertEqual(self.person(row), (self.user.pk, '', '', '', Via.EXTENSION))

    def test_a_slack_person_is_matched_to_the_one_member_with_their_email(self):
        nishit = self.member('nishit', 'nishit@acme.io')
        turn_row = self.run_of(Source.SLACK, {'invoker': NISHIT}, source='trigger')
        self.assertEqual(self.person(turn_row),
                         (nishit.pk, 'Nishit', 'nishit@acme.io', 'U1', Via.SLACK))  # fmt: skip
        self.assertIsNone(AgentTurn.objects.get(pk=turn_row.turn_id).sent_by_id)

    def test_a_slack_person_who_is_no_active_member_here_stays_unmatched(self):
        invited = self.member('invited', 'nishit@acme.io', WorkspaceMembership.Status.INVITED)
        row = self.run_of(Source.SLACK, {'invoker': NISHIT}, source='trigger')
        self.assertEqual(self.person(row), (None, 'Nishit', 'nishit@acme.io', 'U1', Via.SLACK))
        WorkspaceMembership.objects.filter(user=invited).update(
            workspace=workspace_for(User.objects.create_user('o', 'o@t.com', 'pw')),
            status=WorkspaceMembership.Status.ACTIVE,
        )
        row = self.run_of(Source.SLACK, {'invoker': NISHIT}, source='trigger', session=2)
        self.assertIsNone(row.invoked_by_id)

    def test_the_last_person_of_a_batch_is_the_invoker_and_an_app_post_after_is_no_one_s(self):
        ash = {**NISHIT, 'ref': 'U2', 'name': 'Ashwani', 'email': ''}
        row = self.run_of(Source.SLACK, {'invoker': NISHIT}, {'invoker': ash}, {'app': 'B1'},
                          source='trigger')  # fmt: skip
        self.assertEqual(self.person(row), (None, 'Ashwani', '', 'U2', Via.SLACK))
        self.assertIsNone(self.run_of(Source.SLACK, {'app': 'B1'}, source='trigger',
                                      session=2).person)  # fmt: skip

    def test_a_channel_names_its_own_via(self):
        row = self.run_of(Source.WEBHOOK, {'invoker': {**NISHIT, 'via': 'teams'}}, source='trigger')
        self.assertEqual((row.via, row.person.via), ('teams', 'teams'))

    def test_the_turn_out_carries_no_invoker_email(self):
        row = self.run_of(Source.SLACK, {'invoker': NISHIT}, source='trigger')
        r = self.client.get(f'/api/agents/turns/{row.turn_id}/')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotIn('acme.io', r.content.decode().lower())
        self.assertEqual(row.person.email, 'nishit@acme.io')

    def test_a_member_who_never_proved_the_email_is_not_matched(self):
        claims = self.member('claims', 'nishit@acme.io')
        EmailVerification.objects.create(user=claims, email='nishit@acme.io', code='1', token='t')
        row = self.run_of(Source.SLACK, {'invoker': NISHIT}, source='trigger')
        self.assertIsNone(row.invoked_by_id)

    def test_a_schedule_is_no_person(self):
        t = AgentTrigger.objects.create(agent_id=self.agent['id'], kind='schedule', config={})
        row = self.run_of(Source.SCHEDULE, trigger=t, source='trigger')
        self.assertEqual(self.person(row), (None, '', '', '', Via.SCHEDULE))
        webhook = self.run_of(None, origin='webhook', source='trigger', session=2)
        self.assertEqual(webhook.via, Via.OTHER)

    def test_a_slack_run_is_labelled_with_its_person(self):
        self.run_of(Source.SLACK, {'invoker': NISHIT}, source='trigger', origin='Slack #ops')
        report = self.client.get(f'/api/agents/{self.agent["id"]}/usage/').json()
        self.assertEqual(report['recent'][0]['started_by'], 'Nishit (Slack, no account) in #ops')


@tag('desktop')
class PeopleReportTests(UsageCase):
    def outsider(self, ref, name='', email='', via='slack', vouched=True, **kw):
        return OutsidePerson.objects.create(workspace_id=self.project.workspace_id, via=via,
                                            ref=ref, name=name, email=email, vouched=vouched,
                                            last_seen=timezone.now(), **kw)  # fmt: skip

    def row(self, agent_id, cost, **person):
        return AgentUsage.objects.create(
            **{'session': 1, 'source': 'ui', **person}, agent_id=agent_id, status='done',
            input_tokens=10, output_tokens=5, cost_usd=Decimal(cost), priced_by='harness',
            ended_at=timezone.now(),
        )  # fmt: skip

    def test_by_person_groups_a_member_a_slack_person_and_nobody(self):
        a = self.agent['id']
        ash = self.outsider('U9', 'Ash', 'A@T.com', user=self.user, linked_how='auto')
        nishit = self.outsider('U1', 'Nishit', 'n@acme.io')
        self.row(a, '1', invoked_by=self.user, via='app')
        self.row(a, '2', invoked_by=self.user, person=ash, via='slack')
        self.row(a, '0.5', person=nishit, via='slack')
        self.row(a, '0.25', person=nishit, via='slack')
        self.row(a, '0.2', person=self.outsider('U7'), via='slack')
        self.row(a, '0.1', via='schedule')
        self.row(a, '0.05')
        got = self.client.get(f'/api/agents/{a}/usage/').json()['by_person']
        self.assertEqual([(p['person'], p['runs'], p['cost_usd'], p['tokens']) for p in got],
                         [('You', 2, 3.0, 30), ('Nishit', 2, 0.75, 30), ('Slack user U7', 1, 0.2, 15),
                          ('Not started by a person', 1, 0.1, 15),
                          ('Unknown (before tracking)', 1, 0.05, 15)])  # fmt: skip
        self.assertEqual([(p['kind'], p['via'], p['vouched']) for p in got],
                         [('member', '', True), ('outside', 'slack', True),
                          ('outside', 'slack', True), ('none', '', False),
                          ('unknown', '', False)])  # fmt: skip

    def test_linking_later_moves_past_runs_under_the_member_and_unlinking_moves_them_back(self):
        a = self.agent['id']
        nishit = self.outsider('U1', 'Nishit', 'n@acme.io')
        self.row(a, '1', invoked_by=self.user, via='app')
        self.row(a, '0.5', person=nishit, via='slack')
        report = lambda: [(p['person'], p['runs'], p['kind'])  # noqa: E731
                          for p in self.client.get(f'/api/agents/{a}/usage/').json()['by_person']]  # fmt: skip
        self.assertEqual(report(), [('You', 1, 'member'), ('Nishit', 1, 'outside')])
        outside_people.link(nishit, self.user)
        self.assertEqual(report(), [('You', 2, 'member')])
        outside_people.unlink(nishit)
        self.assertEqual(report(), [('You', 1, 'member'), ('Nishit', 1, 'outside')])

    def test_recent_runs_name_an_outside_person_with_their_channel(self):
        a = self.agent['id']
        rahul = self.outsider('U5', 'Rahul')
        turn = AgentTurn.objects.create(agent_id=a, prompt='hi', session=1, status='done',
                                        origin='Slack #support', source='trigger')  # fmt: skip
        self.row(a, '0.1', person=rahul, via='slack', turn=turn, source='trigger')
        hook = AgentTurn.objects.create(agent_id=a, prompt='hi', session=2, status='done',
                                        origin='webhook', source='trigger')  # fmt: skip
        bot = self.outsider('ci', 'ci-bot', via='webhook', vouched=False)
        self.row(a, '0.2', person=bot, via='webhook', turn=hook, source='trigger', session=2)
        recent = self.client.get(f'/api/agents/{a}/usage/').json()['recent']
        self.assertEqual(sorted(r['started_by'] for r in recent),
                         ['Rahul (Slack, no account) in #support', 'ci-bot (Webhook, not verified)'])  # fmt: skip
        outside_people.link(rahul, self.user)
        recent = self.client.get(f'/api/agents/{a}/usage/').json()['recent']
        self.assertIn('agents-u in #support', [r['started_by'] for r in recent])

    def test_a_run_names_its_outside_person_before_what_its_origin_says(self):
        from devtools.agent_usage import started_by

        rahul = outside_people.label(self.outsider('U5', 'Rahul'))
        nishit = outside_people.label(self.outsider('T1', 'Nishit', via='teams'))
        turn = AgentTurn(origin='Slack #support · Rahul K')
        self.assertEqual(started_by(turn, 'trigger', None, rahul),
                         'Rahul (Slack, no account) in #support')  # fmt: skip
        self.assertEqual(started_by(AgentTurn(origin='Teams channel'), 'trigger', None, nishit),
                         'Nishit (Teams, no account) in Teams channel')  # fmt: skip

    def test_people_sums_this_workspace_s_agents_per_person_and_nothing_else(self):
        a = self.agent['id']
        other = self.post('/api/agents/', {'name': 'Ops', 'project_id': self.project.id,
                                           'provider': 'openrouter', 'model': 'acme/m:free'}).json()  # fmt: skip
        self.row(a, '1', invoked_by=self.user, via='app')
        self.row(other['id'], '2', invoked_by=self.user, via='extension')
        self.row(a, '0.5', person=self.outsider('U1', 'Nishit', 'n@acme.io'), via='slack')
        self.row(self.elsewhere('Away')['id'], '9', invoked_by=self.user, via='app')
        r = self.client.get('/api/agents/usage/people/?days=7&tz=Asia/Kolkata')
        self.assertEqual(r.status_code, 200, r.content)
        me, nishit = r.json()
        self.assertEqual((me['name'], me['email'], me['via'], me['runs'], me['cost_usd']),
                         ('agents-u', 'a@t.com', ['app', 'extension'], 2, 3.0))  # fmt: skip
        self.assertEqual((me['input_tokens'], me['output_tokens']), (20, 10))
        self.assertEqual(me['agents'], [
            {'agent_id': other['id'], 'agent_name': 'Ops', 'runs': 1, 'cost_usd': 2.0},
            {'agent_id': a, 'agent_name': 'Helper', 'runs': 1, 'cost_usd': 1.0},
        ])  # fmt: skip
        self.assertEqual((nishit['name'], nishit['email'], nishit['via']),
                         ('Nishit', 'n@acme.io', ['slack']))  # fmt: skip

    def test_a_plain_member_sees_no_one_s_usage_per_person(self):
        self.row(self.agent['id'], '1', invoked_by=self.user, via='app')
        member = User.objects.create_user('plain', 'p@t.com', 'pw')
        WorkspaceMembership.objects.create(
            workspace_id=self.project.workspace_id, user=member,
            status=WorkspaceMembership.Status.ACTIVE, role=WorkspaceMembership.Role.MEMBER,
        )  # fmt: skip
        self.client.force_login(member)
        self.assertEqual(self.client.get('/api/agents/usage/people/').status_code, 403)
        r = self.client.get(f'/api/agents/{self.agent["id"]}/usage/')
        self.assertEqual((r.status_code, r.json()['by_person']), (200, []), r.content)

    def test_people_refuses_a_range_it_does_not_offer(self):
        self.assertEqual(self.client.get('/api/agents/usage/people/?days=3').status_code, 400)
