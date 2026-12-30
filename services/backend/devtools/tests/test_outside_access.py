"""Who agents answer from outside the app: anyone by default; with "only Varic members", a person
asking from Slack or Teams gets a run only when the channel vouches for them and they are linked
to an active member. One refused gets no run, no usage and no sign the agent saw it; when they
asked the agent, one line (at most hourly per thread) says who to ask for an invite. Webhooks are
never gated by it: their secret URL is the permission.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_outside_access
"""

from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.test import tag
from django.utils import timezone

from devtools import outside_access
from devtools.agents_slack import _name as real_name
from devtools.models import (
    AgentEvent,
    AgentTurn,
    AgentUsage,
    OutsidePerson,
    Workspace,
    WorkspaceMembership,
)
from devtools.tests.test_cloud_agents import AgentCase
from devtools.tests.test_cloud_agents_slack import SlackCase
from devtools.tests.test_outside_people import WebhookClaimTests
from devtools.tests.test_teams_auth import TENANT, TeamsCase, message

Status = AgentEvent.Status
REFUSED = (
    "You're not a member of this Varic workspace, so I can't help here. "
    'Ask Asha (admin) to invite you.'
)
EMAILS = {'U1': 'nishit@acme.io', 'U2': 'ashwani@acme.io'}


def members_only(workspace):
    Workspace.objects.filter(pk=workspace.pk).update(outside_access=Workspace.OutsideAccess.MEMBERS)


def member(workspace, username, email, status=WorkspaceMembership.Status.ACTIVE):
    from django.contrib.auth.models import User

    u = User.objects.create_user(username, email, 'pw', first_name=username.title())
    WorkspaceMembership.objects.create(workspace=workspace, user=u, status=status)
    return u


