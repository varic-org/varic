"""Run: PYTHONPATH=services python -m unittest host_agent.tests.test_setup_autonomy -v"""

from __future__ import annotations

import unittest

from host_agent.tests.test_setup_interactive import ROW, Recorder, run, wait_for


class TestAutonomyReachesTheConversation(unittest.TestCase):
    def test_the_units_value_is_what_the_conversation_starts_in(self):
        _client, seen, _payload = run(lambda **k: None, row={**ROW, 'autonomy': 'auto'})
        self.assertEqual(seen['autonomy'], 'auto')

    def test_an_older_varic_that_sends_none_is_manual(self):
        _client, seen, _payload = run(lambda **k: None)
        self.assertEqual(seen['autonomy'], 'manual')

    def test_a_flip_mid_run_reaches_the_live_conversation(self):
        client = Recorder()
        client.inbox = [{'id': 1, 'kind': 'autonomy', 'value': 'auto'}]
        seen = {}

        def agent(conv, **_k):
            seen['auto'] = wait_for(lambda: conv.inbox.auto)
            seen['acked'] = wait_for(lambda: 1 in client.acks)

        run(agent, client)
        self.assertEqual(seen, {'auto': True, 'acked': True})


class RepoImageReachesTheBoxTest(unittest.TestCase):
    def test_the_kept_answer_and_this_boxs_engine_ride_the_conversation(self):
        _client, seen, _payload = run(lambda **k: None, row={**ROW, 'repo_image': 'yes'})
        ctx = seen['image']
        self.assertEqual((ctx.pid, ctx.allowed, ctx.runtime.bin), (3, 'yes', 'docker'))

    def test_the_machine_is_built_in_the_chosen_image_at_its_root(self):
        from host_agent import setup_unit
        from setup_engine.image_turn import Chosen

        chosen = Chosen('varic-repo/p3:abc', '/app', ('/app/node_modules',), '0:0')

        got = {}

        def agent(machine, **_k):
            machine('/tmp/ws', runtimes=None, chosen=chosen)
            got.update(setup_unit.cage.CageMachine.call_args.kwargs)

        run(agent)
        kw = got
        self.assertEqual(
            (kw['image'], kw['user'], kw['root']), ('varic-repo/p3:abc', '0:0', '/app')
        )
        self.assertEqual(kw['volumes'], ('/app/node_modules',))


if __name__ == '__main__':
    unittest.main()


class EndSessionOnABlockedRunTest(unittest.TestCase):
    def test_the_wall_is_kept_not_replaced_by_you_pressed_stop(self):
        # F9: End session on a run blocked on Python 2.7 filed it as "you pressed Stop".
        from host_agent.setup_unit import _ending

        wall = 'This project asks for Python 2.7.18 (`.python-version`). No build here.'
        got = _ending({'blocked_by': wall}, stopped=True, paused=False, commit='', machine=None)
        self.assertEqual((got['ok'], got['error'], got['blocked']), (False, wall, True))
        self.assertNotIn('error_kind', got)
        live = _ending({}, stopped=True, paused=False, commit='', machine=None)
        self.assertEqual(live, {'ok': False, 'error_kind': 'stopped'})


class EndSessionOnAVerifiedRunTest(unittest.TestCase):
    def test_verified_then_ended_is_recorded_as_verified_not_failed_stopped(self):
        # e2e cloud: a run that verified, then Stop, was filed `failed / stopped`.
        from host_agent.setup_unit import _ending

        out = {'verified': True, 'runbook': '# Run it', 'end_check': [{'kind': 'http_ok'}],
               'commands': [{'argv': ['npm', 'start'], 'background': 'web'},
                            {'argv': ['mise', 'install'], 'refused': 'no'}]}  # fmt: skip
        got = _ending(out, stopped=True, paused=False, commit='abc', machine=None)
        self.assertTrue(got['ok'])
        self.assertTrue(got['verified'])
        self.assertTrue(got['detail']['ended'])
        self.assertNotIn('error_kind', got)
        # The refused command is not a step of what was saved.
        self.assertEqual([c['argv'] for c in got['plan']['commands']], [['npm', 'start']])
