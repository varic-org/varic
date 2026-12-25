"""Run:
infra/scripts/backend_tests.sh devtools.tests.test_agents_slack_threads"""

from types import SimpleNamespace
from unittest import mock

from devtools import agents, agents_slack, agents_slack_channel, agents_slack_reply, agents_socket
from devtools.models import AgentEvent, AgentTurn
from devtools.tests.test_cloud_agents import _bearer
from devtools.tests.test_cloud_agents_slack import SlackCase, addressed

Status = AgentTurn.Status


class SlackThreadTests(SlackCase):
    def reply(self, msg, ts, text):
        self.said('message', {**msg, 'ts': ts, 'text': text})

    def test_the_agent_hears_people_talking_to_each_other_and_is_told_it_is_not_asked(self):
        self.trigger('mention')
        self.slack.replies.return_value = []
        self.mention(ts='1.0')
        msg = {'channel': 'C9', 'thread_ts': '1.0', 'user': 'U2'}
        self.reply(msg, '2.0', '<@U1> can we connect today?')
        self.reply(msg, '4.0', 'whatever you prefer')
        self.assertEqual([e.text for e in addressed()],
                         ['Nishit <@U1>: look at the logs',
                          'Ashwani <@U2>: Nishit <@U1> can we connect today?\n\n'
                          f'({agents_slack.NOT_YOURS})',
                          'Ashwani <@U2>: whatever you prefer'])  # fmt: skip

    def test_a_trigger_set_to_skip_others_keeps_their_talk_from_the_agent(self):
        self.trigger('mention', skip_others=True)
        self.slack.replies.return_value = []
        self.mention(ts='1.0')
        msg = {'channel': 'C9', 'thread_ts': '1.0', 'user': 'U2'}
        self.reply(msg, '2.0', '<@U1> can we connect today?')
        self.reply(msg, '3.0', 'and the logs?')
        self.assertEqual([e.text for e in addressed()],
                         ['Nishit <@U1>: look at the logs', 'Ashwani <@U2>: and the logs?'])  # fmt: skip

    def test_eyes_go_on_a_message_that_tagged_it_and_the_agent_reacts_to_the_rest(self):
        from devtools import agents_slack_tools

        self.trigger('mention')
        self.mention(ts='1.0')
        self.reply({'channel': 'C9', 'thread_ts': '1.0', 'user': 'U1'}, '2.0', 'thanks!')
        self.assertEqual([c.args for c in self.slack.add_reaction.call_args_list],
                         [('C9', '1.0', 'eyes')])  # fmt: skip
        agents.settle(AgentTurn.objects.get(), Status.DONE, final='ok')  # "thanks!" runs now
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
        self.trigger('mention')
        ran = []

        def ends(status=Status.DONE, **how):
            turn = AgentTurn.objects.exclude(pk__in=[t.pk for t in ran]).get()
            agents.settle(turn, status, **how)
            ran.append(turn)

        self.mention(ts='1.0')
        ends(final='NOTHING')
        self.reply({'channel': 'C9', 'thread_ts': '1.0', 'user': 'U2'}, '2.0',
                   '<@U1> can we connect at 4?')  # fmt: skip
        ends(final='NOTHING')
        self.mention(ts='3.0')
        ends(final='')
        self.mention(ts='4.0')
        ends(Status.FAILED, error='no model')
        for t in ran:
            t.refresh_from_db()
            agents_slack_reply.reply(t)
        said = agents_slack_reply.SILENT
        self.assertEqual(self.posts, [('C9', said, '1.0'), ('C9', said, '3.0'),
                                      ('C9', 'I could not finish: no model', '4.0')])  # fmt: skip

    def test_a_person_mentioned_reaches_the_agent_and_only_the_bot_is_dropped(self):
        self.trigger('mention', channel_name='ops')
        info = mock.Mock(json=lambda: {'ok': True, 'user': {'real_name': 'Ashwani', 'profile': {}}})
        with mock.patch('requests.request', return_value=info):
            self.said(
                'mention', {'channel': 'C9', 'ts': '1.0', 'text': '<@UBOT> ask <@U2> to merge'}
            )
        self.assertEqual(AgentTurn.objects.get().prompt, 'ask Ashwani <@U2> to merge')

    def test_a_message_says_the_time_zone_of_its_sender_when_slack_gives_one(self):
        self.zones['U1'] = 'Asia/Kolkata'
        self.trigger('mention')
        self.mention()
        self.assertEqual(AgentTurn.objects.get().prompt,
                         'Nishit <@U1> (time zone Asia/Kolkata): look at the logs')  # fmt: skip

    def test_the_box_tells_a_slack_turn_who_it_is_in_slack_and_a_job_run_its_job_note(self):

        self.trigger('mention')
        self.mention()
        asked = self.client.get(
            f'/api/devtools/host/work/{self.claim()}/agent/', **_bearer(self.box)
        ).json()
        self.assertIn(agents_slack_channel.SLACK_NOTE, asked['prompt'])
        self.assertIn('In Slack you are <@UBOT>', asked['agent']['instructions'])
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
        self.assertIn(f'{agents_slack_channel.JOB_NOTE} {agents_slack_channel.SLACK_STYLE}', ran)
        self.assertNotIn(agents_slack_channel.SLACK_NOTE, ran)

    def test_a_thread_line_is_one_line_however_many_the_message_has(self):
        self.trigger('mention')
        self.slack.replies.return_value = [
            {'ts': '2.0', 'text': 'one\ntwo\n\nthree'}, {'ts': '3.0', 'text': 'now'}
        ]  # fmt: skip
        self.mention(ts='3.0', thread_ts='2.0', text='<@UBOT> join in')
        self.assertIn('[2.0] someone: one two three\n', AgentTurn.objects.get().prompt)

    def test_an_event_has_its_slack_ts_and_whether_it_was_for_someone_else(self):
        self.trigger('mention')
        self.mention(ts='1.0')
        said = AgentEvent.objects.get().payload
        self.assertEqual((said['ts'], said['not_yours']), ('1.0', False))

    def test_a_mention_and_a_direct_message_are_tagged_and_an_aside_or_a_watch_is_not(self):
        self.trigger('mention', channel_id='*')
        self.said('mention', {'channel': 'C9', 'ts': '1.0', 'user': 'U1', 'text': '<@UBOT> hi'})
        self.said('mention', {'channel': 'D1', 'ts': '2.0', 'user': 'U1', 'text': 'hi', 'dm': True})
        self.said('message', {'channel': 'C9', 'ts': '3.0', 'thread_ts': '1.0', 'user': 'U1',
                              'text': 'thanks'})  # fmt: skip
        self.assertEqual([e.payload['tagged'] for e in addressed()], [True, True, False])
        AgentEvent.objects.all().delete()
        AgentTurn.objects.all().delete()
        self.trigger('watch', channel_id='C7')
        self.said('message', {'channel': 'C7', 'ts': '5.0', 'user': 'U1', 'text': 'hi'})
        self.assertFalse(AgentEvent.objects.get().payload['tagged'])

    def test_the_files_of_a_message_are_kept_with_it(self):
        files = [{'name': 'a.txt', 'url_private': 'u'}]
        self.trigger('mention')
        self.said('mention', {'channel': 'C9', 'ts': '2.0', 'thread_ts': '2.0', 'user': 'U1',
                              'text': '<@UBOT> see', 'files': files})  # fmt: skip
        self.assertEqual(AgentEvent.objects.get().payload['files'], files)

    def test_a_tagged_message_swaps_eyes_for_a_check_or_a_cross_and_an_untagged_one_does_not(self):
        self.trigger('mention')
        self.mention(ts='1.0')
        self.reply({'channel': 'C9', 'thread_ts': '1.0', 'user': 'U1'}, '2.0', 'thanks')
        self.mention(ts='3.0', thread_ts='1.0')
        first = AgentTurn.objects.get()
        agents.settle(first, Status.DONE, final='ok')
        both = AgentTurn.objects.exclude(pk=first.pk).get()  # the two that waited, in one run
        agents.settle(both, Status.FAILED, error='x')
        seen = []
        with mock.patch.object(agents_slack, '_api') as api:
            for turn in (first, both):
                api.reset_mock()
                turn.refresh_from_db()
                agents_slack_reply.reply(turn)
                seen.append([(c.kwargs['timestamp'], c.kwargs['name']) for c in api.call_args_list])
        self.assertEqual(seen, [[('1.0', 'eyes'), ('1.0', 'white_check_mark')],
                                [('3.0', 'eyes'), ('3.0', 'x')]])  # fmt: skip


