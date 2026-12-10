"""Run: PYTHONPATH=services python -m unittest host_agent.tests.test_setup_interactive -v"""

import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from host_agent import setup_unit, work
from host_agent.tests.test_agent import CFG, DOCKER, FakeClient, conversation_of

ROW = {
    'work_id': 9,
    'kind': 'setup',
    'project_id': 3,
    'github_repo': 'o/acme',
    'default_branch': 'main',
    'note': 'it runs with pnpm',
    'echo': True,
    'approve': ['docker compose up -d'],
    'digest': 'Last verdict: not verified.',
}


class Recorder(FakeClient):
    def __init__(self):
        super().__init__()
        self.wire = []
        self.acks = []
        self.checkpoints = []
        self.secrets = []
        self.inbox = []
        self.statuses = []
        self.stop = threading.Event()
        self._lock = threading.Lock()

    def progress(
        self,
        work_id,
        *,
        seq,
        frames,
        phase='',
        inbox_ack=0,
        checkpoint=None,
        secrets=None,
        status=None,
    ):
        with self._lock:
            self.wire.append(('progress', list(frames)))
            self.statuses.append(status)
            self.acks.append(inbox_ack)
            if secrets:
                self.secrets.append(dict(secrets))
            if checkpoint:
                self.checkpoints.append(checkpoint)
            acked = max(self.acks)
            return {
                'cancel': self.stop.is_set(),
                'inbox': [i for i in self.inbox if i['id'] > acked],
                'recorded': {'stored': True, 'why': ''} if checkpoint else None,
            }

    def frames(self):
        with self._lock:
            return [f for kind, fr in self.wire if kind == 'progress' for f in fr]

    def result(self, work_id, payload):
        self.wire.append(('result', payload))
        return super().result(work_id, payload)


def run(agent, client=None, row=ROW):
    client = client or Recorder()
    seen = {}

    def conversation(**kwargs):
        seen.update(kwargs)
        return agent(**kwargs)

    with (
        mock.patch.object(work, 'FLUSH_S', 0.01),
        mock.patch.object(work, 'BEAT_S', 0.05),
        mock.patch.object(work, 'FAST_S', 0.02),
        mock.patch.object(work, 'checkout', return_value=('/tmp/ws', 'c0ffee')),
        mock.patch.object(setup_unit.shutil, 'which', return_value='/usr/bin/claude'),
        mock.patch.object(setup_unit.shutil, 'rmtree'),
        mock.patch.object(setup_unit.cage, 'CageMachine'),
        mock.patch.object(setup_unit.cage, 'summary', return_value={'where': 'cage'}),
        mock.patch.dict(
            sys.modules,
            {'llm_core.harnesses.claude.auth': mock.MagicMock(ApiKey=lambda *a, **k: 'key')},
        ),
        conversation_of(conversation),
    ):
        payload = work.run_unit(CFG, client, dict(row), runtime=DOCKER)
    return client, seen, payload


def wait_for(pred, timeout=5):
    ev = threading.Event()
    for _ in range(int(timeout / 0.01)):
        if pred():
            return True
        ev.wait(0.01)
    return False


VERIFIED = {
    'verified': True,
    'runbook': '# run',
    'end_check': [{'kind': 'http_ok', 'url': 'http://localhost:5173/'}],
    'commands': [{'argv': ['pnpm', 'dev'], 'background': 'web'}],
}


