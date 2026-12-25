"""The agent event inbox (R915, R916): every source writes an event, a chat runs one at a time,
the messages that wait in it are answered together, a source's own id starts one run at most,
and only the inbox makes turns.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_inbox
"""

import ast
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase
from django.utils import timezone

from core import boot_sweep
from devtools import agents, agents_inbox, agents_slack, agents_slack_reply, agents_socket
from devtools.models import Agent, AgentEvent, AgentTurn, HostWork
from devtools.tests.test_cloud_agents import AgentCase, _bearer
from devtools.tests.test_cloud_agents_slack import SlackCase

Status = AgentTurn.Status
Source = AgentEvent.Source


class SlackIngestTests(SlackCase):
    def test_the_event_is_recorded_before_slack_is_told_it_arrived(self):
        acked = []
        sdk = {n: mock.Mock()
               for n in ('slack_sdk', 'slack_sdk.socket_mode', 'slack_sdk.socket_mode.response')}  # fmt: skip
        client = mock.Mock()
        client.send_socket_mode_response.side_effect = lambda r: acked.append(
            list(AgentEvent.objects.values_list('status', flat=True))
        )
        event = {'type': 'message', 'channel': 'C9', 'channel_type': 'channel', 'ts': '5.0',
                 'user': 'U1', 'text': 'hello'}  # fmt: skip
        with mock.patch.dict('sys.modules', sdk):
            req = SimpleNamespace(type='events_api', envelope_id='e', payload={'event': event})
            agents_socket._on_request('T1', client, req)
            agents_socket._on_request('T1', client, req)  # sent again after a reconnect
        self.assertEqual(acked, [['received'], ['received']])

    def test_a_restart_handles_an_unfinished_slack_event_again(self):
        for state in ('queued', 'running'):
            decided = boot_sweep.decide('devtools.tasks.drain_agent_events', state, 0)
            self.assertEqual(decided[0], boot_sweep.REDRIVE)
        self.trigger('mention')
        payload = {'team_id': 'T1', 'channel': 'C9', 'ts': '1.0', 'thread_ts': '1.0',
                   'user': 'U1', 'text': '<@UBOT> hi', 'kind': 'mention'}  # fmt: skip
        AgentEvent.objects.create(source=Source.SLACK, key='k', status='received', payload=payload)
        agents_inbox.drain()  # the boot's, or the minute's
        self.assertEqual(AgentEvent.objects.get().turn, AgentTurn.objects.get())

    def test_an_event_whose_worker_died_is_taken_by_a_later_drain(self):
        self.trigger('mention')
        payload = {'team_id': 'T1', 'channel': 'C9', 'ts': '1.0', 'user': 'U1',
                   'text': '<@UBOT> hi', 'kind': 'mention'}  # fmt: skip
        e = AgentEvent.objects.create(source=Source.SLACK, key='k', status='received',
                                      payload=payload, claimed_at=timezone.now(), attempts=1)  # fmt: skip
        agents_inbox.drain()
        self.assertFalse(AgentTurn.objects.exists())  # its worker may still be on it
        AgentEvent.objects.filter(pk=e.pk).update(claimed_at=timezone.now() - timedelta(minutes=3))
        agents_inbox.drain()
        self.assertEqual(AgentTurn.objects.count(), 1)

    def test_a_message_handled_twice_starts_one_run(self):
        self.trigger('mention')
        self.mention(ts='1.0')
        self.mention(ts='1.0')  # Slack sent it again, or a restart handled it again
        self.assertEqual(AgentTurn.objects.count(), 1)
        self.mention(ts='2.0', thread_ts='1.0', text='<@UBOT> and now?')
        self.assertEqual(AgentEvent.objects.count(), 2)

    def test_a_message_no_agent_takes_is_dropped_and_says_why(self):
        self.mention(ts='1.0')
        e = AgentEvent.objects.get()
        self.assertEqual((e.status, e.error), ('dropped', 'No agent takes this message.'))


class DirectMessageTests(SlackCase):
    def test_a_direct_message_naming_someone_is_still_for_the_agent(self):
        self.trigger('mention', channel_id='*')
        to = agents_slack.on_mention(self.conn, {'channel': 'D1', 'ts': '1.0', 'user': 'U1',
                                                 'dm': True, 'text': '<@U2> meet my agent'})  # fmt: skip
        self.assertNotIn(agents_slack.NOT_YOURS, to.text)
        self.assertFalse(to.payload['not_yours'])