class SlackEditTests(SlackCase):
    def edit(self, old, new, ts='2.0', thread_ts='1.0'):
        self.said('message', {'channel': 'C9', 'ts': ts, 'thread_ts': thread_ts, 'user': 'U1',
                              'text': new, 'edited_from': old})  # fmt: skip

    def test_an_edit_in_an_agent_s_thread_reaches_it_with_the_old_text_and_leave_to_pass(self):
        self.trigger('mention')
        self.mention(ts='1.0')
        self.slack.add_reaction.reset_mock()
        self.edit('the logs?', 'the metrics?')
        said = addressed()
        self.assertEqual(len(said), 2)
        self.assertIn('the metrics?', said[1].text)
        self.assertIn('which said: "the logs?"', said[1].text)
        self.assertIn(agents_slack.EDITED, said[1].text)
        self.assertFalse(said[1].payload['tagged'])
        self.slack.add_reaction.assert_not_called()

    def test_an_edit_where_no_agent_has_the_thread_does_nothing_and_triggers_stay_quiet(self):
        self.trigger('mention')
        self.trigger('match', words=['logs'])
        self.trigger('watch')
        self.edit('hi', 'the logs', ts='5.0', thread_ts='5.0')
        self.edit('hi', 'the logs', ts='6.0', thread_ts=None)
        self.assertEqual(addressed(), [])

    def test_an_edit_that_newly_tags_the_bot_is_left_to_app_mention_but_an_old_tag_is_not(self):
        self.trigger('mention')
        self.mention(ts='1.0')
        self.edit('look', '<@UBOT> look')
        self.assertEqual(len(addressed()), 1)
        self.edit('<@UBOT> look', '<@UBOT> look again')
        self.assertEqual(len(addressed()), 2)

    def test_an_edit_run_that_answers_nothing_posts_no_silent_notice(self):
        self.trigger('mention')
        self.mention(ts='1.0')
        self.edit('the logs?', 'the metrics?')
        self.edit('the logs?', 'the traces?', ts='3.0')
        asked = AgentTurn.objects.get()
        agents.settle(asked, Status.DONE, final='ok')
        edits = AgentTurn.objects.exclude(pk=asked.pk).get()
        agents.settle(edits, Status.DONE, final='NOTHING')
        for t in (asked, edits):
            t.refresh_from_db()
            agents_slack_reply.reply(t)
        self.assertEqual(self.posts, [('C9', 'ok', '1.0')])


