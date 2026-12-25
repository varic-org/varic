"""A Teams message reaches the agent its trigger names: a channel mention or a direct message
starts it, the thread is one chat, the same delivery twice runs once, and the bot added to or
removed from a team updates the connection.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_teams_in
"""

from devtools import chat_channels
from devtools.models import AgentEvent, AgentTurn
from devtools.tests.test_teams_auth import CHANNEL, TEAM, TeamsCase, message

THREAD = f'{CHANNEL};messageid=1001'


class TeamsInTests(TeamsCase):
    def test_a_channel_mention_starts_the_agent_without_the_bots_own_mention(self):
        self.trigger()
        self.deliver(message())
        turn = AgentTurn.objects.get(agent_id=self.agent['id'])
        self.assertEqual(turn.prompt, 'Nishit: look at the logs')
        self.assertEqual(turn.reply_to, {'conversation': THREAD})
        self.assertEqual(turn.origin, 'Teams channel')

    def test_the_same_delivery_twice_runs_once(self):
        self.trigger()
        self.deliver(message())
        self.deliver(message())
        self.assertEqual(AgentEvent.objects.count(), 1)
        self.assertEqual(AgentTurn.objects.count(), 1)

    def test_a_reply_in_the_thread_goes_on_in_the_same_chat(self):
        self.trigger()
        self.deliver(message())
        first = AgentTurn.objects.get()
        self.deliver(message('and the errors?', id='1002', conv=THREAD, mention=False))
        later = AgentEvent.objects.order_by('id').last()
        self.assertEqual((later.agent_id, later.session), (first.agent_id, first.session))
        self.assertEqual(later.text, 'Nishit: and the errors?')

    def test_a_channel_message_that_names_nobody_and_has_no_chat_starts_nothing(self):
        self.trigger()
        self.deliver(message('just talking', mention=False))
        self.assertEqual(AgentEvent.objects.get().status, AgentEvent.Status.DROPPED)

    def test_another_person_mentioned_reaches_the_agent_as_a_name(self):
        self.trigger()
        activity = message('<at>Varic</at> ask <at>Ashwani</at> about it')
        activity['entities'].append({'type': 'mention', 'text': '<at>Ashwani</at>',
                                     'mentioned': {'id': '29:U2', 'name': 'Ashwani'}})  # fmt: skip
        self.deliver(activity)
        self.assertEqual(AgentTurn.objects.get().prompt, 'Nishit: ask @Ashwani about it')

    def test_a_direct_message_reaches_an_agent_set_for_any_channel_and_stays_one_chat(self):
        self.trigger(channel_id='*')
        self.deliver(message('hi there', conv='a:dm1', kind='personal', mention=False))
        first = AgentTurn.objects.get()
        self.assertEqual((first.prompt, first.reply_to, first.origin),
                         ('Nishit: hi there', {'conversation': 'a:dm1'}, 'Teams DM'))  # fmt: skip
        self.deliver(message('more', id='1002', conv='a:dm1', kind='personal', mention=False))
        self.assertEqual(AgentEvent.objects.order_by('id').last().session, first.session)

    def test_a_direct_message_is_not_taken_by_a_trigger_for_one_channel(self):
        self.trigger()
        self.deliver(message('hi', conv='a:dm1', kind='personal', mention=False))
        self.assertEqual(AgentEvent.objects.get().status, AgentEvent.Status.DROPPED)

    def test_the_bot_added_to_and_removed_from_a_team_updates_its_team_list(self):
        def install(action):
            return {'type': 'installationUpdate', 'action': action, 'id': 'i1',
                    'serviceUrl': 'https://smba.trafficmanager.net/emea/', 'channelId': 'msteams',
                    'from': {'id': '29:U1', 'name': 'Nishit'}, 'recipient': {'id': 'x'},
                    'conversation': {'id': TEAM, 'conversationType': 'channel'},
                    'channelData': {'tenant': {'id': self.conn.public_config['tenant_id']},
                                    'team': {'id': TEAM, 'name': 'Ops'}}}  # fmt: skip

        self.assertEqual(self.deliver(install('add')).status_code, 200)
        self.conn.refresh_from_db()
        self.assertEqual(self.conn.public_config['teams'], [{'id': TEAM, 'name': 'Ops'}])
        self.assertEqual(self.conn.public_config['installed_by'], 'Nishit')
        self.assertIsNotNone(self.conn.listened_at)
        self.deliver(install('remove'))
        self.conn.refresh_from_db()
        self.assertEqual(self.conn.public_config['teams'], [])
        self.assertFalse(AgentEvent.objects.exists())

    def test_the_bot_joining_a_team_as_a_member_is_an_install_too(self):
        activity = message(mention=False)
        activity.update(
            type='conversationUpdate', membersAdded=[{'id': activity['recipient']['id']}]
        )
        activity['channelData']['team']['name'] = 'Ops'
        self.deliver(activity)
        self.conn.refresh_from_db()
        self.assertEqual(self.conn.public_config['teams'], [{'id': TEAM, 'name': 'Ops'}])


class TriggerChannelTests(TeamsCase):
    def test_a_trigger_belongs_to_the_chat_app_its_channel_is_in(self):
        self.assertEqual(chat_channels.for_trigger('mention', {'channel_id': CHANNEL}).id, 'teams')
        self.assertEqual(chat_channels.for_trigger('mention', {'channel_id': 'C9'}).id, 'slack')

    def test_a_trigger_with_no_channel_names_every_app_it_could_listen_in(self):
        r = self.post('/api/agents/triggers/', {'agent_id': self.agent['id'], 'kind': 'mention',
                                                 'config': {}})  # fmt: skip
        self.assertEqual(r.status_code, 400)
        self.assertIn('Pick a Slack or Teams channel.', r.content.decode())
