"""Cloud agents watching a Slack channel: one chat per watch, the decision model skips the
noise, and a mention in a watched thread stays with its agent.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_cloud_agents_slack_watch
"""

from unittest import mock

from django.utils import timezone

from devtools.models import AgentTrigger, AgentTurn
from devtools.tests.test_cloud_agents import _bearer
from devtools.tests.test_cloud_agents_slack import SlackCase, addressed


def jev(*sure):
    """The project's decision model (Jev, on its OpenRouter key) answering `sure` in turn."""
    answers = iter(sure)
    return mock.patch('requests.post', side_effect=lambda *a, **k: mock.Mock(
        status_code=200, json=lambda: {'answers': {'yes': {'noul': next(answers)}}}))  # fmt: skip


def workflow_on_mentions(project, active=True):
    from agentbuilder.models import WorkflowDefinition

    trigger = {'id': 't', 'type': 'trigger', 'config': {'cfg': {'trigger': 'slack.mention'}}}
    return WorkflowDefinition.objects.create(project=project, owner=project.owner, name='Triage',
                                             is_active=active, nodes=[trigger], edges=[])  # fmt: skip


class NamedTests(SlackCase):
    """A new mention in a channel where only a watch or a match listens."""

    def named(self, otherwise='workflow', **event):
        with (
            mock.patch('agentbuilder.tasks.process_slack_mention') as workflow,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.said('mention', {'channel': 'C9', 'ts': '5.0', 'thread_ts': '5.0', 'user': 'U1',
                                  'text': '<@UBOT> which service is down?',
                                  'otherwise': otherwise, **event})  # fmt: skip
        return workflow

    def test_the_watching_agent_answers_in_the_thread(self):
        from devtools import agents, agents_slack

        self.trigger('watch', prompt='errors', quiet=True)
        workflow_on_mentions(self.project, active=False)
        self.named().assert_not_called()
        turn = AgentTurn.objects.get()
        self.assertIn('which service is down?', turn.prompt)
        self.assertNotIn('NOTHING', turn.prompt)  # asked by name: it must answer
        agents.settle(turn, AgentTurn.Status.DONE, final='Checkout.')
        turn.refresh_from_db()
        agents_slack.reply(turn)
        self.assertEqual(self.posts, [('C9', 'Checkout.', '5.0')])

    def test_so_does_one_listening_for_words_the_message_lacks(self):
        self.trigger('match', words=['payments'])
        self.named(otherwise='')  # this computer: no workflow lane
        self.assertEqual(AgentTurn.objects.count(), 1)

    def test_a_mention_trigger_and_an_active_workflow_come_first(self):
        self.trigger('watch', prompt='errors')
        workflow_on_mentions(self.project)
        self.named().assert_called_once()
        self.assertFalse(AgentTurn.objects.exists())
        mention = self.trigger('mention')
        self.named(ts='6.0', thread_ts='6.0').assert_not_called()
        self.assertEqual(AgentTurn.objects.get().trigger_id, mention['id'])

    def test_a_direct_message_is_not_a_channels(self):
        self.trigger('watch', channel_id='*', prompt='errors')
        self.named(otherwise='', channel='D1', dm=True)
        self.assertFalse(AgentTurn.objects.exists())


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
        said = addressed()
        self.assertEqual(len(said), 3)
        self.assertEqual({e.session for e in said}, {said[0].session})
        self.assertIn('TypeError: cart is undefined', said[0].text)
        self.assertIn('NOTHING', said[1].text)  # a resumed chat still gets the brief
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
        self.assertEqual(len(addressed()), 2)

    def test_a_mention_in_a_watch_thread_stays_with_its_agent(self):
        from devtools.tasks import agent_slack_mention

        self.trigger('watch', prompt='errors')
        workflow_on_mentions(self.project)
        with jev(0.9):
            self.message('1.0', 'payments failing')
        event = {'team_id': 'T1', 'channel': 'C9', 'ts': '2.0', 'thread_ts': '1.0', 'user': 'U1',
                 'text': '<@UBOT> and now?', 'workflow_otherwise': True}  # fmt: skip
        with (
            mock.patch('agentbuilder.tasks.process_slack_mention') as workflow,
            mock.patch('core.background.submit'),
            self.captureOnCommitCallbacks(execute=True),
        ):
            agent_slack_mention(event)
            agent_slack_mention({**event, 'ts': '3.0', 'thread_ts': '3.0'})  # no agent's: workflow
        said = addressed()  # the thread's chat took the first
        self.assertEqual(
            ([e.session for e in said], said[1].status), ([said[0].session] * 2, 'pending')
        )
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
        quiet = AgentTurn.objects.get()
        agents.settle(quiet, AgentTurn.Status.DONE, final='NOTHING')  # the next one runs then
        loud = AgentTurn.objects.exclude(pk=quiet.pk).get()
        agents.settle(loud, AgentTurn.Status.DONE, final='Looks like the card API is down.')
        from devtools import agents_slack

        quiet.refresh_from_db()
        loud.refresh_from_db()
        agents_slack.reply(quiet)
        agents_slack.reply(loud)
        self.assertEqual(self.posts, [('C9', 'Looks like the card API is down.', '2.0')])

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
