"""How a Slack trigger's runs answer: each message in a chat of its own, or quietly.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_slack_manner
"""

from unittest import mock

from devtools import (
    agents,
    agents_background,
    agents_jobs,
    agents_slack,
    agents_slack_apps,
    agents_slack_channel,
    agents_slack_reply,
    agents_slack_tools,
    agents_triggers,
)
from devtools.models import AgentEvent, AgentTrigger, AgentTurn
from devtools.tests import slack_app_posts as posts
from devtools.tests.test_agents_slack_apps import AppCase
from devtools.tests.test_cloud_agents import _bearer
from devtools.tests.test_cloud_agents_slack import addressed

DONE, FAILED = AgentTurn.Status.DONE, AgentTurn.Status.FAILED
ASK = {'channel': 'C9', 'user': 'U1'}


class MannerCase(AppCase):
    def ask(self, ts, text, thread=None):
        self.said(
            'message', {**ASK, 'ts': ts, 'text': text, **({'thread_ts': thread} if thread else {})}
        )

    def end(self, turn, final='', status=DONE, error=''):
        agents.settle(turn, status, final=final, error=error)
        turn.refresh_from_db()
        agents_slack_reply.reply(turn)

    def instructions(self):
        """What the worker is told for the next run it takes."""
        work = self.claim()
        r = self.client.get(f'/api/devtools/host/work/{work}/agent/', **_bearer(self.box))
        self.assertEqual(r.status_code, 200, r.content)
        return str(r.json())


class OwnChatTests(MannerCase):
    def setUp(self):
        super().setUp()
        self.trigger('watch', prompt='support requests', own_chats=True)

    def test_two_requests_at_once_get_a_chat_and_an_answer_each(self):
        self.ask('1.0', 'I cannot log in')
        self.ask('2.0', 'where is my invoice?')
        first, second = AgentTurn.objects.order_by('id')
        self.assertNotEqual(first.session, second.session)
        self.end(second, 'Under Billing.')
        self.end(first, 'Reset your password.')
        self.assertEqual(self.posts, [('C9', 'Under Billing.', '2.0'),
                                      ('C9', 'Reset your password.', '1.0')])  # fmt: skip

    def test_it_asks_and_the_reply_in_the_thread_goes_on_in_that_chat(self):
        self.ask('1.0', 'please refund my order')
        turn = AgentTurn.objects.get()
        self.end(turn, 'Which order?')
        self.ask('2.0', 'another request')
        self.ask('3.0', 'order 42', thread='1.0')
        went_on = AgentTurn.objects.latest('id')
        self.assertEqual(went_on.session, turn.session)
        self.assertIn('order 42', went_on.prompt)
        self.assertEqual(went_on.reply_to['thread_ts'], '1.0')

    def test_a_request_it_could_not_finish_is_not_left_unanswered(self):
        self.ask('1.0', 'I cannot log in')
        self.end(AgentTurn.objects.get(), status=FAILED, error='no model')
        self.assertIn('could not finish', self.posts[0][1])

    def test_it_is_told_what_it_is_there_for_and_to_answer(self):
        self.ask('1.0', 'I cannot log in')
        self.assertNotIn(agents_slack.WATCH_REMINDER, addressed()[0].text)
        said = self.instructions()
        self.assertIn('support requests', said)
        self.assertIn('answer every message that is for you', said)
        self.assertNotIn('Reply only when a message needs', said)


