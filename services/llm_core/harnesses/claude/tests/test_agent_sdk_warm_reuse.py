"""The warm registry: when a client is REUSED, and when it is thrown away.

The flag gate, the cache key, the fresh per-call session id, and the three
things that end a warm client's life — idle TTL, the max-calls recycle, and a
dead subprocess found by the liveness probe.

Run from the repo root:
    PYTHONPATH=services .venv/bin/python -m unittest llm_core.harnesses.claude.tests.test_agent_sdk_warm_reuse -v
"""

import os
import unittest

from llm_core import agent_sdk
from llm_core.harnesses.claude.agent_sdk import warm_stats
from llm_core.harnesses.claude.tests.agent_sdk_warm_harness import _WarmBase


class WarmFlagAndReuseTest(_WarmBase):
    def test_flag_off_never_touches_warm_registry(self):
        os.environ.pop('VARIC_WARM_SDK', None)
        self._install_factory()
        runner, cold_calls = self._runner()
        result = runner.run_completion(prompt='p', system='s', model='m')
        self.assertEqual(result.text, 'COLD')
        self.assertEqual(len(cold_calls), 1)
        self.assertEqual(self.created, [])
        stats = warm_stats()
        self.assertEqual(stats['sessions'], 0)
        self.assertEqual(stats['misses'], 0)
        self.assertEqual(stats['hits'], 0)

    def test_warm_reuse_second_call_hits_same_client(self):
        self._install_factory()
        runner, cold_calls = self._runner()
        r1 = runner.run_completion(prompt='p1', system='s', model='m')
        r2 = runner.run_completion(prompt='p2', system='s', model='m')
        self.assertEqual(r1.text, 'warm-reply')
        self.assertEqual(r2.text, 'warm-reply')
        self.assertEqual(r1.tokens_input, 3)
        self.assertEqual(r1.tokens_output, 5)
        self.assertEqual(len(self.created), 1)  # ONE resident client
        self.assertEqual(len(self.created[0].session_ids), 2)
        self.assertEqual(cold_calls, [])
        stats = warm_stats()
        self.assertEqual(stats['sessions'], 1)
        self.assertEqual(stats['misses'], 1)
        self.assertEqual(stats['hits'], 1)
        self.assertEqual(stats['cold_fallbacks'], 0)

    def test_cache_keyed_on_model_system_and_token(self):
        self._install_factory()
        runner, _ = self._runner()
        runner.run_completion(prompt='p', system='s', model='m1')
        runner.run_completion(prompt='p', system='s', model='m2')
        runner.run_completion(prompt='p', system='s2', model='m1')
        runner.run_completion(prompt='p', system='s', model='m1', oauth_token='tok')
        runner.run_completion(prompt='p', system='s', model='m1')  # reuse of the 1st
        self.assertEqual(len(self.created), 4)
        self.assertEqual(self.created[1].kwargs['model'], 'm2')
        self.assertEqual(self.created[2].kwargs['system'], 's2')
        self.assertEqual(self.created[3].kwargs['oauth_token'], 'tok')
        stats = warm_stats()
        self.assertEqual(stats['sessions'], 4)
        self.assertEqual(stats['misses'], 4)
        self.assertEqual(stats['hits'], 1)

    def test_fresh_session_id_per_call_both_query_shapes(self):
        self._install_factory()
        runner, _ = self._runner()
        runner.run_completion(prompt='p1', system='s', model='m')
        block = {
            'type': 'image',
            'source': {'type': 'base64', 'media_type': 'image/png', 'data': 'AA=='},
        }
        runner.run_completion(prompt='p2', system='s', model='m', attachments=[block])
        client = self.created[0]
        self.assertEqual(len(client.session_ids), 2)
        self.assertNotIn('default', client.session_ids)
        self.assertNotEqual(client.session_ids[0], client.session_ids[1])
        for sid in client.session_ids:
            self.assertRegex(sid, r'^[0-9a-f]{32}$')
        # the attach turn rode the dict-generator shape with blocks intact
        self.assertEqual(len(client.dict_messages), 1)
        content = client.dict_messages[0]['message']['content']
        self.assertEqual(content[0], {'type': 'text', 'text': 'p2'})
        self.assertEqual(content[1], block)


class WarmLifecycleTest(_WarmBase):
    def test_idle_ttl_expiry_evicts_and_rebuilds_warm(self):
        self._install_factory()
        runner, cold_calls = self._runner()
        runner.run_completion(prompt='p1', system='s', model='m')
        with agent_sdk._WARM_LOCK:
            session = next(iter(agent_sdk._WARM_SESSIONS.values()))
        session.last_used -= 10 * 3600  # idle far past any sane TTL
        result = runner.run_completion(prompt='p2', system='s', model='m')
        self.assertEqual(result.text, 'warm-reply')  # still warm, not cold
        self.assertEqual(len(self.created), 2)
        self.assertTrue(self.created[0].disconnected)
        self.assertEqual(cold_calls, [])
        stats = warm_stats()
        self.assertEqual(stats['sessions'], 1)
        self.assertEqual(stats['evictions'], 1)
        self.assertEqual(stats['recycles'], 0)

    def test_max_calls_recycles_client(self):
        os.environ['VARIC_WARM_SDK_MAX_CALLS'] = '1'
        self._install_factory()
        runner, cold_calls = self._runner()
        runner.run_completion(prompt='p1', system='s', model='m')
        result = runner.run_completion(prompt='p2', system='s', model='m')
        self.assertEqual(result.text, 'warm-reply')
        self.assertEqual(len(self.created), 2)
        self.assertTrue(self.created[0].disconnected)
        self.assertEqual(cold_calls, [])
        stats = warm_stats()
        self.assertEqual(stats['recycles'], 1)
        self.assertEqual(stats['evictions'], 0)
        self.assertEqual(stats['cold_fallbacks'], 0)

    def test_dead_subprocess_probe_evicts_and_rebuilds(self):
        self._install_factory()
        runner, _ = self._runner()
        runner.run_completion(prompt='p1', system='s', model='m')

        class _Proc:
            returncode = 1

        class _Transport:
            _process = _Proc()

        self.created[0]._transport = _Transport()  # probe sees an exited subprocess
        result = runner.run_completion(prompt='p2', system='s', model='m')
        self.assertEqual(result.text, 'warm-reply')
        self.assertEqual(len(self.created), 2)
        stats = warm_stats()
        self.assertEqual(stats['evictions'], 1)
        self.assertEqual(stats['sessions'], 1)


if __name__ == '__main__':
    unittest.main()
