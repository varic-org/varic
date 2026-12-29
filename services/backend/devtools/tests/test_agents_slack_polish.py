"""What an agent says and hears in Slack: rendered text, split long replies, thread and channel
context, and the notes a turn carries.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_slack_polish
"""

from datetime import UTC, datetime
from unittest import mock

from django.test import SimpleTestCase

from devtools import (
    agents,
    agents_box,
    agents_slack,
    agents_slack_channel,
    agents_slack_reply,
    agents_slack_text,
    agents_slack_tools,
)
from devtools.models import AgentTurn
from devtools.tests.test_cloud_agents import _bearer
from devtools.tests.test_cloud_agents_slack import SlackCase, addressed


class SplitTests(SimpleTestCase):
    def test_a_long_text_splits_at_lines_and_a_code_fence_closes_and_reopens(self):
        body = '```\n' + '\n'.join(f'line {i}' for i in range(2000)) + '\n```\nend'
        parts = agents_slack_text.parts(body)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(p) <= agents_slack_text.LIMIT for p in parts))
        self.assertTrue(all(p.count('```') % 2 == 0 for p in parts))
        self.assertTrue(parts[1].startswith('```\nline '))
        self.assertTrue(parts[-1].endswith('```\nend'))
        lines = '\n'.join(parts).splitlines()
        self.assertEqual([x for x in lines if x.startswith('line ')],
                         [f'line {i}' for i in range(2000)])  # fmt: skip

    def test_a_short_text_is_one_part_and_a_huge_line_is_cut(self):
        self.assertEqual(agents_slack_text.parts('hi **there**'), ['hi *there*'])
        self.assertTrue(all(len(p) <= agents_slack_text.LIMIT
                            for p in agents_slack_text.parts('x' * 9000)))  # fmt: skip

    def test_a_huge_line_is_never_cut_inside_a_link_a_mention_or_an_entity(self):
        cut = agents_slack_text.LIMIT - 20
        sent = {'<https://x.io/a|doc>': '<https://x.io/a|doc>', '<@U12345>': '<@U12345>',
                'a&b': '&amp;'}  # fmt: skip
        for at in range(cut - 25, cut + 1):
            for piece, whole in sent.items():
                out = agents_slack_text.parts('y' * at + piece + 'z' * 5000)
                self.assertTrue(all(len(p) <= agents_slack_text.LIMIT for p in out))
                self.assertTrue(any(whole in p for p in out), (at, piece))


class RenderedReplyTests(SlackCase):
    def settle(self, final, **settings):
        self.trigger('mention')
        self.mention(ts='1.0')
        turn = AgentTurn.objects.get()
        agents.settle(turn, AgentTurn.Status.DONE, final=final)
        turn.refresh_from_db()
        turn.settings = {**turn.settings, **settings}
        return turn

    def test_a_reply_is_posted_as_slack_text_with_mentions_kept(self):
        agents_slack_reply.reply(self.settle('## Plan\n**ask** <@U2> in <#C1|ops> `a<b` @channel'))
        self.assertEqual(self.posts, [('C9', '*Plan*\n*ask* <@U2> in <#C1|ops> `a&lt;b` '
                                             '@​channel', '1.0')])  # fmt: skip

    def test_a_long_reply_is_several_messages_in_the_thread(self):
        agents_slack_reply.reply(self.settle('```\n' + 'code line\n' * 1000 + '```'))
        self.assertGreater(len(self.posts), 1)
        self.assertTrue(self.posts[0][1].startswith('```\n'))
        self.assertTrue(all(p[2] == '1.0' and p[1].count('```') % 2 == 0 for p in self.posts))

    def test_slack_post_renders_text_and_splits_for_a_quiet_job_and_another_channel(self):
        turn = self.settle('x', job={'quiet': True})
        calls = []

        def fake(method, url, **kw):
            calls.append((url.rsplit('/', 1)[1], kw.get('json')))
            answer = {
                'ok': True,
                'permalink': 'http://p',
                'channels': [{'id': 'C7', 'name': 'ops'}],
            }
            return mock.Mock(json=lambda: answer)

        with mock.patch('requests.request', side_effect=fake):
            agents_slack_tools.tool(turn, 'slack_post', {'text': '**hi** <@U2>'})
            agents_slack_tools.tool(
                turn, 'slack_post', {'channel': 'C7', 'text': '**yo**\n' * 1500}
            )
        posted = [c[1] for c in calls if c[0] == 'chat.postMessage']
        self.assertEqual(posted[0]['text'], '*hi* <@U2>')
        self.assertGreater(len(posted), 2)
        self.assertTrue(posted[1]['text'].startswith('*yo*\n'))
        self.assertTrue(posted[-1]['text'].endswith('\n_asked in <http://p|this thread>_'))


