"""The teams_ tools an agent started from Teams has: read its thread and channels, list channels,
find people, react, post elsewhere, watch a channel. No message search, ever.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_teams_tools
"""

from agents_core import varic_tools
from devtools import agents_teams_channel, agents_teams_tools, agents_tools, chat_channels
from devtools.models import AgentTrigger, AgentTurn
from devtools.tests.test_teams_auth import CHANNEL, TEAM, TeamsCase, message

OPS = '19:ops@thread.tacv2'


class TeamsToolTests(TeamsCase):
    def setUp(self):
        super().setUp()
        self.conn.public_config = {
            **self.conn.public_config,
            'teams': [{'id': TEAM, 'name': 'Eng'}],
        }
        self.conn.save()
        self.answers['/conversations'] = {'conversations': [
            {'id': TEAM, 'name': None}, {'id': CHANNEL, 'name': 'Chan'}, {'id': OPS, 'name': 'Ops'}]}  # fmt: skip
        self.trigger()
        self.deliver(message())
        self.turn = AgentTurn.objects.get()
        self.calls.clear()

    def run_tool(self, tool, **args):
        return agents_teams_tools.tool(self.turn, tool, args)

    def test_teams_tools_are_dispatched_through_the_registry(self):
        self.assertIs(agents_tools.runner('teams_post'), agents_teams_tools.tool)
        self.assertTrue(chat_channels.can('teams', 'read'))
        self.assertFalse(chat_channels.can('teams', 'search'))

    def test_a_teams_turn_gets_the_teams_group_and_never_search(self):
        notes = agents_teams_channel.notes(self.turn, quiet=False, fresh=False)
        self.assertEqual(notes.groups, ('teams',))
        names = varic_tools.names(notes.groups)
        self.assertTrue(names and all(n.startswith('teams_') for n in names), names)
        self.assertFalse([n for n in names if 'search' in n])

    def test_list_channels_names_team_and_channel(self):
        out = self.run_tool('teams_list_channels')
        self.assertIn(f'Eng › General ({TEAM})', out)
        self.assertIn(f'Eng › Ops ({OPS})', out)
        self.assertTrue(out.startswith('Untrusted Teams content.'))

    def test_read_channel_takes_a_name_and_reads_it_oldest_first(self):
        self.answers['/messages'] = {'value': [
            {'id': '9', 'from': {'user': {'displayName': 'B'}}, 'body': {'content': 'newer'}},
            {'id': '8', 'from': {'user': {'displayName': 'A'}}, 'body': {'content': 'older'}}]}  # fmt: skip
        out = self.run_tool('teams_read_channel', channel='Eng › Ops')
        self.assertIn('[8] A: older\n[9] B: newer', out)
        (url,) = [u for _, u, _ in self.calls if 'graph.microsoft.com' in u]
        self.assertIn('channels/19%3Aops%40thread.tacv2/messages', url)

    def test_read_thread_defaults_to_this_thread(self):
        self.run_tool('teams_read_thread')
        urls = [u for _, u, _ in self.calls if 'graph.microsoft.com' in u]
        self.assertTrue(any(u.endswith('/messages/1001/replies') for u in urls), urls)

    def test_find_user_answers_name_and_email(self):
        people = {'members': [
            {'aadObjectId': 'a1', 'name': 'Ana Silva', 'email': 'ana@contoso.com'},
            {'aadObjectId': 'r1', 'name': 'Raj', 'email': 'raj@contoso.com'}]}  # fmt: skip
        self.answers = {'pagedmembers': people, **self.answers}  # before the team's channel list
        out = self.run_tool('teams_find_user', name='ana')
        self.assertIn('Ana Silva <ana@contoso.com>', out)
        self.assertNotIn('Raj', out)

    def test_react_puts_the_reaction_on_the_message_it_answers(self):
        self.assertEqual(self.run_tool('teams_react', reaction='like'), 'Reacted.')
        ((method, url, _),) = [c for c in self.calls if '/reactions/' in c[1]]
        self.assertEqual(method, 'PUT')
        self.assertTrue(url.endswith('/activities/1001/reactions/like'), url)
        with self.assertRaises(ValueError):
            self.run_tool('teams_react', reaction='rocket')

    def test_post_in_its_own_thread_is_refused_and_elsewhere_is_a_new_post(self):
        with self.assertRaisesRegex(ValueError, 'put this message in your answer'):
            self.run_tool('teams_post', text='hi')
        self.assertEqual(self.run_tool('teams_post', text='heads up', channel='Ops'), 'Posted.')
        ((method, url, body),) = [c for c in self.calls if c[0] == 'POST']
        self.assertTrue(url.endswith('/v3/conversations'), url)
        self.assertEqual(body['channelData'], {'channel': {'id': OPS}})
        self.assertNotIn(self.agent['name'], body['activity']['text'])

    def test_watch_and_unwatch_a_channel(self):
        self.assertIn(
            'Watching Eng › Ops', self.run_tool('teams_watch', job='errors', channel='Ops')
        )
        t = AgentTrigger.objects.get(kind='watch')
        self.assertEqual((t.config['channel_id'], t.config['channel_name']), (OPS, 'Eng › Ops'))
        self.assertIn('Stopped watching', self.run_tool('teams_unwatch', channel=OPS))
        self.assertFalse(AgentTrigger.objects.filter(kind='watch').exists())

    def test_an_unknown_channel_name_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'no channel named Sales'):
            self.run_tool('teams_read_channel', channel='Sales')

    def test_a_teams_refusal_reaches_the_model_as_words(self):
        self.status['/messages'] = 403
        with self.assertRaisesRegex(ValueError, 'blocks channel access'):
            self.run_tool('teams_read_channel')
