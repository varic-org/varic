"""Run:
infra/scripts/backend_tests.sh devtools.tests.test_agents_slack_threads"""

from types import SimpleNamespace
from unittest import mock

from django.core.cache import cache

from devtools import agents_socket
from devtools.models import AgentTurn
from devtools.tests.test_cloud_agents import _bearer
from devtools.tests.test_cloud_agents_slack import SlackCase


class SlackThreadTests(SlackCase):
    def test_the_agent_hears_people_talking_to_each_other_and_is_told_it_is_not_asked(self):
        from devtools import agents_slack
        from devtools.tasks import agent_slack_message

        self.trigger('mention')
        self.mention(ts='1.0')
        msg = {'team_id': 'T1', 'channel': 'C9', 'thread_ts': '1.0', 'user': 'U2'}
        agent_slack_message({**msg, 'ts': '2.0', 'text': '<@U1> can we connect today?'})
        agent_slack_message({**msg, 'ts': '4.0', 'text': 'whatever you prefer'})
        self.assertEqual([x.prompt for x in AgentTurn.objects.order_by('id')],
                         ['Nishit <@U1>: look at the logs',
                          'Ashwani <@U2>: Nishit <@U1> can we connect today?\n\n'
                          f'({agents_slack.NOT_YOURS})',
                          'Ashwani <@U2>: whatever you prefer'])  # fmt: skip

    def test_a_trigger_set_to_skip_others_keeps_their_talk_from_the_agent(self):
        from devtools.tasks import agent_slack_message

        self.trigger('mention', skip_others=True)
        self.mention(ts='1.0')
        msg = {'team_id': 'T1', 'channel': 'C9', 'thread_ts': '1.0', 'user': 'U2'}
        agent_slack_message({**msg, 'ts': '2.0', 'text': '<@U1> can we connect today?'})
        agent_slack_message({**msg, 'ts': '3.0', 'text': 'and the logs?'})
        self.assertEqual([x.prompt for x in AgentTurn.objects.order_by('id')],
                         ['Nishit <@U1>: look at the logs', 'Ashwani <@U2>: and the logs?'])  # fmt: skip

    def test_eyes_go_on_a_message_that_tagged_it_and_the_agent_reacts_to_the_rest(self):
        from unittest import mock

        from devtools import agents_slack_tools
        from devtools.tasks import agent_slack_message

        self.trigger('mention')
        self.mention(ts='1.0')
        agent_slack_message({'team_id': 'T1', 'channel': 'C9', 'thread_ts': '1.0', 'user': 'U1',
                             'ts': '2.0', 'text': 'thanks!'})  # fmt: skip
        self.assertEqual([c.args for c in self.slack.add_reaction.call_args_list],
                         [('C9', '1.0', 'eyes')])  # fmt: skip
        calls = []
        ok = mock.Mock(json=lambda: {'ok': True})
        with mock.patch('requests.request', side_effect=lambda *a, **k: calls.append(k) or ok):
            agents_slack_tools.tool(
                AgentTurn.objects.latest('id'), 'slack_react', {'emoji': 'thumbsup'}
            )
        self.assertEqual(
            calls[0]['json'], {'channel': 'C9', 'timestamp': '2.0', 'name': 'thumbsup'}
        )

    def test_only_talk_addressed_to_someone_else_may_get_silence(self):
        from devtools import agents, agents_slack
        from devtools.tasks import agent_slack_message

        self.trigger('mention')
        self.mention(ts='1.0')
        msg = {'team_id': 'T1', 'channel': 'C9', 'thread_ts': '1.0', 'user': 'U2'}
        agent_slack_message({**msg, 'ts': '2.0', 'text': '<@U1> can we connect at 4?'})
        self.mention(ts='3.0')
        self.mention(ts='4.0')
        asked, aside, empty, failed = AgentTurn.objects.order_by('id')
        agents.settle(asked, AgentTurn.Status.DONE, final='NOTHING')
        agents.settle(aside, AgentTurn.Status.DONE, final='NOTHING')
        agents.settle(empty, AgentTurn.Status.DONE, final='')
        agents.settle(failed, AgentTurn.Status.FAILED, error='no model')
        for t in (asked, aside, empty, failed):
            t.refresh_from_db()
            agents_slack.reply(t)
        said = f'*Helper*\n{agents_slack.SILENT}'
        self.assertEqual(self.posts, [('C9', said, '1.0'), ('C9', said, '3.0'),
                                      ('C9', '*Helper*\nI could not finish: no model', '4.0')])  # fmt: skip

    def test_a_person_mentioned_reaches_the_agent_and_only_the_bot_is_dropped(self):
        from unittest import mock

        from devtools import agents_slack

        self.trigger('mention', channel_name='ops')
        info = mock.Mock(json=lambda: {'ok': True, 'user': {'real_name': 'Ashwani', 'profile': {}}})
        with mock.patch('requests.request', return_value=info):
            agents_slack.on_mention(self.conn, {'channel': 'C9', 'ts': '1.0',
                                                'text': '<@UBOT> ask <@U2> to merge'})  # fmt: skip
        self.assertEqual(AgentTurn.objects.get().prompt, 'ask Ashwani <@U2> to merge')

    def test_a_message_says_the_time_zone_of_its_sender_when_slack_gives_one(self):
        self.zones['U1'] = 'Asia/Kolkata'
        self.trigger('mention')
        self.mention()
        self.assertEqual(AgentTurn.objects.get().prompt,
                         'Nishit <@U1> (time zone Asia/Kolkata): look at the logs')  # fmt: skip

    def test_the_box_tells_a_slack_turn_who_it_is_in_slack_and_a_job_run_its_job_note(self):
        from devtools import agents_box

        self.trigger('mention')
        self.mention()
        asked = self.client.get(
            f'/api/devtools/host/work/{self.claim()}/agent/', **_bearer(self.box)
        ).json()['agent']['instructions']
        self.assertIn(agents_box.SLACK_NOTE, asked)
        self.assertIn('In Slack you are <@UBOT>', asked)
        turn = AgentTurn.objects.get()
        turn.status = AgentTurn.Status.DONE
        turn.save(update_fields=['status'])
        job = self.turn('run the job', session=turn.session)
        AgentTurn.objects.filter(pk=job['turn_id']).update(
            reply_to=turn.reply_to, settings={'job': {'id': 1}}
        )
        ran = self.client.get(
            f'/api/devtools/host/work/{self.claim()}/agent/', **_bearer(self.box)
        ).json()['agent']['instructions']
        self.assertIn(agents_box.JOB_NOTE, ran)
        self.assertNotIn(agents_box.SLACK_NOTE, ran)

    def test_a_thread_line_is_one_line_however_many_the_message_has(self):
        self.trigger('mention')
        self.slack.replies.return_value = [{'text': 'one\ntwo\n\nthree'}, {'text': 'now'}]
        self.mention(ts='3.0', thread_ts='2.0', text='<@UBOT> join in')
        self.assertIn('- someone: one two three\n', AgentTurn.objects.get().prompt)

    def test_a_turn_has_its_slack_ts_and_whether_it_was_for_someone_else(self):
        self.trigger('mention')
        self.mention(ts='1.0')
        settings = AgentTurn.objects.get().settings
        self.assertEqual((settings['slack_ts'], settings['not_yours']), ('1.0', False))

    def test_a_mention_and_a_direct_message_are_tagged_and_an_aside_or_a_watch_is_not(self):
        from devtools import agents_slack

        self.trigger('mention', channel_id='*')
        agents_slack.on_mention(
            self.conn, {'channel': 'C9', 'ts': '1.0', 'user': 'U1', 'text': '<@UBOT> hi'}
        )
        agents_slack.on_mention(
            self.conn, {'channel': 'D1', 'ts': '2.0', 'user': 'U1', 'text': 'hi', 'dm': True}
        )
        agents_slack.on_message(self.conn, {'channel': 'C9', 'ts': '3.0', 'thread_ts': '1.0', 'user': 'U1',
                                            'text': 'thanks'})  # fmt: skip
        self.assertEqual([t.settings['tagged'] for t in AgentTurn.objects.order_by('id')],
                         [True, True, False])  # fmt: skip
        AgentTurn.objects.all().delete()
        self.trigger('watch', channel_id='C7')
        agents_slack.on_message(
            self.conn, {'channel': 'C7', 'ts': '5.0', 'user': 'U1', 'text': 'hi'}
        )
        self.assertFalse(AgentTurn.objects.get().settings['tagged'])

    def test_the_files_of_a_message_are_kept_in_its_turn_s_settings(self):
        files = [{'name': 'a.txt', 'url_private': 'u'}]
        self.trigger('mention')
        self.mention(ts='1.0')
        AgentTurn.objects.all().delete()
        from devtools.tasks import agent_slack_mention

        agent_slack_mention({'team_id': 'T1', 'channel': 'C9', 'ts': '2.0', 'thread_ts': '2.0',
                             'user': 'U1', 'text': '<@UBOT> see', 'files': files})  # fmt: skip
        self.assertEqual(AgentTurn.objects.get().settings['files'], files)

    def test_a_tagged_turn_swaps_eyes_for_a_check_or_a_cross_and_an_untagged_one_does_not(self):
        from devtools import agents, agents_slack

        self.trigger('mention')
        self.mention(ts='1.0')
        agents_slack.on_message(self.conn, {'channel': 'C9', 'ts': '2.0', 'thread_ts': '1.0', 'user': 'U1',
                                            'text': 'thanks'})  # fmt: skip
        self.mention(ts='3.0', thread_ts='1.0')
        turns = list(AgentTurn.objects.order_by('id'))
        for turn, status in zip(turns, ('done', 'done', 'failed'), strict=True):
            agents.settle(
                turn, AgentTurn.Status(status), final='ok' if status == 'done' else '', error='x'
            )
        seen = []
        with mock.patch.object(agents_slack, '_api') as api:
            for turn in turns:
                api.reset_mock()
                turn.refresh_from_db()
                agents_slack.reply(turn)
                seen.append([(c.args[1], c.kwargs['name']) for c in api.call_args_list])
        eyes = ('reactions.remove', 'eyes')
        self.assertEqual(seen, [[eyes, ('reactions.add', 'white_check_mark')], [],
                                [eyes, ('reactions.add', 'x')]])  # fmt: skip