class SpecCase(SlackCase):
    def sent(self):
        r = self.client.get(f'/api/devtools/host/work/{self.claim()}/agent/', **_bearer(self.box))
        return r.json()

    def channel(self, **channel):
        info = mock.Mock(json=lambda: {'ok': True, 'channel': channel})
        return mock.patch('requests.get', return_value=info)


class ChannelContextTests(SpecCase):
    def test_the_message_says_where_it_was_said_with_the_topic_as_one_capped_line(self):
        self.trigger('mention', channel_name='ops')
        with self.channel(name='ops', topic={'value': 'on-call\nrota ' + 'x' * 300}):
            self.mention()
        prompt = self.sent()['prompt']
        self.assertIn('\nIn #ops (topic: on-call rota ' + 'x' * 107 + ')\n', prompt)
        self.assertEqual(AgentTurn.objects.get().prompt, 'Nishit <@U1>: look at the logs')

    def test_a_direct_message_and_a_channel_without_a_topic_say_so(self):
        self.trigger('mention', channel_id='*')
        with self.channel(is_im=True):
            self.said(
                'mention', {'channel': 'D1', 'ts': '1.0', 'user': 'U1', 'text': 'hi', 'dm': True}
            )
        self.assertIn('\nIn a direct message\n', self.sent()['prompt'])
        with self.channel(name='random', topic={'value': ''}):
            self.said('mention', {'channel': 'C7', 'ts': '2.0', 'user': 'U1', 'text': '<@UBOT> hi'})
        self.assertIn('\nIn #random\n', self.sent()['prompt'])
        origins = list(AgentTurn.objects.order_by('id').values_list('origin', flat=True))
        self.assertEqual(origins, ['Slack DM', 'Slack #random'])


class RouterContextTests(SpecCase):
    def asked(self, **event):
        self.trigger('router', routes=[{'name': 'Bugs', 'agent_id': self.agent['id']}],
                     model='acme/m:free', channel_name='ops')  # fmt: skip
        seen = []

        def complete(*args, **kwargs):
            seen.append(args[3])
            return mock.Mock(text='{"route": 1, "confidence": 0.9}')

        with (
            self.channel(name='ops'),
            mock.patch('llm_core.providers.vendor_complete.complete', side_effect=complete),
        ):
            self.mention(text='<@UBOT> who owns this?', **event)
        return seen[0]

    def test_the_router_is_told_the_channel_and_the_message_a_thread_began_with(self):
        self.slack.replies.return_value = [
            {'ts': '2.0', 'user': 'U2', 'text': 'the deploy\nfailed'},
            {'ts': '3.0', 'user': 'U1', 'text': '<@UBOT> who owns this?'},
        ]
        prompt = self.asked(ts='3.0', thread_ts='2.0')
        self.assertIn('Channel: #ops\nThread started with: Ashwani <@U2>: the deploy failed\n\n'
                      'who owns this?', prompt)  # fmt: skip

    def test_a_new_thread_has_no_parent_line(self):
        prompt = self.asked(ts='4.0')
        self.assertIn('Channel: #ops\n\nwho owns this?', prompt)
        self.assertNotIn('Thread started', prompt)

    def test_a_routed_message_asks_slack_about_its_channel_once(self):
        self.trigger('router', routes=[{'name': 'Bugs', 'agent_id': self.agent['id']}],
                     model='acme/m:free')  # fmt: skip
        picked = mock.Mock(text='{"route": 1, "confidence": 0.9}')
        with (
            self.channel(name='ops') as get,
            mock.patch('llm_core.providers.vendor_complete.complete', return_value=picked),
        ):
            self.mention(text='<@UBOT> who owns this?', ts='4.0')
            self.mention(text='<@UBOT> and this?', ts='5.0')
        asked = [c for c in get.call_args_list if c.args[0].endswith('conversations.info')]
        self.assertEqual(len(asked), 1, 'one call for the channel, then its cached answer')
        self.assertIn('\nIn #ops\n', self.sent()['prompt'])


