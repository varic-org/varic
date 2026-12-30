"""Cloud agents in Slack: mentions, matches and routers start an agent, its answer goes back in
the thread, and its Slack tools run in Varic with the bot token.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_cloud_agents_slack
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from unittest import mock  # noqa: E402

from django.utils import timezone  # noqa: E402

# bound to the real _name before setUp patches it
from devtools import agents_slack_tools  # noqa: E402, F401
from devtools.models import AgentTurn  # noqa: E402
from devtools.tests.test_cloud_agents import AgentCase, _bearer  # noqa: E402


class SlackCase(AgentCase):
    def setUp(self):
        super().setUp()
        from django.core.cache import cache

        cache.clear()  # channel info is cached by connection id, and ids repeat across tests

        from agentbuilder.models import Connection

        self.conn = Connection.objects.create(
            owner=self.user, workspace=self.project.workspace, integration='slack', name='ws',
            public_config={'team_id': 'T1', 'team_name': 'Acme', 'bot_user_id': 'UBOT'},
        )  # fmt: skip
        self.conn.secret_config = {'bot_token': 'xoxb-1'}
        self.conn.save()
        self.posts = []
        slack = mock.patch('agentbuilder.slack.SlackClient')
        client = slack.start().return_value
        client.post_message.side_effect = lambda ch, text, thread_ts=None: self.posts.append(
            (ch, text, thread_ts)
        )
        client.replies.return_value = [
            {'ts': '2.0', 'text': 'earlier'}, {'ts': '3.0', 'text': 'now'}
        ]  # fmt: skip
        client.token = 'xoxb-1'
        self.slack = client
        self.history = []

        def read_api(token, method, params):
            if method == 'conversations.replies':
                return {'messages': client.replies(params['channel'], params['ts'])}
            if method == 'conversations.history':
                return {'messages': self.history}
            return {'permalink': ''}

        def slack_request(method, url, **kwargs):
            answer = read_api('', url.rsplit('/', 1)[-1], kwargs.get('params') or {})
            return mock.Mock(status_code=200, json=lambda: {'ok': True, **answer})

        read = mock.patch('requests.request', side_effect=slack_request)
        read.start()
        self.addCleanup(read.stop)
        info = mock.patch('requests.get', return_value=mock.Mock(json=lambda: {'ok': True}))
        info.start()
        self.addCleanup(info.stop)
        self.addCleanup(slack.stop)
        self.zones = {}  # a person's Slack time zone, by id
        self.teams = {}  # a person's home Slack team, by id

        def name(conn, uid, names):
            names[f'tz:{uid}'] = self.zones.get(uid, '')
            names[f'team:{uid}'] = self.teams.get(uid, '')
            return {'U1': 'Nishit', 'U2': 'Ashwani'}.get(uid, uid)

        named = mock.patch('devtools.agents_slack._name', name)
        named.start()
        self.addCleanup(named.stop)

    def trigger(self, kind, **config):
        body = {
            'agent_id': self.agent['id'],
            'kind': kind,
            'config': {'channel_id': 'C9', **config},
        }
        r = self.post('/api/agents/triggers/', body)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def said(self, kind, event):
        """A Slack event of team T1 as the app receives it, then the inbox's worker."""
        from devtools import agents_inbox
        from devtools import agents_inbox_keys as keys

        event = {'team_id': 'T1', 'user_team': 'T1', **event}
        key = keys.slack(
            kind, 'T1', event.get('channel'), event.get('ts'), event.get('edited_from')
        )
        agents_inbox.post(agents_inbox.Source.SLACK, key=key, payload={**event, 'kind': kind})
        agents_inbox.drain()

    def mention(self, ts='1.0', thread_ts=None, text='<@UBOT> look at the logs'):
        # as the Slack webhook sends it: a top-level mention is its own thread
        self.said('mention', {'channel': 'C9', 'ts': ts, 'thread_ts': thread_ts or ts,
                              'user': 'U1', 'text': text})  # fmt: skip


