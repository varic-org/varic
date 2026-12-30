"""Which chat person the channel vouches for: a Slack sender only when their team (the event's,
else their home team as Slack gives it) is the connection's; a Teams sender only when Teams says their tenant is the connection's,
matched by the email Teams gives (never a sign-in name). Teams' answer about a person is kept a
day, its refusal five minutes, and a failure not at all.

Run: SQLITE_LANE_ALL=1 bash infra/scripts/backend_tests_sqlite.sh devtools.tests.test_outside_vouching
"""

import time
from unittest import mock

import requests
from django.test import tag

from devtools import teams_client
from devtools.agents_slack import _name as real_name  # before any case patches it
from devtools.models import AgentTurn, OutsidePerson, WorkspaceMembership
from devtools.tests.test_cloud_agents_slack import SlackCase
from devtools.tests.test_teams_auth import CHANNEL, TENANT, TeamsCase, message


def later(seconds):
    now = time.time() + seconds
    return mock.patch('time.time', return_value=now)


@tag('desktop')
class SlackVouchTests(SlackCase):
    def setUp(self):
        super().setUp()
        self.trigger('mention')

    def vouched(self, **event):
        self.said('mention', {'channel': 'C9', 'ts': event.pop('ts'), 'user': 'U1',
                              'text': '<@UBOT> hi', **event})  # fmt: skip
        return OutsidePerson.objects.get(ref='U1').vouched

    def test_only_a_sender_of_the_connection_s_own_team_is_vouched_for(self):
        self.assertFalse(self.vouched(ts='1.0', user_team=''))
        self.assertFalse(self.vouched(ts='2.0', user_team='T2'))
        self.assertTrue(self.vouched(ts='3.0', user_team='T1'))

    def test_with_no_team_in_the_event_the_home_team_slack_gives_decides(self):
        self.teams['U1'] = 'T2'
        self.assertFalse(self.vouched(ts='4.0', user_team=''))
        OutsidePerson.objects.all().delete()
        self.teams['U1'] = 'T1'
        self.assertTrue(self.vouched(ts='5.0', user_team=''))

    def test_slack_s_home_team_comes_from_users_info(self):
        answer = {'user': {'real_name': 'Ana', 'team_id': 'T1', 'profile': {'email': 'a@x.io'}}}
        names = {}
        with mock.patch('devtools.agents_slack._api', return_value=answer):
            self.assertEqual(real_name(None, 'U1', names), 'Ana')
        self.assertEqual((names['team:U1'], names['email:U1']), ('T1', 'a@x.io'))

    def test_a_name_slack_would_not_give_carries_no_team(self):
        names = {}
        with mock.patch('devtools.agents_slack._api', side_effect=ValueError):
            self.assertEqual(real_name(None, 'U1', names), 'U1')
        self.assertEqual(names['team:U1'], '')

    def test_the_slack_event_s_source_team_counts_when_it_names_no_user_team(self):
        from devtools.agents_slack_in import _parse

        _, body = _parse({'type': 'app_mention', 'channel': 'C9', 'ts': '1.0', 'user': 'U1',
                          'source_team': 'T1', 'text': 'hi'}, 'T1')  # fmt: skip
        self.assertEqual(body['user_team'], 'T1')


@tag('desktop')
class TeamsVouchTests(TeamsCase):
    def setUp(self):
        super().setUp()
        self.trigger()
        from django.contrib.auth.models import User

        self.nishit = User.objects.create_user('nishit', 'nishit@acme.io', 'pw')
        WorkspaceMembership.objects.create(workspace=self.project.workspace, user=self.nishit,
                                           status=WorkspaceMembership.Status.ACTIVE)  # fmt: skip

    def person(self, answer, id='1001'):
        self.answers['members/U1'] = answer
        self.deliver(message(id=id))
        return OutsidePerson.objects.get(ref='U1')

    def test_a_sender_of_the_connection_s_tenant_is_vouched_and_matched_by_email(self):
        p = self.person({'email': 'nishit@acme.io', 'userPrincipalName': 'n@x', 'tenantId': TENANT})
        self.assertEqual((p.vouched, p.user_id), (True, self.nishit.pk))

    def test_a_sender_of_another_tenant_is_not_vouched_for(self):
        p = self.person({'email': 'nishit@acme.io', 'tenantId': 'other-tenant'})
        self.assertEqual((p.vouched, p.user_id), (False, None))

    def test_no_tenant_said_is_not_vouched_for(self):
        p = self.person({'email': 'nishit@acme.io'})
        self.assertEqual((p.vouched, p.user_id), (False, None))

    def test_a_sign_in_name_alone_never_links(self):
        p = self.person({'userPrincipalName': 'nishit@acme.io', 'tenantId': TENANT})
        self.assertEqual((p.email, p.user_id), ('', None))
        self.assertEqual(AgentTurn.objects.count(), 1)


@tag('desktop')
class TeamsMemberLookupTests(TeamsCase):
    def lookups(self):
        return sum(1 for m, u, _ in self.calls if m == 'GET' and '/members/' in u)

    def ask(self):
        return teams_client.member(self.conn, CHANNEL, 'U1')

    def test_an_answer_is_kept_a_day(self):
        self.answers['members/U1'] = {'email': 'n@acme.io', 'tenantId': TENANT}
        self.assertEqual(self.ask(), {'email': 'n@acme.io', 'tenant': TENANT})
        self.ask()
        self.assertEqual(self.lookups(), 1)
        with later(23 * 3600):
            self.ask()
        self.assertEqual(self.lookups(), 1)
        with later(25 * 3600):
            self.ask()
        self.assertEqual(self.lookups(), 2)

    def test_a_refusal_is_kept_five_minutes(self):
        self.status['members/'] = 403
        self.assertEqual(self.ask(), {'email': '', 'tenant': ''})
        self.ask()
        self.assertEqual(self.lookups(), 1)
        with later(6 * 60):
            self.ask()
        self.assertEqual(self.lookups(), 2)

    def test_a_failure_is_never_kept(self):
        for code in (404, 429, 500):
            self.status['members/'] = code
            self.ask()
            self.ask()
        self.assertEqual(self.lookups(), 6)
        with mock.patch('devtools.teams_client.requests.request',
                        side_effect=requests.ConnectionError('down')):  # fmt: skip
            self.assertEqual(self.ask(), {'email': '', 'tenant': ''})
        self.status.clear()
        self.answers['members/U1'] = {'email': 'n@acme.io', 'tenantId': TENANT}
        self.assertEqual(self.ask()['email'], 'n@acme.io')
