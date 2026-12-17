"""A running ticket can be stopped, and a run that was ended says what happened.

The runner learns of a stop by asking (`GET /runner/jobs/stop-requests/`), ends the
ticket's CLI through `runtime/supervise.py`, and the chain reports the ticket blocked with
the reason. Whatever the CLI had committed stays on its branch.

Run: python3 -m unittest runner.tests.test_ticket_stop
"""

import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner import main  # noqa: E402
from runner.tests.test_chain import TICKET, _batch, _Drive  # noqa: E402

stop = main._stop_mod
supervise = stop.supervise


def _git(cwd, *args):
    return subprocess.run(
        ['git', '-C', cwd, *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def _repo() -> str:
    d = tempfile.mkdtemp(prefix='stop-repo-')
    _git(d, 'init', '-q', '-b', 'feat/thing-j42')
    _git(d, 'config', 'user.email', 't@example.invalid')
    _git(d, 'config', 'user.name', 'T')
    _git(d, 'commit', '-q', '--allow-empty', '-m', 'base')
    return d


class _Resp:
    def __init__(self, status, body=None):
        self.status_code = status
        self._body = body

    def json(self):
        return self._body


class _Ticks:
    """A cell's stop event that lets the watcher poll `rounds` times, then ends it."""

    def __init__(self, rounds):
        self.rounds = rounds

    def wait(self, timeout=None):
        self.rounds -= 1
        return self.rounds < 0

    def is_set(self):
        return self.rounds < 0


class CapabilityTest(unittest.TestCase):
    def test_the_runner_says_it_can_stop_on_every_claim(self):
        self.assertIn('stop', main.RUNNER_CAPS)
        self.assertIn('stop', main.CAPS_PARAM['caps'].split(','))


class WatcherTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(stop._ASKED.clear)

    def _watch(self, responses, rounds=None):
        asked = {'T-1': threading.Event(), 'T-2': threading.Event()}
        stop._ASKED.update(asked)
        get = mock.Mock(side_effect=responses)
        with mock.patch.object(main.requests, 'get', get):
            stop._watch(
                'http://x', {'A': 'b'}, {7: 'T-1', 8: 'T-2'}, _Ticks(rounds or len(responses))
            )
        return asked, get

    def test_it_asks_about_its_own_jobs(self):
        _, get = self._watch([_Resp(200, {'stop': []})])
        get.assert_called_once_with(
            'http://x/api/devtools/runner/jobs/stop-requests/',
            params={'jobs': '7,8'},
            headers={'A': 'b'},
            timeout=10,
        )

    def test_a_named_job_stops_its_ticket_and_only_its_ticket(self):
        asked, _ = self._watch([_Resp(200, {'stop': [8]})])
        self.assertFalse(asked['T-1'].is_set())
        self.assertTrue(asked['T-2'].is_set())

    def test_a_control_plane_without_the_route_is_asked_once(self):
        _, get = self._watch([_Resp(404), _Resp(200, {'stop': [7]})], rounds=5)
        self.assertEqual(get.call_count, 1)

    def test_a_dropped_connection_is_asked_again(self):
        asked, get = self._watch([OSError('down'), _Resp(503), _Resp(200, {'stop': [7]})])
        self.assertEqual(get.call_count, 3)
        self.assertTrue(asked['T-1'].is_set())

    def test_the_tickets_are_forgotten_when_the_cell_ends(self):
        self._watch([_Resp(200, {'stop': []})])
        self.assertEqual(stop._ASKED, {})

    def test_the_cell_gets_a_heartbeat_and_a_watcher_that_end_together(self):
        beats = []
        with (
            mock.patch.object(main, '_heartbeat_loop', lambda *a, **kw: beats.append((a, kw))),
            mock.patch.object(stop, '_watch') as watch,
        ):
            ended, lease_lost = stop.start_cell_threads('http://x', {}, [7, 8], ['T-1', 'T-2'])
            for _ in range(100):
                if beats and watch.called:
                    break
                threading.Event().wait(0.01)
        self.assertEqual(beats[0][0][0], 'http://x/api/devtools/runner/jobs/7/heartbeat/')
        self.assertIs(beats[0][0][2], ended)
        self.assertIs(beats[0][0][3], lease_lost)
        self.assertEqual(beats[0][1], {'job_id': 7})
        self.assertEqual(watch.call_args[0][2], {7: 'T-1', 8: 'T-2'})
        self.assertIs(watch.call_args[0][3], ended)
        self.assertEqual(set(stop._ASKED), {'T-1', 'T-2'})


class ChainTest(unittest.TestCase):
    """What the board is told when a ticket's CLI was ended."""

    def setUp(self):
        self.repo = _repo()
        self.notes = []
        self.addCleanup(stop._ASKED.clear)

    def _run(self, worker, **over):
        shared = main.SharedState()

        def patch_status(tid, status, *a, **kw):
            self.notes.append((tid, status, kw.get('note')))

        stamped = mock.Mock()
        with (
            _Drive(_run_worker=worker, _patch_ticket_status=patch_status, **over) as drive,
            mock.patch.object(main.requests, 'patch', stamped),
        ):
            main.run_chain(['T-1'], _batch(self.repo), shared)
        return shared, drive, stamped

    def test_a_vendor_refusal_blocks_the_ticket_with_the_vendors_words_and_no_retry(self):
        said = 'google says this key has no quota for this. In google’s words: “limit: 20”'
        retry = mock.Mock()

        def worker(*a, **kw):
            raise supervise.RunInterrupted('infra', said, ['line\n'])

        shared, drive, _ = self._run(worker, _retry_blocked_ticket=retry)
        self.assertEqual(shared.blocked_ids, ['T-1'])
        self.assertEqual(shared.done_ids, [])
        self.assertEqual(shared.batch_errors['T-1'], ('infra', said))
        press = ' After that: Reset, then Run, to try again.'
        self.assertEqual(self.notes, [('T-1', 'blocked', f'⚠ {said}{press}')])
        retry.assert_not_called()
        self.assertEqual(drive.seen['bughunter'], [])

    def test_work_committed_before_the_run_was_ended_stays_on_the_branch_and_is_named(self):
        def worker(ticket, ctx, cwd, *a, **kw):
            with open(os.path.join(cwd, 'README.md'), 'w') as f:
                f.write('done so far\n')
            _git(cwd, 'add', '-A')
            _git(cwd, 'commit', '-q', '-m', 'ticket T-1: half')
            raise supervise.RunInterrupted('timeout', 'No progress for 15 minutes.')

        shared, _, stamped = self._run(worker)
        self.assertEqual(_git(self.repo, 'log', '-1', '--format=%s'), 'ticket T-1: half')
        self.assertEqual(shared.batch_errors['T-1'][0], 'timeout')
        self.assertEqual(
            self.notes[0][2],
            '⚠ No progress for 15 minutes. What it had committed is kept on feat/thing-j42.'
            ' Reset, then Run, to try again.',
        )
        stamped.assert_called_once()
        self.assertEqual(stamped.call_args[0][0], 'http://x/api/devtools/runner/tickets/T-1/')
        self.assertEqual(stamped.call_args[1]['json'], {'runner_branch': 'feat/thing-j42'})

    def test_a_long_refusal_keeps_the_advice_and_whole_sentences_of_the_vendors_words(self):
        """A ticket's note holds 600 characters. Google's sentence names the limit LAST,
        so the leading sentences are the ones that go, and no sentence is cut in two."""
        lead = (
            'Google says this key’s quota is used up (429) — it comes back when the quota resets.'
        )
        generic = 'You exceeded your current quota, please check your plan and billing details.'
        metric = (
            'Quota exceeded for metric: generativelanguage.googleapis.com/'
            'generate_content_free_tier_requests, limit: 20, model: gemini-4-hydrogen.'
        )
        words = ' '.join([generic] * 5 + [metric])
        tail = ' Reset, then Run, to try again.'
        note = stop.note_for(f'{lead} In Google’s words: “{words}”', tail)
        self.assertLessEqual(len(note), 600)
        self.assertTrue(note.startswith(f'⚠ {lead} In Google’s words: “You exceeded'))
        self.assertTrue(note.endswith(f'{generic} {metric}”{tail}'), note)
        self.assertNotIn('…', note)
        self.assertEqual(stop.note_for('short'), '⚠ short')
        self.assertEqual(len(stop.note_for('x' * 900)), 600)

    def test_a_stop_is_reported_as_a_stop(self):
        def worker(*a, **kw):
            raise supervise.RunInterrupted(supervise.STOPPED, supervise.STOPPED_MESSAGE)

        shared, _, stamped = self._run(worker)
        self.assertEqual(shared.batch_errors['T-1'], ('stopped', 'Stopped by you.'))
        self.assertEqual(
            self.notes, [('T-1', 'blocked', '⚠ Stopped by you. Reset, then Run, to try again.')]
        )
        stamped.assert_not_called()

    def test_a_stop_during_a_review_does_not_land_the_ticket(self):
        """A review that dies is advisory, so its error is swallowed where it runs. The
        ticket must still not be reported done."""
        asked = threading.Event()
        stop._ASKED['T-1'] = asked

        def review(*a, **kw):
            asked.set()  # the person pressed Stop while the reviewer was reading
            return []

        shared, _, _ = self._run(lambda *a, **kw: _ok(), _bughunter_review=review)
        self.assertEqual(shared.done_ids, [])
        self.assertEqual(shared.blocked_ids, ['T-1'])
        self.assertEqual(shared.batch_errors['T-1'], ('stopped', 'Stopped by you.'))

    def test_the_stop_reaches_the_cli_the_chain_starts(self):
        asked = threading.Event()
        asked.set()
        stop._ASKED['T-1'] = asked
        seen = []

        def worker(*a, **kw):
            seen.append(supervise.stop_requested())
            supervise.check()

        shared, _, _ = self._run(worker)
        self.assertEqual(seen, [True])
        self.assertEqual(shared.batch_errors['T-1'][0], 'stopped')
        self.assertFalse(supervise.stop_requested(), 'the scope outlived its ticket')

    def test_a_ticket_nobody_stopped_is_untouched(self):
        shared, _, _ = self._run(lambda *a, **kw: _ok())
        self.assertEqual(shared.done_ids, ['T-1'])


def _ok():
    return main.WorkerResult(
        ticket=dict(TICKET),
        status='IMPLEMENTED',
        files=['src/a.ts'],
        notes='did the thing',
        metrics={'cost_usd': 0.01, 'turns': 3},
    )


class JobStatusTest(unittest.TestCase):
    """A job whose every ticket was ended is not a finished job, whatever was committed."""

    def test_only_ended_tickets(self):
        ended = main.BatchResult(done=[], blocked=['T-1'], errors={'T-1': ('stopped', 'x')})
        self.assertTrue(stop.only_interrupted(ended))

    def test_a_done_ticket_or_an_ordinary_block_keeps_the_old_rule(self):
        mixed = main.BatchResult(done=['T-2'], blocked=['T-1'], errors={'T-1': ('stopped', 'x')})
        agent = main.BatchResult(done=[], blocked=['T-1'], errors={'T-1': ('agent', 'x')})
        self.assertFalse(stop.only_interrupted(mixed))
        self.assertFalse(stop.only_interrupted(agent))
        self.assertFalse(stop.only_interrupted(main.BatchResult(done=[], blocked=[])))


if __name__ == '__main__':
    unittest.main()