class TestWhatThePersonSaid(unittest.TestCase):
    def test_the_first_message_the_yes_the_digest_and_the_stop_reach_the_conversation(self):
        _client, seen, _payload = run(lambda **k: VERIFIED)
        self.assertEqual(seen['note'], 'it runs with pnpm')
        self.assertTrue(seen['echo'], 'the person typed it, so it shows as said')
        self.assertEqual(seen['approved'], ['docker compose up -d'])
        self.assertEqual(seen['digest'], 'Last verdict: not verified.')
        self.assertTrue(hasattr(seen['cancel'], 'is_set') and hasattr(seen['cancel'], 'wait'))

    def test_a_message_typed_mid_run_reaches_the_same_conversation_and_is_acked(self):
        client = Recorder()
        client.inbox = [{'id': 1, 'kind': 'say', 'text': 'the app runs on port 5174'}]

        def agent(conv, **_k):
            self.assertTrue(wait_for(lambda: conv.said), 'the message never reached the box')
            self.assertTrue(wait_for(lambda: 1 in client.acks), 'the box never acked it')
            return VERIFIED

        _client, _seen, payload = run(agent, client)
        self.assertTrue(payload['ok'])

    def test_a_message_repeated_until_acked_is_handed_over_once(self):
        client = Recorder()
        client.inbox = [{'id': 1, 'kind': 'say', 'text': 'fake the database'}]
        said = {}

        def agent(conv, **_k):
            wait_for(lambda: client.acks.count(1) >= 3)
            said['all'] = list(conv.said)
            return VERIFIED

        run(agent, client)
        self.assertEqual(said['all'], ['fake the database'])

    def test_an_answer_continues_the_same_unit_in_the_same_call(self):
        client = Recorder()
        answers = {}

        def agent(consent, conv, **_k):
            def answer_when_asked():
                if not wait_for(
                    lambda: [f for f in client.frames() if f.get('event') == 'needs_you']
                ):
                    return
                ask = [f for f in client.frames() if f.get('event') == 'needs_you'][0]['ask']
                client.inbox = [{'id': 1, 'kind': 'answer', 'ask_id': ask['id'], 'value': 'yes'}]

            threading.Thread(target=answer_when_asked, daemon=True).start()
            answers['make'] = consent(['make', 'db'], 'ask', 'this runs a Makefile target')
            return VERIFIED

        _client, _seen, payload = run(agent, client)
        self.assertEqual(answers, {'make': True})
        self.assertEqual([kind for kind, _ in client.wire].count('result'), 1)
        self.assertTrue(payload['ok'])

    def test_an_already_approved_command_is_not_asked(self):
        answers = {}

        def agent(consent, **_k):
            answers['up'] = consent(['docker', 'compose', 'up', '-d'], 'ask', 'containers')
            return VERIFIED

        client, _seen, _payload = run(agent)
        self.assertEqual(answers, {'up': True})
        self.assertFalse([f for f in client.frames() if f.get('event') == 'needs_you'])

    def test_a_verified_result_mid_conversation_is_handed_in_once_without_ending_it(self):
        client = Recorder()

        def agent(on_event, **_k):
            on_event({'event': 'done', 'outcome': VERIFIED})
            wait_for(lambda: client.checkpoints)
            wait_for(lambda: [f for f in client.frames() if f.get('event') == 'recorded'])
            self.assertNotIn('result', [kind for kind, _ in client.wire])
            return VERIFIED

        _client, _seen, _payload = run(agent, client)
        self.assertEqual(len(client.checkpoints), 1)
        self.assertTrue(client.checkpoints[0]['verified'])
        self.assertEqual(client.checkpoints[0]['commit'], 'c0ffee')
        done = [f for f in client.frames() if f.get('event') == 'done'][0]
        self.assertNotIn('outcome', done, 'the raw agent answer went on the wire')
        self.assertTrue(done['frame']['verified'])

    def test_a_conversation_that_paused_with_nothing_verified_ends_the_unit_paused(self):
        _client, _seen, payload = run(lambda **k: {'verified': False, 'commands': []})
        self.assertEqual(payload['error_kind'], 'paused')
        self.assertFalse(payload['ok'])
        self.assertTrue(payload['frame']['paused'])

    def test_the_box_beats_fast_while_it_is_the_persons_move(self):
        client = Recorder()

        def agent(conv, **_k):
            conv.state = 'waiting_for_you'
            before = len(client.wire)
            threading.Event().wait(0.3)
            conv.state = 'paused'
            self.assertGreaterEqual(len(client.wire) - before, 5)
            return {'verified': False, 'commands': []}

        with mock.patch.object(work, 'BEAT_S', 60):
            run(agent, client)

    def test_every_event_is_posted_not_a_coarsened_sample(self):
        def agent(on_event, **_k):
            for n in range(5):
                on_event({'event': 'step_started', 'id': f's{n}'})
            return VERIFIED

        client, _seen, _payload = run(agent)
        posted = [f['id'] for f in client.frames() if f.get('event') == 'step_started']
        self.assertEqual(posted, ['s0', 's1', 's2', 's3', 's4'])

    def test_the_result_carries_the_laptops_terminal_frame(self):
        _client, _seen, payload = run(lambda **k: VERIFIED)
        self.assertEqual(payload['frame']['kind'], 'done')
        self.assertTrue(payload['frame']['verified'])
        self.assertEqual(payload['frame']['report']['steps'][0]['id'], 'pnpm dev')


