"""What the Teams bot reads: a Graph token of its own scope, only Microsoft's hosts, a team's real
channels for the picker, and a tenant that blocks channel access read as Not listening with a
stable reason code.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_teams_graph
"""

from unittest import mock

from django.test import SimpleTestCase

from devtools import teams_client, teams_graph, teams_status
from devtools.tests.test_teams_auth import GROUP, SVC, TEAM, TeamsCase, message

CHANNELS = {'conversations': [{'id': TEAM, 'name': None}, {'id': '19:ops@thread.tacv2',
                                                           'name': 'Ops'}]}  # fmt: skip


class GraphTokenTests(TeamsCase):
    def test_graph_is_asked_with_the_graph_scope_token(self):
        seen = []
        with mock.patch(
            'devtools.teams_client.token', side_effect=lambda *a: seen.append(a) or 't'
        ):
            teams_graph.channel_messages(self.conn, TEAM, TEAM)
        self.assertIn(teams_graph.SCOPE, [a[4] for a in seen])
        ((method, url, _),) = [c for c in self.calls if 'graph.microsoft.com' in c[1]]
        self.assertEqual(method, 'GET')
        self.assertTrue(url.startswith(f'{teams_graph.GRAPH}/teams/{GROUP}/channels/'), url)

    def test_a_token_never_goes_to_a_host_that_is_not_graph(self):
        for url in ('https://evil.example/v1.0/me', 'http://graph.microsoft.com/v1.0/me',
                    'https://graph.microsoft.com.evil.example/v1.0/me'):  # fmt: skip
            with self.subTest(url=url), self.assertRaises(teams_client.TeamsError):
                teams_graph.graph(self.conn, url)
        self.assertFalse(self.calls)

    def test_a_next_page_on_another_host_is_not_followed(self):
        self.answers['/messages'] = {
            'value': [{'id': '1'}],
            '@odata.nextLink': 'https://evil.example/x',
        }
        with self.assertRaises(teams_client.TeamsError):
            teams_graph.channel_messages(self.conn, TEAM, TEAM, top=5)
        self.assertFalse([c for c in self.calls if 'evil' in c[1]])


class TokenScopeTests(SimpleTestCase):
    def test_each_scope_keeps_its_own_cached_token(self):
        from django.core.cache import cache

        cache.clear()
        ok = mock.Mock(status_code=200, json=lambda: {'access_token': 'a', 'expires_in': 3600})
        with mock.patch('devtools.teams_client.requests.post', return_value=ok) as post:
            for scope in (teams_client.SCOPE, teams_graph.SCOPE, teams_graph.SCOPE):
                teams_client.token('t', 'a', 's', False, scope)
        self.assertEqual([c.kwargs['data']['scope'] for c in post.call_args_list],
                         [teams_client.SCOPE, teams_graph.SCOPE])  # fmt: skip


class ChannelAccessTests(TeamsCase):
    def state(self, **params):
        query = '&'.join(f'{k}={v}' for k, v in params.items())
        return self.client.get(f'/api/agents/teams/?workspace_id={self.project.workspace_id}'
                               f'&{query}').json()  # fmt: skip

    def test_a_403_on_a_channel_read_shows_not_listening_with_the_blocked_code(self):
        self.deliver(message())  # Teams has reached us
        self.status['/messages'] = 403
        with self.assertRaises(teams_graph.Blocked):
            teams_graph.channel_messages(self.conn, TEAM, TEAM)
        body = self.state()
        self.assertEqual((body['listening'], body['code'], body['reason']),
                         (False, 'channel_access_blocked', teams_status.BLOCKED))  # fmt: skip
        self.status.clear()
        teams_graph.channel_messages(self.conn, TEAM, TEAM)
        body = self.state()
        self.assertEqual((body['listening'], body['code']), (True, ''))

    def test_adding_the_bot_to_a_team_checks_channel_read_at_once(self):
        self.status['/messages'] = 403
        install = {'type': 'installationUpdate', 'action': 'add', 'id': 'i1', 'serviceUrl': SVC,
                   'channelId': 'msteams',
                   'from': {'id': '29:U1', 'name': 'Nishit'}, 'recipient': {'id': 'x'},
                   'conversation': {'id': TEAM, 'conversationType': 'channel'},
                   'channelData': {'tenant': {'id': self.conn.public_config['tenant_id']},
                                   'team': {'id': TEAM, 'name': 'Ops', 'aadGroupId': 'g-9'}}}  # fmt: skip
        self.assertEqual(self.deliver(install).status_code, 200)
        self.conn.refresh_from_db()
        self.assertIs(self.conn.public_config['rsc'], False)
        self.assertEqual(self.conn.public_config['groups'], {TEAM: 'g-9'})
        self.assertEqual(self.state()['code'], 'channel_access_blocked')

    def test_the_status_lists_each_teams_real_channels_when_asked(self):
        self.deliver(message())
        self.conn.refresh_from_db()
        self.conn.public_config = {
            **self.conn.public_config,
            'teams': [{'id': TEAM, 'name': 'Eng'}],
        }
        self.conn.save()
        self.answers['/conversations'] = CHANNELS
        self.assertNotIn('channels', self.state()['teams'][0])
        (team,) = self.state(channels='true')['teams']
        self.assertEqual(team['channels'], [{'id': TEAM, 'name': 'General'},
                                            {'id': '19:ops@thread.tacv2', 'name': 'Ops'}])  # fmt: skip

    def test_a_teams_group_is_asked_of_teams_once_and_kept(self):
        teams_graph.channel_messages(self.conn, TEAM, TEAM)
        teams_graph.channel_messages(self.conn, TEAM, TEAM)
        asked = [u for _, u, _ in self.calls if '/v3/teams/' in u]
        self.assertEqual(len(asked), 1)
        self.conn.refresh_from_db()
        self.assertEqual(self.conn.public_config['groups'], {TEAM: GROUP})