class SlackNoteTests(SpecCase):
    def test_the_note_leaves_the_eyes_to_varic_and_lets_talk_for_others_get_nothing(self):
        note = agents_slack_channel.SLACK_NOTE
        self.assertNotIn('eyes', note)
        self.assertNotIn('answer every other one', note)
        self.assertIn('plainly meant for other people', note)
        # data goes in one csv block, which Varic attaches as a file (agents_slack_out)
        self.assertIn(agents_slack_channel.SLACK_STYLE, note)
        self.assertIn('```csv', agents_slack_channel.SLACK_STYLE)

    def test_nothing_to_an_untagged_message_posts_nothing_and_a_tagged_one_still_settles(self):
        self.trigger('mention')
        self.mention(ts='1.0')
        self.said('message', {'channel': 'C9', 'thread_ts': '1.0', 'user': 'U2', 'ts': '2.0',
                              'text': 'see you at four'})  # fmt: skip
        tagged = AgentTurn.objects.get()
        agents.settle(tagged, AgentTurn.Status.DONE, final='NOTHING')
        aside = AgentTurn.objects.exclude(pk=tagged.pk).get()
        agents.settle(aside, AgentTurn.Status.DONE, final='NOTHING')
        for t in (tagged, aside):
            t.refresh_from_db()
        with mock.patch.object(agents_slack, '_api') as api:
            agents_slack_reply.reply(aside)
            self.assertEqual((self.posts, api.call_args_list), ([], []))
            agents_slack_reply.reply(tagged)
        self.assertEqual([(c.args[1], c.kwargs['name']) for c in api.call_args_list],
                         [('reactions.remove', 'eyes'), ('reactions.add', 'white_check_mark')])  # fmt: skip


class ChatNotesTests(SpecCase):
    def test_the_per_message_note_rides_the_message_so_the_system_text_stays_put(self):
        self.trigger('mention')
        self.mention(ts='1.0')
        first = self.sent()
        self.assertIn(agents_slack_channel.SLACK_NOTE, first['prompt'])
        self.assertNotIn(agents_slack_channel.SLACK_NOTE, first['agent']['instructions'])
        turn = AgentTurn.objects.get()
        agents.settle(turn, AgentTurn.Status.DONE, final='ok')
        self.turn('and from the app?', session=turn.session)  # same chat, typed in the app
        second = self.sent()
        self.assertIn(agents_slack_channel.APP_NOTE, second['prompt'])
        self.assertNotIn(agents_slack_channel.SLACK_NOTE, second['prompt'])
        self.assertEqual(second['agent']['instructions'], first['agent']['instructions'])

    def test_every_chat_is_told_to_stay_grounded_once_and_a_watch_or_job_note_does_not_repeat_it(
        self,
    ):
        self.turn('hi')
        plain = self.sent()['agent']['instructions']
        self.assertEqual(plain.count(agents_box.GROUNDED), 1)
        for note in (agents_slack_channel.SLACK_NOTE, agents_slack_channel.JOB_NOTE):
            self.assertNotIn(agents_box.GROUNDED, note)
        self.assertNotIn(agents_box.GROUNDED, agents_slack_channel.WATCH_NOTE)
        self.assertNotIn('project', agents_slack.WATCH_REMINDER)  # a quote bot has none
        self.trigger('mention')
        self.mention(ts='1.0')
        self.assertEqual(self.sent()['agent']['instructions'].count(agents_box.GROUNDED), 1)

    def test_only_codex_is_told_to_call_the_tools_through_exec(self):
        for provider, via_exec in (('openai', True), ('anthropic', False), ('openrouter', False)):
            self.turn('hi')
            login = {'provider': provider, 'key': 'k'}
            with mock.patch('devtools.agents_box.agents_login.for_box', return_value=login):
                text = self.sent()['agent']['instructions']
            self.assertIn('these tools in this turn', text)
            self.assertEqual('inside exec' in text, via_exec, provider)


