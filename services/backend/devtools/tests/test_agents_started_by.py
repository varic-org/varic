"""A run nobody typed says what started it; a chat keeps only what it picked, the rest follows
the agent as it is now; a chat a schedule started is not named after its internal prompt.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_started_by
"""

from datetime import UTC, datetime
from unittest import mock

from agents_core import routing
from devtools import agents, agents_box, agents_chats
from devtools.connection_scope import SYSTEM
from devtools.models import Agent, AgentTrigger, AgentTurn

from .test_cloud_agents import AgentCase, _bearer


class StartedByTests(AgentCase):
    def setUp(self):
        super().setUp()
        self.row = Agent.objects.get(pk=self.agent['id'])

    def run_of(self, **kw):
        return AgentTurn.objects.create(agent=self.row, **{'session': 1, 'prompt': 'p', **kw})

    def test_a_scheduled_check_says_it_is_one_and_when_it_runs(self):
        self.row.proactive, self.row.proactive_tz = '38 20 * * *', 'Asia/Kolkata'
        self.row.save(update_fields=['proactive', 'proactive_tz'])
        said = agents_box.started_by(self.run_of(source='trigger', origin='proactive'))
        self.assertEqual(
            said,
            '(Started by your scheduled check (Cron 38 20 * * *, Asia/Kolkata). Nobody typed this; '
            'your reply is kept in this chat.)',
        )

    def test_a_trigger_run_names_its_trigger_and_a_test_says_so(self):
        t = AgentTrigger.objects.create(
            agent=self.row, kind='schedule', config={'days': [], 'time': '09:00'}
        )
        said = agents_box.started_by(self.run_of(source='trigger', origin='test', trigger=t))
        self.assertIn(f'your schedule trigger {t.id} (Every day at 09:00), a test run', said)

    def test_a_run_is_told_the_persons_local_time_not_utc(self):
        self.row.proactive_tz = 'Asia/Kolkata'
        self.row.save(update_fields=['proactive_tz'])
        t = AgentTrigger.objects.create(
            agent=self.row,
            kind='schedule',
            config={'days': [], 'time': '09:00', 'tz': 'Europe/Paris'},
        )
        self.assertEqual(
            agents_box._zone(self.run_of(source='trigger', origin='proactive')), 'Asia/Kolkata'
        )
        self.assertEqual(
            agents_box._zone(self.run_of(source='trigger', trigger=t, session=2)), 'Europe/Paris'
        )
        with mock.patch(
            'devtools.agents_box.timezone.now',
            return_value=datetime(2026, 11, 17, 3, 11, tzinfo=UTC),
        ):
            self.assertEqual(
                agents_box._now('Asia/Kolkata'), 'Tuesday 2026-11-17 08:41 Asia/Kolkata'
            )

    def test_a_typed_message_carries_the_browsers_zone_to_the_run(self):
        r = self.post(
            f'/api/agents/{self.agent["id"]}/turns/', {'prompt': 'hi', 'tz': 'America/New_York'}
        )
        self.assertEqual(r.status_code, 200, r.content)
        spec = self.client.get(
            f'/api/devtools/host/work/{self.claim()}/agent/', **_bearer(self.box)
        ).json()
        self.assertIn(' America/New_York)\n', spec['prompt'].splitlines()[0] + '\n')

    def test_a_message_someone_typed_says_nothing(self):
        self.assertEqual(agents_box.started_by(self.run_of(source='ui')), '')


class ChatSettingsTests(AgentCase):
    def setUp(self):
        super().setUp()
        self.row = Agent.objects.get(pk=self.agent['id'])

    def said(self, session, given):
        AgentTurn.objects.create(agent=self.row, session=session, prompt='p', status='done',
                                 settings=agents.resolve(self.row, given))  # fmt: skip

    def test_what_a_chat_picked_stays_and_the_rest_follows_the_agent(self):
        # the composer sends every setting each time: only what differs from the agent is a pick
        self.said(1, {'model': 'acme/m:free', 'effort': 'high'})
        self.said(2, {'model': 'acme/m:free', 'effort': ''})
        Agent.objects.filter(pk=self.row.pk).update(effort='low', model='m:new')
        self.assertEqual(agents._chat_settings(self.row, 1), {'effort': 'high'})
        self.assertEqual(agents._chat_settings(self.row, 2), {})

    def test_a_chat_from_before_picks_were_kept_follows_the_agent(self):
        AgentTurn.objects.create(agent=self.row, session=3, prompt='p', settings={'model': 'old'})
        self.assertEqual(agents._chat_settings(self.row, 3), {})


class ChatTitleTests(AgentCase):
    def test_the_list_says_whether_a_title_was_given(self):
        row = Agent.objects.get(pk=self.agent['id'])
        AgentTurn.objects.create(agent=row, session=1, prompt=routing.PROACTIVE_PROMPT,
                                 source='trigger', origin='proactive')  # fmt: skip
        AgentTurn.objects.create(agent=row, session=2, prompt='hi')
        row.titles = {'2': 'Mine'}
        row.save(update_fields=['titles'])
        got = {
            c['session']: (c['title'], c['renamed'])
            for c in agents_chats.sessions(row, actor=SYSTEM)
        }
        self.assertEqual(got, {1: (routing.PROACTIVE_PROMPT, False), 2: ('Mine', True)})
