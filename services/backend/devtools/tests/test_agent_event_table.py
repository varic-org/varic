"""The agent event table: one row per thing an agent may act on, deduped on the source's own id,
and one run at a time per chat, held by the database.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agent_event_table
"""

from datetime import UTC, datetime

from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, tag

from devtools import agents_inbox_keys as keys
from devtools.models import Agent, AgentEvent, AgentTurn

Source, Status = AgentEvent.Source, AgentEvent.Status


@tag('desktop')
class EventTableTests(TestCase):
    def setUp(self):
        self.agent = Agent.objects.create(name='a')

    def refused(self, **fields):
        with self.assertRaises(IntegrityError), transaction.atomic():
            AgentEvent.objects.create(**fields)

    def test_a_source_s_own_id_is_written_once(self):
        AgentEvent.objects.create(source=Source.SLACK, key='k', status=Status.RECEIVED)
        self.refused(source=Source.SLACK, key='k', status=Status.RECEIVED)
        AgentEvent.objects.create(source=Source.WEBHOOK, key='k', agent=self.agent, session=1)
        for _ in range(2):  # no id: no dedupe
            AgentEvent.objects.create(source=Source.APP, agent=self.agent, session=1)

    def test_an_event_waits_in_a_chat_and_runs_in_a_turn(self):
        AgentEvent.objects.create(source=Source.SLACK, status=Status.RECEIVED)
        AgentEvent.objects.create(source=Source.SLACK, status=Status.DROPPED)
        self.refused(source=Source.APP, status=Status.PENDING)
        self.refused(source=Source.APP, status=Status.RUNNING, agent=self.agent, session=1)
        turn = AgentTurn.objects.create(agent=self.agent, session=1, prompt='x')
        AgentEvent.objects.create(source=Source.APP, status=Status.RUNNING, agent=self.agent,
                                  session=1, turn=turn)  # fmt: skip

    def test_a_chat_has_one_active_run(self):
        AgentTurn.objects.create(agent=self.agent, session=1, prompt='x', status='done')
        AgentTurn.objects.create(agent=self.agent, session=1, prompt='x', status='running')
        AgentTurn.objects.create(agent=self.agent, session=2, prompt='x', status='queued')
        with self.assertRaises(IntegrityError), transaction.atomic():
            AgentTurn.objects.create(agent=self.agent, session=1, prompt='x', status='queued')


class KeyTests(TestCase):
    def test_each_source_spells_its_key_one_way(self):
        self.assertEqual(keys.slack('mention', 'T1', 'C1', '1.0'), 'mention:T1:C1:1.0:')
        edit = keys.slack('message', 'T1', 'C1', '1.0', 'was')
        self.assertNotEqual(edit, keys.slack('message', 'T1', 'C1', '1.0', 'was not'))
        self.assertEqual((keys.webhook(3, ''), keys.webhook(3, 'd1')), ('', '3:d1'))
        self.assertEqual(keys.app(4, ''), '')
        slot = datetime(2026, 11, 16, 9, 0, tzinfo=UTC)
        self.assertEqual(keys.schedule(5, slot), '5:2026-11-16T09:00:00+00:00')
        self.assertLessEqual(len(keys.webhook(1, 'x' * 500)), 200)


BEFORE = [('devtools', '0184_agent_proactive_cron')]
AFTER = [('devtools', '0187_one_active_turn_per_chat')]


@tag('desktop')
class InFlightTurnsMigration(TransactionTestCase):
    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(target)
        return executor.loader.project_state(target).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_turns_in_flight_become_events_and_waiting_turns_leave_the_chat(self):
        apps = self.migrate(BEFORE)
        agent = apps.get_model('devtools', 'Agent').objects.create(name='a')
        work = apps.get_model('devtools', 'HostWork').objects.create(kind='agents')
        Turn = apps.get_model('devtools', 'AgentTurn')
        made = lambda prompt, **kw: Turn.objects.create(agent=agent, session=1, prompt=prompt, **kw)  # noqa: E731
        made('old', status='done', settings={'slack_ts': '0.5'})
        run = made('run', work=work, source='trigger', settings={
            'model': 'm', 'slack_event': 'x', 'slack_ts': '1.0', 'tagged': True})  # fmt: skip
        made('carried', settings={'answered_in': run.pk})
        made('waiting', settings={'model': 'm', 'files': [{'name': 'f'}]})

        apps = self.migrate(AFTER)
        Turn = apps.get_model('devtools', 'AgentTurn')
        Event = apps.get_model('devtools', 'AgentEvent')
        self.assertEqual(sorted(Turn.objects.values_list('prompt', flat=True)), ['old', 'run'])
        rows = {e.text: e for e in Event.objects.all()}
        self.assertEqual(set(rows), {'run', 'carried', 'waiting'})
        self.assertEqual((rows['run'].status, rows['run'].turn_id, rows['run'].source),
                         ('running', run.pk, 'slack'))  # fmt: skip
        self.assertEqual(rows['run'].payload, {'ts': '1.0', 'tagged': True})
        self.assertEqual((rows['carried'].status, rows['carried'].turn_id), ('running', run.pk))
        self.assertEqual((rows['waiting'].status, rows['waiting'].turn_id), ('pending', None))
        self.assertEqual(rows['waiting'].payload, {'files': [{'name': 'f'}]})
        self.assertEqual(rows['waiting'].run['settings'], {'model': 'm'})
        self.assertEqual(Turn.objects.get(pk=run.pk).settings, {'model': 'm'})
        self.assertEqual(Turn.objects.get(prompt='old').settings, {'slack_ts': '0.5'})