class NowTests(SpecCase):
    def now(self):
        at = datetime(2026, 11, 14, 18, 30, tzinfo=UTC)
        with mock.patch('devtools.agents_box.timezone.now', return_value=at):
            return self.sent()['prompt'].splitlines()[0]

    def test_now_is_in_the_senders_zone_when_slack_gives_one_and_utc_otherwise(self):
        self.zones['U1'] = 'Asia/Kolkata'
        self.trigger('mention')
        self.mention()
        self.assertEqual(self.now(), '(Now: Sunday 2026-11-15 00:00 Asia/Kolkata)')
        self.zones['U1'] = ''
        self.mention(ts='2.0')
        self.assertEqual(self.now(), '(Now: Saturday 2026-11-14 18:30 UTC)')

    def test_a_zone_the_machine_does_not_know_falls_back_to_utc(self):
        self.zones['U1'] = 'Mars/Olympus'
        self.trigger('mention')
        self.mention()
        self.assertEqual(self.now(), '(Now: Saturday 2026-11-14 18:30 UTC)')


class ThreadHistoryTests(SlackCase):
    def test_a_long_thread_keeps_its_root_and_latest_messages_and_drops_only_the_request(self):
        self.trigger('mention')
        self.slack.replies.return_value = [
            {'ts': f'{i}.0', 'user': 'U2', 'text': f'm{i}'} for i in range(1, 80)
        ]
        self.mention(ts='79.0', thread_ts='1.0', text='<@UBOT> join in')
        prompt = AgentTurn.objects.get().prompt
        self.assertIn('[1.0] Ashwani <@U2>: m1', prompt)
        self.assertIn('[78.0] Ashwani <@U2>: m78', prompt)
        self.assertNotIn(': m79', prompt)
        self.assertNotIn(': m29\n', prompt)
        self.assertIn(': m50\n', prompt)

    def test_a_later_mention_includes_root_and_replies(self):
        self.trigger('mention', skip_others=True)
        self.mention(ts='1.0')
        msg = {'channel': 'C9', 'thread_ts': '1.0', 'user': 'U2'}
        self.said('message', {**msg, 'ts': '2.0', 'text': '<@U1> lunch?'})  # for someone else
        self.slack.replies.return_value = [
            {'ts': '1.0', 'user': 'U1', 'text': 'look at the logs'},
            {'ts': '1.5', 'user': 'UBOT', 'text': 'Found it'},
            {'ts': '2.0', 'user': 'U2', 'text': '<@U1> lunch?'},
            {'ts': '3.0', 'user': 'U1', 'text': '<@UBOT> and now?'},
        ]
        self.mention(ts='3.0', thread_ts='1.0', text='<@UBOT> and now?')
        self.assertIn('[2.0] Ashwani <@U2>: Nishit <@U1> lunch?', addressed()[-1].text)
        self.assertIn('look at the logs', addressed()[-1].text)

    def test_a_later_mention_keeps_the_root_after_a_previous_turn(self):
        self.trigger('mention')
        self.mention(ts='1.0')
        self.slack.replies.return_value = [
            {'ts': '1.0', 'user': 'U1', 'text': 'look at the logs'},
            {'ts': '2.0', 'user': 'U1', 'text': '<@UBOT> and now?'},
        ]
        self.mention(ts='2.0', thread_ts='1.0', text='<@UBOT> and now?')
        self.assertIn('[1.0] Nishit <@U1>: look at the logs', addressed()[-1].text)


class DirectMessageTests(SlackCase):
    def test_a_direct_message_continues_the_chat_of_the_last_one(self):
        self.trigger('mention', channel_id='*')
        for ts in ('1.0', '2.0'):
            self.said(
                'mention', {'channel': 'D1', 'ts': ts, 'user': 'U1', 'text': 'hi', 'dm': True}
            )
        self.said('mention', {'channel': 'C9', 'ts': '3.0', 'user': 'U1', 'text': '<@UBOT> hi'})
        first, second, channel = addressed()
        self.assertEqual(second.session, first.session)
        self.assertNotEqual(channel.session, first.session)
