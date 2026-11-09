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
from devtools.models import AgentTrigger, AgentTurn  # noqa: E402
from devtools.tests.test_cloud_agents import AgentCase, _bearer  # noqa: E402


class SlackCase(AgentCase):
    def setUp(self):
        super().setUp()
        from unittest import mock

        from agentbuilder.models import Connection

        self.conn = Connection.objects.create(
            owner=self.user, workspace=self.project.workspace, integration='slack', name='ws',
            public_config={'team_id': 'T1', 'team_name': 'Acme', 'bot_user_id': 'UBOT', 'channels': []},
        )  # fmt: skip
        self.conn.secret_config = {'bot_token': 'xoxb-1'}
        self.conn.save()
        self.posts = []
        slack = mock.patch('agentbuilder.slack.SlackClient')
        client = slack.start().return_value
        client.post_message.side_effect = lambda ch, text, thread_ts=None: self.posts.append(
            (ch, text, thread_ts)
        )
        client.replies.return_value = [{'text': 'earlier'}, {'text': 'now'}]
        client.token = 'xoxb-1'
        self.slack = client
        self.addCleanup(slack.stop)
        self.zones = {}  # a person's Slack time zone, by id

        def name(conn, uid, names):
            names[f'tz:{uid}'] = self.zones.get(uid, '')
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

    def mention(self, ts='1.0', thread_ts=None, text='<@UBOT> look at the logs'):
        from devtools.tasks import agent_slack_mention

        # as the Slack webhook sends it: a top-level mention is its own thread
        event = {'team_id': 'T1', 'channel': 'C9', 'ts': ts, 'thread_ts': thread_ts or ts,
                 'user': 'U1', 'text': text}  # fmt: skip
        return agent_slack_mention(event)