class SlackEditTests(SlackCase):
    def edit(self, old, new, ts='2.0', thread_ts='1.0'):
        from devtools import agents_slack

        agents_slack.on_message(self.conn, {'channel': 'C9', 'ts': ts, 'thread_ts': thread_ts,
                                            'user': 'U1', 'text': new, 'edited_from': old})  # fmt: skip

    def test_an_edit_in_an_agent_s_thread_reaches_it_with_the_old_text_and_leave_to_pass(self):
        from devtools import agents_slack

        self.trigger('mention')
        self.mention(ts='1.0')
        self.slack.add_reaction.reset_mock()
        self.edit('the logs?', 'the metrics?')
        turn = AgentTurn.objects.latest('id')
        self.assertEqual(AgentTurn.objects.count(), 2)
        self.assertIn('the metrics?', turn.prompt)
        self.assertIn('which said: "the logs?"', turn.prompt)
        self.assertIn(agents_slack.EDITED, turn.prompt)
        self.assertFalse(turn.settings['tagged'])
        self.slack.add_reaction.assert_not_called()

    def test_an_edit_where_no_agent_has_the_thread_does_nothing_and_triggers_stay_quiet(self):
        self.trigger('mention')
        self.trigger('match', words=['logs'])
        self.trigger('watch')
        self.edit('hi', 'the logs', ts='5.0', thread_ts='5.0')
        self.edit('hi', 'the logs', ts='6.0', thread_ts=None)
        self.assertFalse(AgentTurn.objects.exists())

    def test_an_edit_that_newly_tags_the_bot_is_left_to_app_mention_but_an_old_tag_is_not(self):
        self.trigger('mention')
        self.mention(ts='1.0')
        self.edit('look', '<@UBOT> look')
        self.assertEqual(AgentTurn.objects.count(), 1)
        self.edit('<@UBOT> look', '<@UBOT> look again')
        self.assertEqual(AgentTurn.objects.count(), 2)

    def test_an_edit_turn_that_answers_nothing_posts_no_silent_notice(self):
        from devtools import agents, agents_slack

        self.trigger('mention')
        self.mention(ts='1.0')
        self.edit('the logs?', 'the metrics?')
        self.edit('the logs?', 'the traces?', ts='3.0')
        asked, nothing, empty = AgentTurn.objects.order_by('id')
        agents.settle(asked, AgentTurn.Status.DONE, final='ok')
        agents.settle(nothing, AgentTurn.Status.DONE, final='NOTHING')
        agents.settle(empty, AgentTurn.Status.DONE, final='')
        for t in (asked, nothing, empty):
            t.refresh_from_db()
            agents_slack.reply(t)
        self.assertEqual(self.posts, [('C9', '*Helper*\nok', '1.0')])


