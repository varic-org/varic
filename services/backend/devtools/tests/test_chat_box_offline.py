"""Chat with the project's box offline: the code tools say so at once, everything else answers
(R434, R436 -- proposed).

DB-GATED: Django TestCases needing the Postgres `db` host.
Run: infra/scripts/backend_tests.sh devtools.tests.test_chat_box_offline

A box attached to the project and NO channel for it (no live key in Redis), or no box at
all. What a person lives with:

  * read_file comes back as one `[unavailable] Box offline: ...` sentence naming the box, in
    well under a second, and nothing asks the box anything;
  * the connected sources in the same round still answer and the answer still streams;
  * the model is told to make no claim about unread code and to open with the mock's
    sentence; a workstream's chat also offers a queued ticket, General chat never does;
  * the readiness the chat strip polls says the box is offline, so the strip shows;
  * a project with no box reads no code either -- the repo lives only on a box -- and says
    that no box is connected, without a network call.

Redis is the in-memory fake `test_box_rpc` uses: no gate boots a Redis.
"""

import time
from unittest.mock import patch

from django.utils import timezone

from llm_core.providers.vendor_tools import RoundResult

from .. import box_rpc
from ..factories import attach_box
from ..models import DevToolsConversation, RunSession
from . import test_box_rpc as rpc
from .test_chat_sources import _CloudSourced


def _round(*calls):
    return RoundResult(
        'let me look',
        [{'id': f't{i}', 'name': n, 'input': a} for i, (n, a) in enumerate(calls)],
        'tool_use',
        'gpt-5.6-terra',
        100,
        10,
    )


class _Offline(_CloudSourced):
    def setUp(self):
        super().setUp()
        box_rpc._client = rpc.FakeRedis()
        self.addCleanup(setattr, box_rpc, '_client', None)
        self.box = attach_box(self.project, name='hetzner-1', last_seen_at=timezone.now())


class CodeToolsFailFastAndOtherSourcesAnswer(_Offline):
    def _offline_turn(self, **extra):
        rounds = [_round(('read_file', {'path': 'app/models.py'}), ('sources', {}))]
        with patch.object(box_rpc, 'call', wraps=box_rpc.call) as call:
            started = time.monotonic()
            resp, round_ = self._turn(rounds=rounds, **extra)
            elapsed = time.monotonic() - started
        return resp, round_, elapsed, call

    def test_read_file_names_the_offline_box_in_under_a_second_without_asking_it(self):
        _resp, round_, elapsed, call = self._offline_turn()
        results = self._results(round_)
        self.assertIn('[unavailable] Worker offline: hetzner-1 is not connected', results)
        self.assertLess(elapsed, 1.0)
        call.assert_not_called()

    def test_a_connected_source_in_the_same_round_still_answers_and_the_answer_streams(self):
        resp, round_, _elapsed, _call = self._offline_turn()
        self.assertIn('2 sources connected', self._results(round_))
        frames = self._frames(resp)
        self.assertEqual(''.join(f.get('delta', '') for f in frames), 'The answer is 42.')
        self.assertTrue(frames[-1].get('done'))

    def test_general_chat_is_told_the_rule_and_offered_no_ticket(self):
        _resp, round_, _elapsed, _call = self._offline_turn()
        system = round_.call_args.kwargs['system']
        self.assertIn('Make NO claim about code you have not read', system)
        self.assertIn('hetzner-1 is offline, so I couldn’t read the code for this.', system)
        self.assertIn('Ask again once the worker is back', system)
        self.assertNotIn('Extract tickets', system)

    def test_a_workstreams_chat_is_also_offered_a_queued_ticket(self):
        stream = RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name='Billing',
            auto_close=False,
            status=RunSession.Status.ACTIVE,
        )
        _resp, round_, _elapsed, _call = self._offline_turn(stream_id=stream.id)
        self.assertEqual(DevToolsConversation.objects.get().stream_id, stream.id)
        self.assertIn(
            'queue this as a ticket — use Extract tickets', round_.call_args.kwargs['system']
        )


class TheStripIsTold(_Offline):
    def _online(self):
        r = self.client.get(f'/api/devtools/projects/{self.project.id}/readiness/')
        self.assertEqual(r.status_code, 200, r.content[:300])
        return r.json()['box']['online']

    def test_a_box_polling_for_work_but_without_a_channel_reads_offline(self):
        self.assertFalse(self._online())

    def test_and_online_again_the_moment_its_channel_is_back(self):
        box_rpc._client.set(box_rpc.LIVE.format(self.box.id), 'conn', ex=45)
        self.assertTrue(self._online())


class ABoxThatStopsAnsweringMidTurnIsAskedOnce(_Offline):
    """Its live key has not expired yet, so the turn starts on the box -- and the box is not
    there. The first silence costs one deadline; every later code call is the same sentence
    at once."""

    def test_one_deadline_then_every_code_call_fails_fast(self):
        box_rpc._client.set(box_rpc.LIVE.format(self.box.id), 'conn', ex=45)
        silent = box_rpc.BoxTimeout('The worker did not answer within 8s.')
        rounds = [_round(('read_file', {'path': 'a.py'})), _round(('read_file', {'path': 'b.py'}))]
        with patch.object(box_rpc, 'call', side_effect=silent) as call:
            _resp, round_ = self._turn(rounds=rounds)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(
            self._results(round_).count('Worker offline: The worker did not answer within 8s.'), 2
        )


class AProjectWithNoBoxReadsNoCode(_CloudSourced):
    def test_read_file_says_no_box_is_connected_and_the_model_makes_no_claim(self):
        with patch.object(box_rpc, 'call') as call:
            _resp, round_ = self._turn(rounds=[_round(('read_file', {'path': 'app/models.py'}))])
        call.assert_not_called()
        self.assertIn('[unavailable] No worker is connected to this project', self._results(round_))
        system = round_.call_args.kwargs['system']
        self.assertIn('Make NO claim about code you have not read', system)
        self.assertIn(
            'No worker is connected to this project, so I couldn’t read the code for this.', system
        )
        self.assertNotIn('Worker offline', system)