class BatchTests(AgentCase):
    def spec(self, work_id):
        r = self.client.get(f'/api/devtools/host/work/{work_id}/agent/', **_bearer(self.box))
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def busy_chat(self):
        first = self.turn('first')
        work = self.claim()
        self.spec(work)
        return first['session'], work

    def test_messages_that_waited_are_answered_together_in_one_run(self):
        session, work = self.busy_chat()
        second = self.turn('second', session=session)
        third = self.turn('third', session=session)
        self.assertEqual((second['turn_id'], second['queued']), (None, True))
        waiting = self.client.get(f'/api/agents/{self.agent["id"]}/events/?session={session}')
        self.assertEqual([m['text'] for m in waiting.json()], ['second', 'third'])
        self.finish(work)
        run = self.spec(self.claim())
        self.assertLess(run['prompt'].index('second'), run['prompt'].index('third'))
        self.assertIn('2 messages', run['prompt'])
        self.assertEqual(HostWork.objects.filter(kind=HostWork.Kind.AGENTS).count(), 2)
        self.finish(HostWork.objects.latest('id').pk, final='both')
        turn = self.client.get(f'/api/agents/turns/{run["turn_id"]}/').json()
        self.assertEqual([m['text'] for m in turn['messages']], ['second', 'third'])
        self.assertEqual(turn['final_text'], 'both')
        done = AgentEvent.objects.filter(pk__in=[second['event_id'], third['event_id']])
        self.assertEqual(set(done.values_list('status', flat=True)), {'done'})

    def test_a_job_is_never_merged_with_messages(self):
        session, work = self.busy_chat()
        row = Agent.objects.get(pk=self.agent['id'])
        job = agents_inbox.post(Source.APP, agent=row, session=session, text='run the job',
                                job={'id': 1, 'what': 'x'})  # fmt: skip
        self.turn('a message', session=session)
        self.finish(work)
        run = self.spec(self.claim())
        self.assertEqual(run['turn_id'], AgentEvent.objects.get(pk=job.pk).turn_id)
        self.assertNotIn('a message', run['prompt'])

    def test_a_message_taken_back_while_it_waits_leaves_the_batch(self):
        session, work = self.busy_chat()
        second = self.turn('second', session=session)
        self.turn('third', session=session)
        url = f'/api/agents/events/{second["event_id"]}/'
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.delete(url).status_code, 409)
        self.finish(work)
        self.assertNotIn('second', self.spec(self.claim())['prompt'])

    def test_a_chat_starts_one_run_however_many_drains_run(self):
        session, work = self.busy_chat()
        self.turn('second', session=session)
        AgentTurn.objects.filter(work_id=work).update(status=Status.DONE)  # ended, nobody said
        self.assertEqual((agents_inbox.drain(), agents_inbox.drain()), (1, 0))
        self.assertEqual(AgentTurn.objects.filter(status__in=agents.ACTIVE).count(), 1)

    def test_a_message_sent_twice_with_one_idempotency_key_is_one_message(self):
        url = f'/api/agents/{self.agent["id"]}/turns/'
        sent = [self.post(url, {'prompt': 'hi'}, HTTP_IDEMPOTENCY_KEY='k1').json() for _ in '12']
        self.assertEqual(sent[0], sent[1])
        self.assertEqual(AgentTurn.objects.count(), 1)


class WebhookDedupeTests(AgentCase):
    def test_a_sender_s_retry_of_one_delivery_is_one_run(self):
        r = self.post('/api/agents/triggers/', {'agent_id': self.agent['id'], 'kind': 'webhook',
                                                'config': {'prompt': 'Go'}})  # fmt: skip
        path = '/' + r.json()['url'].split('://', 1)[1].split('/', 1)[1]
        self.client.logout()
        hits = [self.post(path, {}, HTTP_X_GITHUB_DELIVERY='d1').json() for _ in '12']
        self.assertEqual(hits[0]['turn_id'], hits[1]['turn_id'])
        self.post(path, {})  # no delivery id: nothing to dedupe on
        self.assertEqual(AgentTurn.objects.count(), 2)


class DesktopHookListenerTests(SimpleTestCase):
    def test_the_desktop_listener_passes_the_sender_s_delivery_id_on(self):
        import urllib.request

        from devtools import agents_hooks, agents_triggers

        with mock.patch.object(agents_triggers, 'receive', return_value=(200, {})) as got:
            req = urllib.request.Request(f'{agents_hooks.base_url()}/api/agents/hooks/5/tok/',
                                         data=b'{}', headers={'idempotency-key': 'd1'})  # fmt: skip
            urllib.request.urlopen(req, timeout=10).read()
        self.assertEqual(got.call_args.kwargs['delivery'], 'd1')


class SlackBatchTests(SlackCase):
    def test_every_merged_message_gets_its_check_and_the_run_one_reply(self):
        self.trigger('mention')
        self.mention(ts='1.0')
        self.mention(ts='2.0', thread_ts='1.0', text='<@UBOT> one')
        self.mention(ts='3.0', thread_ts='1.0', text='<@UBOT> two')
        first = AgentTurn.objects.get()
        agents.settle(first, Status.DONE, final='ok')
        run = AgentTurn.objects.exclude(pk=first.pk).get()
        agents.settle(run, Status.DONE, final='both')
        with mock.patch.object(agents_slack, '_api') as api:
            self.posts.clear()
            agents_slack_reply.reply(AgentTurn.objects.get(pk=run.pk))
        marked = [(c.kwargs['timestamp'], c.kwargs['name']) for c in api.call_args_list]
        self.assertEqual(marked, [('2.0', 'eyes'), ('2.0', 'white_check_mark'),
                                  ('3.0', 'eyes'), ('3.0', 'white_check_mark')])  # fmt: skip
        self.assertEqual(len(self.posts), 1)
        self.assertTrue(self.posts[0][1].endswith('both'))


class OnlyTheInboxMakesTurnsTests(SimpleTestCase):
    def test_no_module_but_the_inbox_creates_a_turn(self):
        root = Path(__file__).resolve().parents[1]
        makers = set()
        for path in root.rglob('*.py'):
            rel = path.relative_to(root).as_posix()
            if rel.startswith(('tests/', 'migrations/')):
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                if isinstance(node, ast.Call) and _makes_a_turn(node.func):
                    makers.add(rel)
        self.assertEqual(makers, {'agents_inbox.py'})  # it is found: the scan reads the tree


def _makes_a_turn(func) -> bool:
    if isinstance(func, ast.Name):
        return func.id == 'AgentTurn'
    on = isinstance(func, ast.Attribute) and isinstance(func.value, ast.Attribute)
    return (on and func.attr in ('create', 'bulk_create', 'get_or_create', 'update_or_create')
            and func.value.attr == 'objects' and getattr(func.value.value, 'id', '') == 'AgentTurn')  # fmt: skip