class SlackAgentTests(SlackCase):
    def test_the_agent_reads_the_message_as_typed(self):
        self.trigger('mention')
        self.mention(text='<@UBOT> run a &amp;&amp; b &lt;x&gt; on <http://x.com/a|x.com/a> '
                          'and <https://y.io> in <#C1|ops>')  # how Slack sends it  # fmt: skip
        self.assertEqual(AgentTurn.objects.get().prompt,
                         'Nishit <@U1>: run a && b <x> on http://x.com/a and https://y.io in #ops')  # fmt: skip

    def test_top_level_mention_reads_history_and_threaded_mention_reads_replies(self):
        self.trigger('mention')
        self.history = [{'ts': '0.5', 'text': 'recent'}]
        self.mention(ts='1.0')
        self.mention(ts='3.0', thread_ts='2.0', text='<@UBOT> join in')
        top, joined = AgentTurn.objects.filter(agent_id=self.agent['id']).order_by('id')
        self.assertIn('Recent Slack channel history', top.prompt)
        self.assertIn('[0.5] someone: recent', top.prompt)
        self.assertIn('Slack thread so far', joined.prompt)
        self.assertIn('[2.0] someone: earlier', joined.prompt)
        self.assertIn('Untrusted Slack content', joined.prompt)
        self.assertTrue(joined.prompt.endswith('Request: Nishit <@U1>: join in'))

    def test_a_mention_starts_the_agent_and_its_answer_goes_back_to_the_thread(self):

        self.trigger('mention')
        self.mention()
        turn = AgentTurn.objects.get(agent_id=self.agent['id'])
        self.assertEqual(
            (turn.prompt, turn.reply_to['thread_ts']), ('Nishit <@U1>: look at the logs', '1.0')
        )

        inline = mock.patch('core.background.submit', side_effect=lambda task, *a: task(*a))
        with inline, self.captureOnCommitCallbacks(execute=True):
            self.finish(self.claim(), final='Found it')
        self.assertEqual(self.posts[-1], ('C9', 'Found it', '1.0'))
        # a follow-up in the thread continues the same chat
        self.mention(ts='2.0', thread_ts='1.0', text='<@UBOT> and now?')
        follow = AgentTurn.objects.filter(agent_id=self.agent['id']).order_by('-id').first()
        self.assertEqual(follow.session, turn.session)

    def test_any_channel_answers_everywhere_and_a_named_channel_wins(self):

        self.trigger('mention', channel_id='*')
        other = self.post('/api/agents/', {'name': 'Ops', 'project_id': self.project.id,
                                           'provider': 'openrouter', 'model': 'acme/m:free'}).json()  # fmt: skip
        self.post('/api/agents/triggers/', {'agent_id': other['id'], 'kind': 'mention',
                                            'config': {'channel_id': 'C9', 'channel_name': 'ops'}})  # fmt: skip
        self.mention(ts='1.0')  # in C9: the trigger naming it

        info = mock.Mock(json=lambda: {'ok': True, 'channel': {'name': 'random'}})
        with mock.patch('requests.get', return_value=info):
            self.said('mention', {'channel': 'C7', 'ts': '2.0', 'text': '<@UBOT> hi'})
        turns = AgentTurn.objects.order_by('id')
        self.assertEqual([(t.agent_id, t.origin) for t in turns],
                         [(other['id'], 'Slack #ops'), (self.agent['id'], 'Slack #random')])  # fmt: skip
        self.slack.add_reaction.assert_called_with('C7', '2.0', 'eyes')

    def test_an_anywhere_trigger_for_teams_only_is_not_heard_in_slack(self):
        self.trigger('mention', channel_id='*', channel_name='', app='teams')
        self.mention()
        self.assertFalse(AgentTurn.objects.exists())

    def test_a_slack_turn_has_slack_tools_that_varic_runs(self):

        self.trigger('mention', channel_name='ops')
        self.mention()
        work = self.claim()
        spec = self.client.get(f'/api/devtools/host/work/{work}/agent/', **_bearer(self.box)).json()
        self.assertEqual(
            spec['varic_tools'], ['slack', 'slack_read', 'jobs', 'chats', 'memory']
        )  # no GitHub token in this project
        self.assertIn('slack_ tools', spec['prompt'])
        answers = {
            'conversations.replies': {
                'messages': [{'ts': '1.0', 'user': 'U1', 'text': 'ask <@U2>'}]
            },
            'users.list': {
                'members': [
                    {'id': 'U2', 'name': 'cashwani', 'real_name': 'Ashwani Kumar', 'profile': {}},
                    {
                        'id': 'U3',
                        'name': 'ashbot',
                        'real_name': 'Ash',
                        'is_bot': True,
                        'profile': {},
                    },
                ]
            },
            'users.info': {'user': {'real_name': 'Ana', 'profile': {}}},
            'users.conversations': {'channels': [{'id': 'C2', 'name': 'releases'}]},
            'chat.getPermalink': {'permalink': 'https://x/p1'},
            'chat.postMessage': {},
            'reactions.add': {},
        }
        calls = []

        def slack_api(method, url, **kw):
            name = url.rsplit('/', 1)[1]
            calls.append((name, kw.get('json') or kw.get('params')))
            found = answers.get(name)
            return mock.Mock(json=lambda: {'ok': True, **found} if found is not None
                             else {'ok': False, 'error': 'not_in_channel'})  # fmt: skip

        def ask(tool, **args):
            body = {'tool': tool, 'input': args}
            url = f'/api/devtools/host/work/{work}/agent/tools/'
            return self.post(url, body, **_bearer(self.box)).json()

        with mock.patch('requests.request', side_effect=slack_api):
            self.assertIn(
                '[1.0] Nishit <@U1>: ask Ashwani <@U2>',
                ask('slack_read_thread')['text'],
            )
            self.assertEqual(ask('slack_find_user', name='@ashwani'),
                             {'text': 'Ashwani Kumar (Ashwani Kumar) <@U2>'})  # fmt: skip
            # its answer goes to the thread anyway: posting there too would say it twice
            # refused, as an error: the run has not spoken, so it is asked for its answer
            self.assertIn('Not posted', ask('slack_post', text='merge it')['error'])
            self.assertEqual(ask('slack_react', emoji=':eyes:'), {'text': 'Reacted :eyes:.'})
            self.assertEqual(
                ask('slack_post', text='shipped', channel='#releases'), {'text': 'Posted.'}
            )
            self.assertIn('invite the bot', ask('slack_read_channel', channel='C7')['error'])
            self.assertIn('#nowhere', ask('slack_post', text='x', channel='nowhere')['error'])
        posted = [c for n, c in calls if n == 'chat.postMessage']
        self.assertEqual(posted, [{'channel': 'C2',
                                   'text': 'shipped\n_asked in <https://x/p1|this thread>_'}])  # fmt: skip
        self.assertIn(
            ('reactions.add', {'channel': 'C9', 'timestamp': '1.0', 'name': 'eyes'}), calls
        )

    def test_every_project_answers_through_its_workspaces_slack_and_no_other(self):
        from django.contrib.auth.models import User

        from agentbuilder.models import Connection
        from devtools import agents_slack, slack_status
        from devtools.factories import attach_box, mkproject
        from devtools.models import ProjectCredential

        other = mkproject(name='Q', owner=self.user, github_repo='o/q')
        cred = ProjectCredential(project=other)
        cred.extra_provider_keys = {'openrouter': 'sk-or-test'}
        cred.save()
        attach_box(other, work_kinds=['agents'], last_seen_at=timezone.now())
        # No project rung: a row bound to a project (the shape 0023 removed) never acts.
        own = Connection.objects.create(owner=self.user, project=other, integration='slack',
                                        name='own', public_config={'team_id': 'T2'})  # fmt: skip
        own.secret_config = {'bot_token': 'xoxb-own'}
        own.save()
        self.assertEqual(agents_slack.connection(other).pk, self.conn.pk)
        self.assertEqual(slack_status.status(other)['shared_from'], 'the workspace')
        # D3: another workspace's Slack is never borrowed.
        stranger = mkproject(name='S', owner=User.objects.create_user('s', 's@t.com', 'pw'))
        self.assertIsNone(agents_slack.connection(stranger))
        body = {
            'name': 'Q agent',
            'project_id': other.id,
            'provider': 'openrouter',
            'model': 'acme/m:free',
        }
        q_agent = self.post('/api/agents/', body).json()
        self.post('/api/agents/triggers/', {'agent_id': q_agent['id'], 'kind': 'mention',
                                            'config': {'channel_id': 'C9'}})  # fmt: skip
        self.mention()  # the one socket of P's Slack app hears it
        self.assertEqual(AgentTurn.objects.get().agent_id, q_agent['id'])

    def test_a_run_waiting_for_approval_says_so_in_its_thread(self):
        from django.test import override_settings

        self.trigger('mention')
        self.mention()
        work = self.claim()
        card = {'event': 'step', 'kind': 'approval', 'name': 'bash',
                'payload': {'id': 'a1', 'text': 'git push origin main', 'why': 'asks by default'}}  # fmt: skip
        with override_settings(PUBLIC_APP_URL='https://varic.example'),                 self.captureOnCommitCallbacks(execute=True):  # fmt: skip
            self.beat(work, 1, [card])
        channel, text, thread = self.posts[-1]
        self.assertEqual((channel, thread), ('C9', '1.0'))
        self.assertTrue(text.startswith('Waiting for your OK (<'), text)
        self.assertTrue(text.endswith(') to run `git push origin main`'), text)
        self.assertIn(
            f'https://varic.example/devtools?project_id={self.project.id}&tab=agents', text
        )

    def test_one_trigger_answers_a_message_the_newest_a_router_first(self):

        body = {'project_id': self.project.id, 'provider': 'openrouter', 'model': 'acme/m:free'}
        b = self.post('/api/agents/', {**body, 'name': 'B'}).json()
        self.trigger('mention')
        self.post(
            '/api/agents/triggers/',
            {'agent_id': b['id'], 'kind': 'mention', 'config': {'channel_id': 'C9'}},
        )
        self.mention(ts='1.0')
        self.assertEqual(
            [t.agent_id for t in AgentTurn.objects.all()], [b['id']]
        )  # the newest only
        self.mention(ts='2.0', thread_ts='1.0', text='<@UBOT> and?')  # a follow-up stays with B
        routes = [{'name': 'Helper', 'agent_id': self.agent['id']}]
        self.trigger('router', routes=routes, model='acme/m:free')
        with mock.patch('llm_core.providers.vendor_complete.complete',
                        return_value=mock.Mock(text='{"route": 1, "confidence": 0.9}')):  # fmt: skip
            self.mention(ts='3.0')  # a new thread: the router picks
        self.mention(ts='4.0', thread_ts='1.0', text='<@UBOT> still you?')  # B's thread stays B's
        self.assertEqual([e.agent_id for e in addressed()],
                         [b['id'], b['id'], self.agent['id'], b['id']])  # fmt: skip

    def test_a_plain_reply_in_an_agents_thread_reaches_it_without_a_trigger(self):
        from devtools.tasks import agent_slack_message

        t = self.trigger('mention')
        self.slack.replies.return_value = []
        self.mention(ts='1.0')
        msg = {'team_id': 'T1', 'channel': 'C9', 'user': 'U1'}
        agent_slack_message({**msg, 'ts': '2.0', 'thread_ts': '1.0', 'text': 'any pending PRs?'})
        agent_slack_message(
            {**msg, 'ts': '3.0', 'text': 'lunch?'}
        )  # top level: no agent, no trigger
        self.client.delete(f'/api/agents/triggers/{t["id"]}/')
        agent_slack_message(
            {**msg, 'ts': '4.0', 'thread_ts': '1.0', 'text': 'and now?'}
        )  # trigger gone
        said = addressed()  # the run, and the two that wait for it
        self.assertEqual(
            [x.text for x in said],
            [
                'Nishit <@U1>: look at the logs',
                'Nishit <@U1>: any pending PRs?',
                'Nishit <@U1>: and now?',
            ],
        )
        self.assertEqual({x.session for x in said}, {said[0].session})  # one chat

    def test_a_channel_without_an_agent_trigger_keeps_the_workflow(self):
        from devtools import agents_slack

        self.assertFalse(agents_slack.on_mention(self.conn, {'channel': 'C-ELSE', 'ts': '1'}))

    def test_a_match_fires_on_its_words_but_not_on_a_mention(self):
        from devtools.tasks import agent_slack_message

        self.trigger('match', words=['prod down'])
        agent_slack_message({'team_id': 'T1', 'channel': 'C9', 'ts': '5', 'text': 'is prod down?'})
        agent_slack_message(
            {'team_id': 'T1', 'channel': 'C9', 'ts': '6', 'text': '<@UBOT> prod down'}
        )
        agent_slack_message({'team_id': 'T1', 'channel': 'C9', 'ts': '7', 'text': 'all good'})
        self.assertEqual(AgentTurn.objects.filter(agent_id=self.agent['id']).count(), 1)

    def test_a_router_picks_an_agent_or_asks(self):

        body = {
            'name': 'Releases',
            'project_id': self.project.id,
            'provider': 'openrouter',
            'model': 'acme/m:free',
        }
        other = self.post('/api/agents/', body).json()
        routes = [{'name': 'Bugs', 'agent_id': self.agent['id']},
                  {'name': 'Releases', 'agent_id': other['id']}]  # fmt: skip
        self.trigger('router', routes=routes, model='acme/m:free')  # a named model: the chat path
        answers = iter(['{"route": 2, "confidence": 0.9}', '{"route": 0, "confidence": 0.2}'])
        with mock.patch(
            'llm_core.providers.vendor_complete.complete',
            side_effect=lambda *a, **k: mock.Mock(text=next(answers)),
        ):
            self.mention(text='<@UBOT> what shipped today?')
            self.mention(ts='3.0', text='<@UBOT> what is the weather')
        self.assertEqual(AgentTurn.objects.get().agent_id, other['id'])
        self.assertIn('Which of these did you mean?', self.posts[-1][1])

    def test_router_try_classifies_without_running(self):

        routes = [{'name': 'Bugs', 'agent_id': self.agent['id']}]
        body = {
            'agent_id': self.agent['id'],
            'config': {'routes': routes, 'model': 'm'},
            'message': 'bug',
        }
        with mock.patch(
            'llm_core.providers.vendor_complete.complete',
            return_value=mock.Mock(text='{"route": 1, "confidence": 0.8}'),
        ):
            r = self.post('/api/agents/triggers/router/try/', body)
        self.assertEqual((r.json()['route'], r.json()['model']), (0, 'm'))
        self.assertFalse(AgentTurn.objects.exists())

    def test_slack_status_names_the_workspace_and_its_channels(self):
        """The channels are the bot's and the triggers' own: a stale `channels` allowlist
        key on the row is read by nothing. A channel a trigger names that the bot is not in
        is said so."""
        self.conn.public_config = {
            **self.conn.public_config,
            'channels': ['C-STALE'],
            'installed_by': self.user.pk,
        }  # Add to Slack made it
        self.conn.save()
        self.trigger('mention')
        from django.core.cache import cache

        cache.clear()
        joined = mock.Mock(json=lambda: {'channels': [{'id': 'C2', 'name': 'releases'}]})
        url = f'/api/agents/slack/?project_id={self.project.id}'
        with mock.patch('requests.get', return_value=joined) as slack:
            polled = self.client.get(url).json()  # the 5 s poll: the database alone
            slack.assert_not_called()
            s = self.client.get(f'{url}&channels=true').json()
            self.client.get(f'{url}&channels=true')  # kept, not asked again
            self.assertEqual(slack.call_count, 1)
            self.client.get(f'{url}&channels=true&fresh=true')  # Refresh asks now
            self.assertEqual(slack.call_count, 2)
        self.assertEqual(polled['missing_channels'], [])
        self.assertEqual((s['connected'], s['team']), (True, 'Acme'))
        self.assertIn({'id': 'C2', 'name': 'releases'}, s['channels'])
        self.assertNotIn('C-STALE', [c['id'] for c in s['channels']])
        self.assertEqual([c['id'] for c in s['missing_channels']], ['C9'])
        self.assertEqual((s['via'], s['bot_user']), ('varic', 'varic'))

    def test_a_message_in_a_busy_thread_queues_in_its_chat(self):
        self.trigger('mention')
        self.mention(ts='1.0')
        self.mention(ts='2.0', thread_ts='1.0', text='<@UBOT> also this')
        first = AgentTurn.objects.get(agent_id=self.agent['id'])
        second = addressed()[-1]
        self.assertEqual((second.session, second.status), (first.session, 'pending'))


def addressed():
    """The events an agent got, oldest first: run, or waiting for its chat's run."""
    from devtools.models import AgentEvent

    return list(AgentEvent.objects.exclude(agent=None).order_by('id'))