class SilentNoticeTests(SlackCase):
    def test_an_untagged_turn_that_answers_nothing_posts_no_notice_but_a_tagged_one_does(self):
        self.trigger('mention')
        self.mention(ts='1.0')
        self.said('message', {'channel': 'C9', 'thread_ts': '1.0', 'user': 'U1', 'ts': '2.0',
                              'text': 'thanks!'})  # fmt: skip
        tagged = AgentTurn.objects.get()
        agents.settle(tagged, Status.DONE, final='NOTHING')
        untagged = AgentTurn.objects.exclude(pk=tagged.pk).get()
        agents.settle(untagged, Status.DONE, final='NOTHING')
        for t in (tagged, untagged):
            t.refresh_from_db()
            agents_slack_reply.reply(t)
        self.assertEqual(self.posts, [('C9', agents_slack_reply.SILENT, '1.0')])


class SocketTests(SlackCase):
    def test_an_event_sent_again_after_a_reconnect_is_written_once(self):
        event = {'type': 'message', 'channel': 'C9', 'ts': '9.0', 'user': 'U1', 'text': 'hi'}

        def req(ts):
            payload = {'event': {**event, 'ts': ts}}
            return SimpleNamespace(type='events_api', envelope_id='e', payload=payload)

        client = mock.Mock()
        sdk = {
            n: mock.Mock()
            for n in ('slack_sdk', 'slack_sdk.socket_mode', 'slack_sdk.socket_mode.response')
        }
        with mock.patch.dict('sys.modules', sdk):
            for ts in ('9.0', '9.0', '9.1'):
                agents_socket._on_request('T1', client, req(ts))
        self.assertEqual(AgentEvent.objects.count(), 2)
        self.assertEqual(client.send_socket_mode_response.call_count, 3)