@tag('desktop')
class SlackAccessTests(SlackCase):
    def setUp(self):
        super().setUp()
        self.user.first_name = 'Asha'
        self.user.save()
        self.ws = self.project.workspace

        def name(conn, uid, names):
            names[f'tz:{uid}'], names[f'email:{uid}'] = '', EMAILS.get(uid, '')
            return {'U1': 'Nishit', 'U2': 'Ashwani'}.get(uid, uid)

        named = mock.patch('devtools.agents_slack._name', name)
        named.start()
        self.addCleanup(named.stop)
        self.trigger('mention')

    def said(self, kind, event):
        with mock.patch('core.background.submit'), self.captureOnCommitCallbacks(execute=True):
            super().said(kind, event)

    def refusals(self):
        return [p for p in self.posts if p[1] == REFUSED]

    def test_by_default_anyone_gets_an_answer(self):
        self.mention()
        self.assertEqual(AgentTurn.objects.count(), 1)
        self.assertFalse(self.refusals())

    def test_members_only_answers_a_linked_active_member(self):
        members_only(self.ws)
        nishit = member(self.ws, 'nishit', 'nishit@acme.io')
        self.mention()
        self.assertEqual(AgentTurn.objects.count(), 1)
        self.assertEqual(OutsidePerson.objects.get(ref='U1').user_id, nishit.pk)
        self.assertFalse(self.refusals())

    def test_someone_with_no_account_is_told_who_to_ask_and_nothing_runs(self):
        members_only(self.ws)
        self.mention()
        e = AgentEvent.objects.get()
        self.assertEqual((e.status, e.error), (Status.DROPPED, outside_access.NOT_A_MEMBER))
        self.assertFalse(AgentTurn.objects.exists())
        self.assertFalse(AgentUsage.objects.exists())
        self.assertEqual(self.refusals(), [('C9', REFUSED, '1.0')])
        self.slack.add_reaction.assert_not_called()
        p = OutsidePerson.objects.get(ref='U1')
        self.assertIsNone(p.user_id)
        before = p.last_seen
        self.mention(ts='1.1', thread_ts='1.0')
        p.refresh_from_db()
        self.assertGreater(p.last_seen, before)

    def test_the_refusal_is_said_once_an_hour_per_thread(self):
        members_only(self.ws)
        self.mention(ts='1.0')
        cache.clear()  # each worker process has its own cache: the hour is kept on the person
        self.mention(ts='1.1', thread_ts='1.0')
        self.assertEqual(len(self.refusals()), 1)
        self.mention(ts='2.0')
        self.assertEqual(len(self.refusals()), 2)
        self.assertEqual(AgentEvent.objects.filter(status=Status.DROPPED).count(), 3)

    def test_a_removed_member_is_refused(self):
        members_only(self.ws)
        nishit = member(self.ws, 'nishit', 'nishit@acme.io')
        self.mention()
        WorkspaceMembership.objects.filter(user=nishit).update(
            status=WorkspaceMembership.Status.SUSPENDED
        )
        self.mention(ts='2.0')
        self.assertEqual(AgentTurn.objects.count(), 1)
        self.assertEqual(len(self.refusals()), 1)

    def test_no_email_means_no_member_so_refused(self):
        members_only(self.ws)
        member(self.ws, 'carol', 'carol@acme.io')
        self.said('mention', {'channel': 'C9', 'ts': '1.0', 'thread_ts': '1.0', 'user': 'U7',
                              'text': '<@UBOT> hi'})  # fmt: skip
        self.assertFalse(AgentTurn.objects.exists())
        self.assertEqual(len(self.refusals()), 1)

    def test_someone_from_another_slack_team_is_never_a_member(self):
        members_only(self.ws)
        member(self.ws, 'nishit', 'nishit@acme.io')
        self.said('mention', {'channel': 'C9', 'ts': '1.0', 'thread_ts': '1.0', 'user': 'U1',
                              'user_team': 'T2', 'text': '<@UBOT> hi'})  # fmt: skip
        self.assertFalse(AgentTurn.objects.exists())
        p = OutsidePerson.objects.get(ref='U1')
        self.assertEqual((p.vouched, p.user_id), (False, None))

    def test_an_untagged_channel_message_is_dropped_without_a_word(self):
        members_only(self.ws)
        self.trigger('match', words=['outage'])
        self.said('message', {'channel': 'C9', 'ts': '5.0', 'user': 'U1', 'text': 'outage in eu'})
        self.assertEqual(AgentEvent.objects.get().error, outside_access.NOT_A_MEMBER)
        self.assertFalse(self.posts)

    def test_a_watch_is_gated_before_the_decision_model_is_asked(self):
        members_only(self.ws)
        self.trigger('watch', prompt='outages')
        with (
            mock.patch('devtools.decide.which', return_value=('m', None)),
            mock.patch('devtools.decide.predicate', return_value=1.0) as predicate,
        ):
            self.said('message', {'channel': 'C9', 'ts': '5.0', 'user': 'U1', 'text': 'eu down'})
        predicate.assert_not_called()
        self.assertEqual(AgentEvent.objects.get().error, outside_access.NOT_A_MEMBER)
        self.assertFalse(self.posts)

    def test_a_routed_member_is_looked_up_in_slack_once(self):
        members_only(self.ws)
        member(self.ws, 'nishit', 'nishit@acme.io')
        self.trigger('router', routes=[{'name': 'Bugs', 'agent_id': self.agent['id']}],
                     model='acme/m:free')  # fmt: skip
        user = {'user': {'profile': {'display_name': 'Nishit', 'email': 'nishit@acme.io'}}}
        with mock.patch('devtools.agents_slack._name', real_name), \
                mock.patch('devtools.agents_slack._api', return_value=user) as api, \
                mock.patch('devtools.agents_router.classify',
                           return_value={'agent_id': self.agent['id']}):  # fmt: skip
            self.mention()
        self.assertEqual(AgentTurn.objects.count(), 1)
        self.assertEqual([c.args[1] for c in api.call_args_list].count('users.info'), 1)

    def test_a_router_is_gated_before_it_asks_a_model(self):
        members_only(self.ws)
        routes = [{'name': 'Bugs', 'agent_id': self.agent['id']}]
        self.trigger('router', routes=routes, model='acme/m:free')
        with mock.patch('devtools.agents_router.classify') as classify:
            self.mention()
        classify.assert_not_called()
        self.assertEqual(len(self.refusals()), 1)
        self.assertFalse(AgentTurn.objects.exists())