class QuietTests(MannerCase):
    def setUp(self):
        super().setUp()
        self.trigger('match', words=['cannot read properties'], quiet=True)
        self.posted(posts.SENTRY)
        self.turn = AgentTurn.objects.get()

    def test_it_is_told_so_and_posts_nothing_whatever_comes_of_the_run(self):
        self.assertIn(agents_slack_channel.QUIET_NOTE, self.instructions().replace("\\'", "'"))
        self.turn.refresh_from_db()
        agents_slack_reply.waiting(self.turn, {'text': 'git push'})
        with self.assertRaisesRegex(ValueError, 'works quietly'):
            agents_slack_tools.tool(self.turn, 'slack_post', {'text': 'hi'})
        self.end(self.turn, 'Fixed it.')
        agents_slack_reply.reply(AgentTurn(agent=self.turn.agent, status=FAILED, error='x',
                                     settings=self.turn.settings, reply_to=self.turn.reply_to))  # fmt: skip
        self.assertEqual(self.posts, [])

    def test_people_talking_there_start_nothing_until_one_names_it(self):
        self.end(self.turn, 'Fixed it.')
        self.ask('11.0', 'who has this?', thread='10.0')
        self.assertEqual(AgentTurn.objects.count(), 1)
        self.assertEqual(AgentEvent.objects.latest('id').status, AgentEvent.Status.DROPPED)
        self.said('mention', {**ASK, 'ts': '12.0', 'thread_ts': '10.0', 'text': '<@UBOT> what did you do?'})  # fmt: skip
        asked = AgentTurn.objects.latest('id')
        self.assertEqual(asked.session, self.turn.session)
        self.end(asked, 'I fixed the null cart.')
        self.assertEqual(self.posts, [('C9', 'I fixed the null cart.', '10.0')])

    def test_the_follow_up_of_its_background_command_is_quiet_too(self):
        self.end(self.turn, 'Started the build.')
        work = self.turn.work
        work.params = {**work.params, 'turn_id': self.turn.id}
        agents_background._follow_up(work, {'command': 'make'}, 'ended.')
        self.end(AgentTurn.objects.latest('id'), 'Built.')
        self.assertEqual(AgentTurn.objects.count(), 2)
        self.assertEqual(self.posts, [])


class QuietEverywhereTests(MannerCase):
    """Quiet holds for whatever a quiet run leads to."""

    def setUp(self):
        super().setUp()
        self.t = self.trigger('match', words=['cannot read properties'], quiet=True)
        self.posted(posts.SENTRY)
        self.turn = AgentTurn.objects.get()

    def chatter(self, ts):
        self.ask(ts, 'who has this?', thread='10.0')
        return AgentEvent.objects.latest('id').status

    def test_chatter_after_a_background_commands_follow_up_starts_nothing(self):
        self.end(self.turn, 'Started the build.')
        self.turn.work.params = {**self.turn.work.params, 'turn_id': self.turn.id}
        agents_background._follow_up(self.turn.work, {'command': 'make'}, 'ended.')
        self.end(AgentTurn.objects.latest('id'), 'Built.')
        self.assertEqual(self.chatter('11.0'), AgentEvent.Status.DROPPED)
        self.assertEqual((AgentTurn.objects.count(), self.posts), (2, []))

    def test_a_job_it_sets_is_quiet_and_so_is_the_thread_after_it(self):
        self.instructions()
        self.turn.refresh_from_db()
        said = agents_jobs.tool(self.turn, 'schedule_run', {'when': 'every 5m', 'prompt': 'Look.'})
        self.assertNotIn('answers in this Slack thread', said)
        self.end(self.turn, 'Looking again later.')
        job = AgentTrigger.objects.get(kind='schedule')
        with self.captureOnCommitCallbacks(execute=True):
            ran = agents_triggers.fire(job)
        note = self.instructions().replace("\\'", "'")
        self.assertIn(agents_slack_channel.JOB_NOTE, note)
        self.assertIn(agents_slack_channel.QUIET_NOTE, note)
        ran.refresh_from_db()
        agents_slack_reply.waiting(ran, {'text': 'git push'})
        with self.assertRaisesRegex(ValueError, 'works quietly'):
            agents_slack_tools.tool(ran, 'slack_post', {'text': 'hi'})
        self.end(ran, status=FAILED, error='no model')
        self.assertEqual(self.chatter('11.0'), AgentEvent.Status.DROPPED)
        agents_jobs.cancel(job, 'in the app')
        self.assertEqual(self.posts, [])

    def test_a_job_marked_quiet_by_the_agent_asks_for_no_approval_in_the_thread(self):
        turn = AgentTurn(agent=self.turn.agent, reply_to=self.turn.reply_to,
                         settings={'job': {'id': 1, 'quiet': True}})  # fmt: skip
        agents_slack_reply.waiting(turn, {'text': 'git push'})
        self.assertEqual(self.posts, [])

    def test_tried_again_from_the_app_it_still_cannot_post_there(self):
        self.end(self.turn, status=FAILED, error='no model')
        again = agents.retry(self.turn).turn
        with self.assertRaisesRegex(ValueError, 'works quietly'):
            agents_slack_tools.tool(again, 'slack_post', {'text': 'hi'})

    def test_another_apps_post_that_names_the_bot_does_not_end_it(self):
        self.end(self.turn, 'Fixed.')
        for n, name in enumerate(('<@UBOT>', '&lt;@UBOT&gt;')):
            text = f'cannot read properties {name}'
            self.posted(
                {**posts.SENTRY, 'ts': f'2{n}.0', 'text': text, 'blocks': [], 'attachments': []}
            )
            turn = AgentTurn.objects.latest('id')
            self.assertEqual(turn.reply_to['thread_ts'], f'2{n}.0')
            self.assertTrue(turn.quiet, name)

    def test_the_limit_is_not_announced_in_the_thread(self):
        self.end(self.turn, 'NOTHING')
        with mock.patch.object(agents_slack_apps, 'RUNS', 1):
            self.posted({**posts.SENTRY, 'ts': '20.0'})
        self.assertIn('already started', AgentEvent.objects.latest('id').error)
        self.assertEqual(self.posts, [])