class SlackAgentTests(SlackCase):
    def test_the_agent_reads_the_message_as_typed(self):
        self.trigger('mention')
        self.mention(text='<@UBOT> run a &amp;&amp; b &lt;x&gt; on <http://x.com/a|x.com/a> '
                          'and <https://y.io> in <#C1|ops>')  # how Slack sends it  # fmt: skip
        self.assertEqual(AgentTurn.objects.get().prompt,
                         'Nishit <@U1>: run a && b <x> on http://x.com/a and https://y.io in #ops')  # fmt: skip

    def test_only_a_mention_inside_a_thread_reads_the_thread(self):
        self.trigger('mention')
        self.mention(ts='1.0')
        self.mention(ts='3.0', thread_ts='2.0', text='<@UBOT> join in')
        top, joined = AgentTurn.objects.filter(agent_id=self.agent['id']).order_by('id')
        self.assertEqual(top.prompt, 'Nishit <@U1>: look at the logs')
        self.assertEqual(
            joined.prompt,
            'Slack thread so far:\n- someone: earlier\n\nRequest: Nishit <@U1>: join in',
        )

    def test_a_mention_starts_the_agent_and_its_answer_goes_back_to_the_thread(self):

        self.trigger('mention')
        self.mention()
        turn = AgentTurn.objects.get(agent_id=self.agent['id'])
        self.assertEqual(
            (turn.prompt, turn.reply_to['thread_ts']), ('Nishit <@U1>: look at the logs', '1.0')
        )
        from unittest import mock

        inline = mock.patch('core.background.submit', side_effect=lambda task, *a: task(*a))
        with inline, self.captureOnCommitCallbacks(execute=True):
            self.finish(self.claim(), final='Found it')
        self.assertEqual(self.posts[-1], ('C9', '*Helper*\nFound it', '1.0'))
        # a follow-up in the thread continues the same chat
        self.mention(ts='2.0', thread_ts='1.0', text='<@UBOT> and now?')
        follow = AgentTurn.objects.filter(agent_id=self.agent['id']).order_by('-id').first()
        self.assertEqual(follow.session, turn.session)

    def test_any_channel_answers_everywhere_and_a_named_channel_wins(self):
        from devtools import agents_slack

        self.trigger('mention', channel_id='*')
        other = self.post('/api/agents/', {'name': 'Ops', 'project_id': self.project.id,
                                           'provider': 'openrouter', 'model': 'm:free'}).json()  # fmt: skip
        self.post('/api/agents/triggers/', {'agent_id': other['id'], 'kind': 'mention',
                                            'config': {'channel_id': 'C9', 'channel_name': 'ops'}})  # fmt: skip
        self.mention(ts='1.0')  # in C9: the trigger naming it
        from unittest import mock

        info = mock.Mock(json=lambda: {'ok': True, 'channel': {'name': 'random'}})
        with mock.patch('requests.get', return_value=info):
            agents_slack.on_mention(self.conn, {'channel': 'C7', 'ts': '2.0', 'text': '<@UBOT> hi'})
        turns = AgentTurn.objects.order_by('id')
        self.assertEqual([(t.agent_id, t.origin) for t in turns],
                         [(other['id'], 'Slack #ops'), (self.agent['id'], 'Slack #random')])  # fmt: skip
        self.slack.add_reaction.assert_called_with('C7', '2.0', 'eyes')

    def test_a_slack_turn_has_slack_tools_that_varic_runs(self):
        from unittest import mock

        self.trigger('mention', channel_name='ops')
        self.mention()
        work = self.claim()
        spec = self.client.get(f'/api/devtools/host/work/{work}/agent/', **_bearer(self.box)).json()
        self.assertEqual(
            spec['varic_tools'], ['slack', 'jobs', 'chats', 'memory']
        )  # no GitHub token in this project
        self.assertIn('slack_ tools', spec['agent']['instructions'])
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
            self.assertEqual(ask('slack_read_thread'), {'text': '[1.0] Ana <@U1>: ask Ana <@U2>'})
            self.assertEqual(ask('slack_find_user', name='@ashwani'),
                             {'text': 'Ashwani Kumar (Ashwani Kumar) <@U2>'})  # fmt: skip
            # its answer goes to the thread anyway: posting there too would say it twice
            self.assertIn('Not posted', ask('slack_post', text='merge it')['text'])
            self.assertEqual(ask('slack_react', emoji=':eyes:'), {'text': 'Reacted :eyes:.'})
            self.assertEqual(
                ask('slack_post', text='shipped', channel='#releases'), {'text': 'Posted.'}
            )
            self.assertIn('invite the bot', ask('slack_read_channel', channel='C7')['error'])
            self.assertIn('#nowhere', ask('slack_post', text='x', channel='nowhere')['error'])
        posted = [c for n, c in calls if n == 'chat.postMessage']
        self.assertEqual(posted, [{'channel': 'C2',
                                   'text': 'shipped\n_Helper, asked in <https://x/p1|this thread>_'}])  # fmt: skip
        self.assertIn(
            ('reactions.add', {'channel': 'C9', 'timestamp': '1.0', 'name': 'eyes'}), calls
        )

    def test_every_project_answers_through_its_workspaces_slack_and_no_other(self):
        from django.contrib.auth.models import User

        from agentbuilder.models import Connection
        from devtools import agents_slack
        from devtools.factories import attach_box, mkproject
        from devtools.models import ProjectCredential

        other = mkproject(name='Q', owner=self.user, github_repo='o/q', execution_mode='cloud')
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
        self.assertEqual(agents_slack.status(other)['shared_from'], 'the workspace')
        # D3: another workspace's Slack is never borrowed.
        stranger = mkproject(name='S', owner=User.objects.create_user('s', 's@t.com', 'pw'))
        self.assertIsNone(agents_slack.connection(stranger))
        body = {
            'name': 'Q agent',
            'project_id': other.id,
            'provider': 'openrouter',
            'model': 'm:free',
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
        self.assertIn('waiting for your OK to run `git push origin main`', text)
        self.assertIn(
            f'https://varic.example/devtools?project_id={self.project.id}&tab=agents', text
        )

    def test_one_trigger_answers_a_message_the_newest_a_router_first(self):
        from unittest import mock

        body = {'project_id': self.project.id, 'provider': 'openrouter', 'model': 'm:free'}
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
        self.trigger('router', routes=routes, model='m:free')
        with mock.patch('llm_core.providers.vendor_complete.complete',
                        return_value=mock.Mock(text='{"route": 1, "confidence": 0.9}')):  # fmt: skip
            self.mention(ts='3.0')  # a new thread: the router picks
        self.mention(ts='4.0', thread_ts='1.0', text='<@UBOT> still you?')  # B's thread stays B's
        self.assertEqual([t.agent_id for t in AgentTurn.objects.order_by('id')],
                         [b['id'], b['id'], self.agent['id'], b['id']])  # fmt: skip

    def test_a_plain_reply_in_an_agents_thread_reaches_it_without_a_trigger(self):
        from devtools.tasks import agent_slack_message

        t = self.trigger('mention')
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
        turns = list(AgentTurn.objects.order_by('id'))
        self.assertEqual(
            [x.prompt for x in turns],
            [
                'Nishit <@U1>: look at the logs',
                'Nishit <@U1>: any pending PRs?',
                'Nishit <@U1>: and now?',
            ],
        )
        self.assertEqual({x.session for x in turns}, {turns[0].session})  # one chat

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
        from unittest import mock

        body = {
            'name': 'Releases',
            'project_id': self.project.id,
            'provider': 'openrouter',
            'model': 'm:free',
        }
        other = self.post('/api/agents/', body).json()
        routes = [{'name': 'Bugs', 'agent_id': self.agent['id']},
                  {'name': 'Releases', 'agent_id': other['id']}]  # fmt: skip
        self.trigger('router', routes=routes, model='m:free')  # a named model: the chat path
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
        from unittest import mock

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
        self.conn.public_config = {**self.conn.public_config, 'channels': ['C9']}
        self.conn.save()
        s = self.client.get(f'/api/agents/slack/?project_id={self.project.id}').json()
        self.assertEqual((s['connected'], s['team']), (True, 'Acme'))
        self.assertIn({'id': 'C9', 'name': 'C9'}, s['channels'])

    def test_a_message_in_a_busy_thread_queues_in_its_chat(self):
        self.trigger('mention')
        self.mention(ts='1.0')
        self.mention(ts='2.0', thread_ts='1.0', text='<@UBOT> also this')
        first, second = AgentTurn.objects.filter(agent_id=self.agent['id']).order_by('id')
        self.assertEqual((second.session, second.status), (first.session, 'queued'))


def jev(*sure):
    """The project's decision model (Jev, on its OpenRouter key) answering `sure` in turn."""
    answers = iter(sure)
    return mock.patch('requests.post', side_effect=lambda *a, **k: mock.Mock(
        status_code=200, json=lambda: {'answers': {'yes': {'noul': next(answers)}}}))  # fmt: skip


class WatchTests(SlackCase):
    def message(self, ts, text, thread_ts=None):
        from devtools.tasks import agent_slack_message

        agent_slack_message({'team_id': 'T1', 'channel': 'C9', 'user': 'U1', 'ts': ts, 'text': text,
                             **({'thread_ts': thread_ts} if thread_ts else {})})  # fmt: skip

    def test_a_watched_channel_is_one_chat_and_the_model_skips_the_noise(self):
        self.trigger('watch', prompt='errors in checkout')
        with jev(0.9, 0.1, 0.8):
            self.message('1.0', 'TypeError: cart is undefined')
            self.message('2.0', 'lunch anyone?')  # needs no attention: no run
            self.message('3.0', 'checkout 500s again')
        self.message('4.0', 'and the logs say?', thread_ts='3.0')  # a reply under it: the same chat
        turns = list(AgentTurn.objects.order_by('id'))
        self.assertEqual(len(turns), 3)
        self.assertEqual({t.session for t in turns}, {turns[0].session})
        self.assertIn('TypeError: cart is undefined', turns[0].prompt)
        self.assertIn('NOTHING', turns[0].prompt)  # a resumed chat still gets the brief
        self.slack.add_reaction.assert_not_called()  # a watch does not mark what it reads

    def test_words_filter_only_when_switched_on(self):
        t = self.trigger('watch', prompt='errors', words=['500'])
        with jev(0.9):
            self.message('1.0', 'TypeError: cart is undefined')  # no 500, still sent
        t_row = AgentTrigger.objects.get(id=t['id'])
        t_row.config = {**t_row.config, 'only_words': True}
        t_row.save()
        with jev(0.9):
            self.message('2.0', 'lunch anyone?')  # not sent: no word, no model call
            self.message('3.0', 'checkout 500s')
        self.assertEqual(AgentTurn.objects.count(), 2)

    def test_a_mention_in_a_watch_thread_stays_with_its_agent(self):
        from devtools.tasks import agent_slack_mention

        self.trigger('watch', prompt='errors')
        with jev(0.9):
            self.message('1.0', 'payments failing')
        event = {'team_id': 'T1', 'channel': 'C9', 'ts': '2.0', 'thread_ts': '1.0', 'user': 'U1',
                 'text': '<@UBOT> and now?', 'workflow_otherwise': True}  # fmt: skip
        with mock.patch('agentbuilder.tasks.process_slack_mention') as workflow:
            agent_slack_mention(event)
            agent_slack_mention({**event, 'ts': '3.0', 'thread_ts': '3.0'})  # no agent's: workflow
        self.assertEqual(AgentTurn.objects.count(), 2)  # the thread's chat took the first
        workflow.assert_called_once()
        self.assertEqual(workflow.call_args.args[0]['ts'], '3.0')

    def test_a_decision_model_outage_lets_the_agent_decide(self):
        import requests

        self.trigger('watch', prompt='errors')
        with mock.patch('requests.post', side_effect=requests.Timeout('slow')):
            self.message('1.0', 'payments failing')
        self.assertEqual(AgentTurn.objects.count(), 1)

    def test_a_broken_watch_stays_quiet_in_the_channel(self):
        from devtools import agents, agents_slack

        self.trigger('watch', prompt='errors')
        with jev(0.9):
            self.message('1.0', 'payments failing')
        turn = AgentTurn.objects.get()
        agents.settle(turn, AgentTurn.Status.FAILED, error='the box went away')
        turn.refresh_from_db()
        agents_slack.reply(turn)
        type(self.project).objects.filter(pk=self.project.pk).update(deleted_at=timezone.now())
        with jev(0.9):
            self.message('2.0', 'payments failing again')  # cannot start: said nowhere
        self.assertEqual(self.posts, [])

    def test_nothing_posts_nothing_and_a_real_answer_lands_in_the_thread(self):
        from devtools import agents

        self.trigger('watch', prompt='errors')
        with jev(0.9, 0.9):
            self.message('1.0', 'deploy finished')
            self.message('2.0', 'payments failing')
        quiet, loud = AgentTurn.objects.order_by('id')
        agents.settle(quiet, AgentTurn.Status.DONE, final='NOTHING')
        agents.settle(loud, AgentTurn.Status.DONE, final='Looks like the card API is down.')
        from devtools import agents_slack

        quiet.refresh_from_db()
        loud.refresh_from_db()
        agents_slack.reply(quiet)
        agents_slack.reply(loud)
        self.assertEqual(self.posts, [('C9', '*Helper*\nLooks like the card API is down.', '2.0')])

    def test_the_agent_starts_and_stops_a_watch_itself(self):
        self.trigger('mention')
        self.mention()
        work = self.claim()
        url = f'/api/devtools/host/work/{work}/agent/tools/'
        info = mock.Mock(json=lambda: {'ok': True, 'channel': {'name': 'errors'}})
        with (
            mock.patch('requests.request', return_value=info),
            mock.patch('requests.get', return_value=info),
        ):
            on = self.post(url, {'tool': 'slack_watch', 'input': {'job': 'checkout errors', 'words': ['500']}},
                           **_bearer(self.box)).json()  # fmt: skip
            self.assertNotIn('error', on, on)
            t = AgentTrigger.objects.get(kind='watch')
            self.assertEqual(
                (t.agent_id, t.config['channel_id'], t.config.get('words')),
                (self.agent['id'], 'C9', None),  # the agent cannot narrow what reaches it
            )
            self.assertIn('Watching #errors', on['text'])
            off = self.post(url, {'tool': 'slack_unwatch', 'input': {}}, **_bearer(self.box)).json()
        self.assertIn('Stopped watching #errors', off['text'])
        self.assertFalse(AgentTrigger.objects.filter(kind='watch').exists())
