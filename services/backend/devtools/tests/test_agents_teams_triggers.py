"""Teams hears every channel message (channel read is part of the standard install) and starts
agents with Slack's rules: match on words, a watch on new posts the decision model says matter (one
chat, or a chat each for support), a router picking the agent, skip-others in a thread. A message
no trigger takes starts nothing and asks no model. Before answering, the agent reads the thread.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_teams_triggers
"""

from unittest import mock

from devtools import agents_teams, agents_teams_read, teams_graph
from devtools.models import AgentEvent, AgentTurn
from devtools.tests.test_teams_auth import CHANNEL, TEAM, TeamsCase, message

THREAD = f'{CHANNEL};messageid=1001'
Status = AgentEvent.Status


def decision(sure):
    """A decision model that says `sure` (None: no decision model at all)."""
    which = mock.patch(
        'devtools.decide.which', return_value=('llm' if sure is not None else '', '', '')
    )
    said = mock.patch('devtools.decide.predicate', return_value=sure or 0.0)
    return which, said


class TeamsTriggerTests(TeamsCase):
    def post_said(self, text, id='2001', conv=CHANNEL, **kw):
        self.deliver(message(text, id=id, conv=conv, mention=False, **kw))
        return AgentEvent.objects.order_by('id').last()

    def test_a_message_no_trigger_takes_starts_nothing_and_asks_no_model(self):
        self.trigger()  # a mention trigger only
        which, said = decision(0.9)
        with which as w, said as p:
            e = self.post_said('the deploy is failing')
        self.assertEqual(e.status, Status.DROPPED)
        w.assert_not_called()
        p.assert_not_called()
        self.assertFalse(AgentTurn.objects.exists())

    def test_a_match_starts_on_its_words_only(self):
        self.trigger('match', words=['outage'])
        self.assertEqual(self.post_said('lunch?', id='2001').status, Status.DROPPED)
        e = self.post_said('We have an OUTAGE in eu', id='2002')
        self.assertIsNotNone(e.turn_id)
        turn = AgentTurn.objects.get()
        self.assertTrue(turn.prompt.endswith('Nishit: We have an OUTAGE in eu'), turn.prompt)
        self.assertEqual(turn.reply_to, {'conversation': f'{CHANNEL};messageid=2002'})

    def test_a_watch_hears_new_posts_in_one_chat_and_the_model_decides(self):
        self.trigger('watch', prompt='failed deploys')
        which, said = decision(0.9)
        with which, said as p:
            self.post_said('deploy 41 failed', id='2001')
            self.post_said('deploy 42 failed', id='2002')
        first, second = AgentEvent.objects.order_by('id')
        self.assertEqual(first.session, second.session)
        self.assertIn('New message in the channel from Nishit:\ndeploy 41 failed', first.text)
        self.assertIn(agents_teams.WATCH_REMINDER, first.text)
        self.assertIn('failed deploys', p.call_args.args[1])

    def test_the_decision_model_saying_no_starts_nothing(self):
        self.trigger('watch', prompt='failed deploys')
        which, said = decision(0.1)
        with which, said:
            self.assertEqual(self.post_said('lunch at noon').status, Status.DROPPED)

    def test_a_watch_with_only_words_skips_posts_without_them(self):
        self.trigger('watch', prompt='x', only_words=True, words=['sev1'])
        which, said = decision(None)
        with which, said:
            self.assertEqual(self.post_said('hello', id='2001').status, Status.DROPPED)
            self.assertIsNotNone(self.post_said('sev1 in checkout', id='2002').turn_id)

    def test_a_reply_in_a_thread_does_not_start_a_watch(self):
        self.trigger('watch', prompt='x')
        which, said = decision(None)
        with which, said:
            e = self.post_said('more detail', id='2002', conv=THREAD)
        self.assertEqual(e.status, Status.DROPPED)

    def test_support_gives_each_post_its_own_chat_in_its_thread(self):
        self.trigger('watch', prompt='questions', own_chats=True)
        which, said = decision(None)
        with which, said:
            self.post_said('how do I log in?', id='2001')
            self.post_said('VPN is down', id='2002')
        first, second = AgentTurn.objects.order_by('id')
        self.assertNotEqual(first.session, second.session)
        self.assertEqual(second.reply_to, {'conversation': f'{CHANNEL};messageid=2002'})
        self.assertIn('Nishit: VPN is down', second.prompt)
        self.assertNotIn(agents_teams.WATCH_REMINDER, second.prompt)

    def test_skip_others_drops_a_thread_reply_meant_for_someone_else(self):
        self.trigger(skip_others=True)
        self.deliver(message())  # the mention that starts the thread's chat
        reply = message('<at>Ashwani</at> can you look', id='1002', conv=THREAD, mention=False)
        reply['entities'] = [{'type': 'mention', 'text': '<at>Ashwani</at>',
                              'mentioned': {'id': '29:U2', 'name': 'Ashwani'}}]  # fmt: skip
        self.deliver(reply)
        self.assertEqual(AgentEvent.objects.order_by('id').last().status, Status.DROPPED)

    def test_a_quiet_match_is_marked_quiet(self):
        self.trigger('match', words=['oops'], quiet=True)
        self.post_said('oops again')
        self.assertTrue(AgentTurn.objects.get().quiet)

    def test_a_router_starts_the_agent_it_picks(self):
        other = self.post('/api/agents/', {'name': 'Ops', 'project_id': self.project.id,
                                           'provider': 'openrouter', 'model': 'acme/m:free'}).json()  # fmt: skip
        self.trigger('router', routes=[{'name': 'ops', 'agent_id': other['id']}])
        with mock.patch('devtools.agents_router.classify',
                        return_value={'agent_id': other['id']}) as classify:  # fmt: skip
            self.deliver(message())
        self.assertEqual(classify.call_args.args[2], 'look at the logs')
        self.assertEqual(AgentTurn.objects.get().agent_id, other['id'])

    def test_a_router_that_cannot_tell_asks_in_the_thread(self):
        self.trigger('router', routes=[{'name': 'ops', 'agent_id': self.agent['id']}])
        with mock.patch('devtools.agents_router.classify', return_value={'agent_id': None}):
            self.deliver(message())
        self.assertEqual(AgentEvent.objects.get().status, Status.DROPPED)
        self.assertTrue(self.posts())

    def test_match_and_watch_triggers_validate_with_a_teams_channel(self):
        for kind, extra in (('match', {'words': ['x']}), ('watch', {'prompt': 'x'}),
                            ('router', {'routes': [{'name': 'a', 'agent_id': self.agent['id']}]})):  # fmt: skip
            self.trigger(kind, channel_name='Engineering › ' + 'a' * 200, **extra)