class OneChatTests(MannerCase):
    def test_a_quiet_watch_is_told_what_to_watch_for(self):
        self.trigger('watch', prompt='failed deploys', quiet=True)
        self.ask('1.0', 'deploy 12 failed')
        said = self.instructions()
        self.assertIn('failed deploys', said)
        self.assertIn('you work quietly', said)
        self.assertNotIn('your answer is posted', said)

    def test_asked_by_name_in_a_watched_thread_it_must_answer(self):
        self.trigger('watch', prompt='failed deploys')
        self.ask('1.0', 'deploy 12 failed')
        self.instructions()
        self.end(AgentTurn.objects.get(), 'NOTHING')
        self.said('mention', {**ASK, 'ts': '2.0', 'thread_ts': '1.0', 'text': '<@UBOT> why?'})
        asked = AgentTurn.objects.latest('id')
        self.assertNotIn(agents_slack.WATCH_REMINDER, asked.prompt)
        said = self.instructions()
        self.assertIn('answer every message that is for you', said)
        self.assertNotIn('Reply only when a message needs', said)
        asked.refresh_from_db()
        self.end(asked, status=FAILED, error='no model')
        self.assertIn('could not finish', self.posts[-1][1])

    def test_watching_again_by_tool_keeps_how_it_answers(self):
        self.trigger('watch', prompt='old', quiet=True, own_chats=True)
        self.ask('1.0', 'x')
        self.slack.conversations_info.return_value = {'channel': {'id': 'C9', 'name': 'ops'}}
        conn = agents_slack.for_agent(AgentTurn.objects.get().agent)
        agents_slack_tools._watch(
            AgentTurn.objects.get(), conn, 'C9', 'slack_watch', {'job': 'new'}
        )
        config = AgentTrigger.objects.get(kind='watch').config
        self.assertEqual(
            (config['prompt'], config['quiet'], config['own_chats']), ('new', True, True)
        )


class SettingTests(MannerCase):
    def test_the_two_settings_are_on_or_off(self):
        for key in ('quiet', 'own_chats'):
            r = self.post('/api/agents/triggers/', {
                'agent_id': self.agent['id'], 'kind': 'watch',
                'config': {'channel_id': 'C9', 'prompt': 'x', key: 'yes'}})  # fmt: skip
            self.assertEqual(r.status_code, 400, r.content)