class TestSecrets(unittest.TestCase):
    def test_a_secret_typed_on_a_box_goes_up_to_varic_once_on_the_next_beat(self):
        client = Recorder()

        def agent(save_secret, **_k):
            save_secret('DB_PASS', 'correct-horse-9')
            self.assertTrue(wait_for(lambda: client.secrets))
            return VERIFIED

        run(agent, client)
        self.assertEqual(client.secrets, [{'DB_PASS': 'correct-horse-9'}])

    def test_a_secret_the_card_saved_is_fetched_from_the_units_credential(self):
        client = Recorder()
        client.credential = lambda work_id: {
            'anthropic_key': 'k',
            'setup_model': 'claude-sonnet-4-6',
            'github_token': '',
            'app_env': {'STRIPE_KEY': 'sk_test_zzzz9'},
        }
        got = {}

        def agent(reload_env, **_k):
            got.update(reload_env())
            return VERIFIED

        run(agent, client)
        self.assertEqual(got, {'STRIPE_KEY': 'sk_test_zzzz9'})


class TestADeliveryThatFails(unittest.TestCase):
    def test_the_message_is_retried_and_the_beat_and_stop_keep_working(self):
        client = Recorder()
        client.inbox = [{'id': 1, 'kind': 'say', 'text': 'use port 4001'}]
        seen = {}

        def agent(conv, **_k):
            real, calls = conv.say, []

            def flaky(text, secrets=(), kept=()):
                calls.append(text)
                if len(calls) == 1:
                    raise RuntimeError('credential reload 502')
                real(text, secrets, kept)

            conv.say = flaky
            seen['landed'] = wait_for(lambda: conv.said == ['use port 4001'])
            seen['acked'] = wait_for(lambda: 1 in client.acks)
            client.stop.set()
            seen['stopped'] = wait_for(conv.cancel.is_set)
            return {}

        run(agent, client)
        self.assertTrue(seen['landed'], 'the message was lost')
        self.assertTrue(seen['acked'])
        self.assertTrue(seen['stopped'], 'the heartbeat died with the delivery')


class TestLiftedSecrets(unittest.TestCase):
    def test_names_lifted_from_the_first_message_and_a_later_one_reach_the_conversation(self):
        client = Recorder()
        client.inbox = [
            {'id': 1, 'kind': 'say', 'text': 'DATABASE_URL=••••', 'secrets': ['DATABASE_URL']}
        ]
        got = {}

        def agent(conv, **_k):
            wait_for(lambda: conv.said)
            got['secrets'] = list(conv.secrets)
            return VERIFIED

        run(agent, client, row={**ROW, 'secrets': ['ADMIN_TOKEN']})
        self.assertEqual(got['secrets'], ['ADMIN_TOKEN', 'DATABASE_URL'])