class TeamsThreadContextTests(TeamsCase):
    ROOT = {'id': '1001', 'messageType': 'message', 'from': {'user': {'displayName': 'Raj'}},
            'body': {'contentType': 'html', 'content': '<p>checkout is <b>slow</b></p>'}}  # fmt: skip
    REPLIES = {'value': [
        {'id': '1003', 'createdDateTime': '2026-12-24T10:03', 'from': {'user': {'displayName': 'Ana'}},
         'body': {'contentType': 'text', 'content': 'after the question'}},
        {'id': '1002', 'createdDateTime': '2026-12-24T10:02', 'from': {'user': {'displayName': 'Ana'}},
         'body': {'contentType': 'text', 'content': 'p95 is 4s'}},
    ]}  # fmt: skip

    def test_a_mention_in_a_thread_reads_the_thread_so_far_first(self):
        self.trigger()
        self.answers.update({'/replies': self.REPLIES, 'messages/1001': self.ROOT})
        self.deliver(message('<at>Varic</at> why?', id='1003', conv=THREAD))
        prompt = AgentTurn.objects.get().prompt
        self.assertTrue(
            prompt.startswith(f'Teams thread so far\n{agents_teams_read.OUTSIDE}\n'), prompt
        )
        self.assertIn('[1001] Raj: checkout is slow\n[1002] Ana: p95 is 4s', prompt)
        self.assertNotIn('after the question', prompt)
        self.assertTrue(prompt.endswith('Request: Nishit: why?'), prompt)

    def test_a_blocked_thread_read_says_so_but_only_general_marks_the_tenant_blocked(self):
        self.trigger()
        self.status['/replies'] = 403
        self.deliver(message('<at>Varic</at> why?', id='1003', conv=THREAD))
        self.assertIn('Teams context unavailable (Your Teams admin blocks channel access for apps)',
                      AgentTurn.objects.get().prompt)  # fmt: skip
        self.conn.refresh_from_db()
        self.assertIsNot(self.conn.public_config.get('rsc'), False)  # maybe a private channel
        self.status['/messages'] = 403
        teams_graph.probe(self.conn, TEAM)
        self.conn.refresh_from_db()
        self.assertIs(self.conn.public_config['rsc'], False)

    def test_a_direct_message_reads_no_history(self):
        self.trigger(channel_id='*')
        self.deliver(message('hi', conv='a:dm1', kind='personal', mention=False))
        self.assertEqual(AgentTurn.objects.get().prompt, 'Nishit: hi')
        self.assertFalse([c for c in self.calls if 'graph.microsoft.com' in c[1]])

    def test_an_anywhere_trigger_hears_the_app_it_names_and_any_when_it_names_none(self):
        self.trigger(channel_id='*', app='slack')
        self.deliver(message('hi', conv='a:dm1', kind='personal', mention=False))
        self.assertFalse(AgentTurn.objects.exists())
        self.trigger(channel_id='*', app='teams')
        self.deliver(message('hi', id='1002', conv='a:dm1', kind='personal', mention=False))
        self.assertEqual(AgentTurn.objects.count(), 1)

    def test_a_trigger_names_only_an_app_its_kind_listens_in(self):
        for config in ({'app': 'nope'}, {'app': ''}):
            body = {'agent_id': self.agent['id'], 'kind': 'mention',
                    'config': {'channel_id': '*', **config}}  # fmt: skip
            r = self.post('/api/agents/triggers/', body)
            self.assertEqual(r.status_code, 400, (config, r.content))
        body = {'agent_id': self.agent['id'], 'kind': 'schedule',
                'config': {'time': '09:00', 'tz': 'UTC', 'prompt': 'x', 'app': 'teams'}}  # fmt: skip
        self.assertEqual(self.post('/api/agents/triggers/', body).status_code, 400)
        body = {'agent_id': self.agent['id'], 'kind': 'mention',
                'config': {'channel_id': 'C9', 'app': 'teams'}}  # fmt: skip
        r = self.post('/api/agents/triggers/', body)
        self.assertEqual(
            (r.status_code, r.json()['detail']), (400, 'That channel is not in Teams.')
        )

    def test_lines_keep_the_newest_inside_the_budget(self):
        many = [{'id': str(i), 'from': {'user': {'displayName': 'A'}},
                 'body': {'contentType': 'text', 'content': 'x' * 50}} for i in range(10)]  # fmt: skip
        out = agents_teams_read.lines(many, budget=200)
        self.assertIn('[9] A:', out)
        self.assertNotIn('[0] A:', out)
        self.assertIn('omitted by context limit', out)