class SilentNoticeTests(SlackCase):
    def test_an_untagged_turn_that_answers_nothing_posts_no_notice_but_a_tagged_one_does(self):
        from devtools import agents, agents_slack
        from devtools.tasks import agent_slack_message

        self.trigger('mention')
        self.mention(ts='1.0')
        agent_slack_message({'team_id': 'T1', 'channel': 'C9', 'thread_ts': '1.0', 'user': 'U1',
                             'ts': '2.0', 'text': 'thanks!'})  # fmt: skip
        tagged, untagged = AgentTurn.objects.order_by('id')
        for t in (tagged, untagged):
            agents.settle(t, AgentTurn.Status.DONE, final='NOTHING')
            t.refresh_from_db()
            agents_slack.reply(t)
        self.assertEqual(self.posts, [('C9', f'*Helper*\n{agents_slack.SILENT}', '1.0')])


class SocketTests(SlackCase):
    def test_an_event_sent_again_after_a_reconnect_runs_once(self):
        cache.clear()
        event = {'type': 'message', 'channel': 'C9', 'ts': '9.0', 'user': 'U1', 'text': 'hi'}

        def req(ts):
            payload = {'event': {**event, 'ts': ts}}
            return SimpleNamespace(type='events_api', envelope_id='e', payload=payload)

        client = mock.Mock()
        sdk = {
            n: mock.Mock()
            for n in ('slack_sdk', 'slack_sdk.socket_mode', 'slack_sdk.socket_mode.response')
        }
        with (
            mock.patch.dict('sys.modules', sdk),
            mock.patch.object(agents_socket.background, 'submit') as submit,
        ):
            for ts in ('9.0', '9.0', '9.1'):
                agents_socket._on_request('T1', client, req(ts))
        self.assertEqual(submit.call_count, 2)
        self.assertEqual(client.send_socket_mode_response.call_count, 3)