class TestStop(unittest.TestCase):
    def test_a_stop_from_varic_becomes_the_agents_cancel_and_ends_the_unit_stopped(self):
        client = Recorder()

        def agent(cancel, **_k):
            client.stop.set()
            self.assertTrue(cancel.wait(5), 'the cancel never reached the agent')
            return {'verified': False, 'commands': []}

        _client, _seen, payload = run(agent, client)
        self.assertEqual(payload, {'ok': False, 'error_kind': 'stopped'})
        self.assertEqual(client.wire[-1], ('result', payload))

    def test_a_stop_after_the_conversation_verified_is_recorded_verified_then_ended(self):
        client = Recorder()

        def agent(on_event, cancel, **_k):
            on_event({'event': 'done', 'outcome': VERIFIED})
            client.stop.set()
            self.assertTrue(cancel.wait(5))
            return VERIFIED

        _client, _seen, payload = run(agent, client)
        # Verified, then ended: never `failed / stopped` (e2e cloud, final round).
        self.assertEqual((payload['ok'], payload['verified']), (True, True))
        self.assertTrue(payload['detail']['ended'])
        self.assertEqual(len(client.checkpoints), 1, 'the verified work was never handed in')

    def test_a_stop_pressed_just_before_a_command_is_seen_at_that_command(self):
        client = Recorder()
        seen = {}

        def agent(cancel, **_k):
            client.stop.set()
            seen['at_boundary'] = cancel.is_set()
            return {'verified': False, 'commands': []}

        with mock.patch.object(work, 'FRESH_S', 0.0):
            run(agent, client)
        self.assertTrue(seen['at_boundary'])

    def test_a_stop_interrupts_the_command_in_flight_in_the_cage(self):
        client = Recorder()
        built = {}

        def agent(cancel, machine, **_k):
            built['box'] = machine('/tmp/ws/varic-setup-x')
            client.stop.set()
            self.assertTrue(cancel.wait(5))
            return {'verified': False, 'commands': []}

        run(agent, client)
        built['box'].interrupt.assert_called_once()

    def test_a_stop_that_lands_after_the_work_verified_keeps_the_work_as_verified(self):
        client = Recorder()

        def agent(cancel, **_k):
            client.stop.set()
            cancel.wait(5)
            return VERIFIED

        _client, _seen, payload = run(agent, client)
        self.assertEqual((payload['ok'], payload['verified']), (True, True))
        self.assertTrue(payload['detail']['ended'])
        self.assertEqual([c['verified'] for c in client.checkpoints], [True])


class FlakyResult(Recorder):
    def __init__(self, fails, error=None):
        super().__init__()
        self.fails = fails
        self.error = error or ConnectionError('connection reset')
        self.tries = 0

    def result(self, work_id, payload):
        self.tries += 1
        if self.tries <= self.fails:
            raise self.error
        return super().result(work_id, payload)


class TestTheResultLands(unittest.TestCase):
    def post(self, client):
        with (
            mock.patch.object(work, 'RESULT_BACKOFF_S', (0.01,)),
            mock.patch.object(work, 'RESULT_TRY_S', 0.5),
        ):
            work._post(client, 9, {'ok': True})

    def test_a_dropped_result_post_is_retried_until_it_lands(self):
        client = FlakyResult(fails=3)
        self.post(client)
        self.assertEqual(client.tries, 4)
        self.assertEqual(client.wire[-1], ('result', {'ok': True}))

    def test_a_deploys_5xx_is_retried_and_a_409_is_not(self):
        from host_agent.client import Refused

        client = FlakyResult(fails=1, error=Refused(502, 'bad gateway'))
        self.post(client)
        self.assertEqual(client.tries, 2)
        taken = FlakyResult(fails=5, error=Refused(409, 'no longer yours'))
        self.post(taken)
        self.assertEqual(taken.tries, 1)

    def test_it_gives_up_after_a_bounded_time(self):
        client = FlakyResult(fails=10_000)
        self.post(client)
        self.assertGreater(client.tries, 1)
        self.assertNotIn('result', [kind for kind, _ in client.wire])


if __name__ == '__main__':
    unittest.main()