@tag('desktop')
class TeamsAccessTests(TeamsCase):
    def setUp(self):
        super().setUp()
        self.user.first_name = 'Asha'
        self.user.save()
        self.ws = self.project.workspace
        self.trigger()

    def deliver(self, activity, token=None):
        with mock.patch('core.background.submit'), self.captureOnCommitCallbacks(execute=True):
            return super().deliver(activity, token)

    def said(self):
        return [a['text'] for _, a in self.posts() if a.get('text') == REFUSED]

    def test_a_member_by_their_teams_email_is_answered_and_others_refused(self):
        members_only(self.ws)
        member(self.ws, 'nishit', 'nishit@acme.io')
        self.answers['members/U1'] = {'email': 'nishit@acme.io', 'tenantId': TENANT}
        self.deliver(message(id='1001'))
        self.assertEqual(AgentTurn.objects.count(), 1)
        self.calls.clear()
        self.deliver(message(id='1002', user='U9', name='Eve'))
        self.assertEqual(AgentTurn.objects.count(), 1)
        self.assertEqual(self.said(), [REFUSED])
        shown = [j.get('type') for _, u, j in self.calls if j] + [u for _, u, _ in self.calls]
        self.assertNotIn('typing', shown)
        self.assertFalse([u for u in shown if '/reactions/' in u])

    def test_teams_refusing_member_details_is_a_gap_and_refuses(self):
        members_only(self.ws)
        member(self.ws, 'nishit', 'nishit@acme.io')
        self.status['members/'] = 403
        self.assertEqual(outside_access.email_gaps(self.ws), [])
        self.deliver(message(id='1001'))
        self.assertFalse(AgentTurn.objects.exists())
        cache.clear()  # each worker process has its own cache: the refusal is kept on the row
        self.assertEqual(outside_access.email_gaps(self.ws), ['teams'])
        self.status.clear()
        self.answers['members/U1'] = {'email': 'nishit@acme.io', 'tenantId': TENANT}
        self.deliver(message(id='1002'))
        self.assertEqual(AgentTurn.objects.count(), 1)
        self.assertEqual(outside_access.email_gaps(self.ws), [])

    def test_a_refusal_no_one_has_seen_for_a_day_is_no_longer_a_gap(self):
        self.status['members/'] = 403
        self.deliver(message(id='1001'))
        self.assertEqual(outside_access.email_gaps(self.ws), ['teams'])
        with mock.patch('django.utils.timezone.now',
                        return_value=timezone.now() + timedelta(hours=25)):  # fmt: skip
            self.assertEqual(outside_access.email_gaps(self.ws), [])


@tag('desktop')
class WebhookAccessTests(AgentCase):
    hook, make, deliver = WebhookClaimTests.hook, WebhookClaimTests.make, WebhookClaimTests.deliver

    def test_members_only_never_gates_a_webhook_and_still_records_its_person(self):
        members_only(self.project.workspace)
        url = self.hook(prompt='go', person={'ref': 'user.id', 'email': 'user.email'}).json()['url']
        r = self.deliver(url, {'user': {'id': 'u1', 'email': 'a2@t.com'}})
        self.assertIn('turn_id', r.json())
        self.assertEqual(OutsidePerson.objects.get().ref, 'u1')

    def test_members_only_never_gates_github(self):
        from devtools.tests.test_agents_gh_trigger import PR

        members_only(self.project.workspace)
        url = self.make().json()['url']
        sender = {**PR, 'sender': {'id': 42, 'login': 'rahul', 'type': 'User'}}
        self.assertIn('turn_id', self.deliver(url, sender).json())
        self.assertEqual(OutsidePerson.objects.get().ref, '42')

    def test_a_webhook_that_names_no_one_still_runs(self):
        members_only(self.project.workspace)
        url = self.hook(prompt='go').json()['url']
        self.assertIn('turn_id', self.deliver(url, {'x': 1}).json())


@tag('desktop')
class WorkspaceSettingTests(SlackCase):
    def url(self):
        return f'/api/devtools/workspaces/{self.project.workspace_id}/'

    def read(self):
        rows = self.client.get('/api/devtools/workspaces/').json()
        return next(w for w in rows if w['id'] == self.project.workspace_id)

    def test_anyone_by_default_and_an_admin_changes_it(self):
        self.assertEqual(self.read()['outside_access'], 'anyone')
        r = self.client.patch(self.url(), {'outside_access': 'members'},
                              content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['outside_access'], 'members')
        bad = self.client.patch(self.url(), {'outside_access': 'nobody'},
                                content_type='application/json')  # fmt: skip
        self.assertEqual(bad.status_code, 422)

    def test_a_member_cannot_change_it(self):
        bob = member(self.project.workspace, 'bob', 'bob@t.com')
        self.client.force_login(bob)
        r = self.client.patch(self.url(), {'outside_access': 'members'},
                              content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 403)
        self.assertEqual(
            Workspace.objects.get(pk=self.project.workspace_id).outside_access, 'anyone'
        )

    def gaps(self):
        url = f'/api/devtools/workspaces/{self.project.workspace_id}/members/'
        return self.client.get(url).json()['outside_email_gaps']

    def test_slack_without_the_email_permission_is_a_gap_admins_see(self):
        self.assertEqual(self.gaps(), [])
        self.conn.public_config = {**self.conn.public_config,
                                   'slack_scopes': 'chat:write,users:read'}  # fmt: skip
        self.conn.save()
        self.assertEqual(self.gaps(), ['slack'])
        self.assertNotIn('outside_email_gaps', self.read())
        self.client.force_login(member(self.project.workspace, 'bob', 'bob@t.com'))
        self.assertEqual(self.gaps(), [])
        self.client.force_login(self.user)
        self.conn.public_config['slack_scopes'] += ',users:read.email'
        self.conn.save()
        self.assertEqual(self.gaps(), [])
