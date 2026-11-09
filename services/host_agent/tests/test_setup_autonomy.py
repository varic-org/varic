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


if __name__ == '__main__':
    unittest.main()
