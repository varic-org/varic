"""Setup on the user's own server: Varic's own loop dials the stored server, every command
goes through setup's shell, the read tools read the project, and a window too small for the
conversation trims old output before it refuses.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_owned_runner -v
"""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from llm_core.providers import vendor_tools
from llm_core.providers.base import RoundResult
from setup_engine.llm import PlannerUnavailable
from setup_engine.owned_runner import TRIMMED, OwnedRunner

SERVER = {'base_url': 'http://127.0.0.1:11434/v1', 'token': 'zz-own', 'execution_mode': 'local'}


class _Shell:
    def __init__(self):
        self.calls = []

    def tools(self):
        return [{'name': 'run', 'description': 'run', 'input_schema': {'type': 'object'}}]

    def call(self, name, args):
        self.calls.append((name, args))
        return f'exit 0: {args["argv"]}', False


def _round(text='', calls=()):
    return RoundResult(text, [dict(c) for c in calls], 'tool_use' if calls else 'end_turn', 'm')


class OwnedRunnerTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        with open(os.path.join(self.root, 'package.json'), 'w') as f:
            f.write('{"scripts": {"dev": "vite"}}')

    def _turn(self, rounds, endpoint=SERVER, shell=None, cap=60):
        seen = []

        def tool_round(provider, model, key, messages, tools, **kw):
            seen.append(
                {
                    'provider': provider,
                    'model': model,
                    'key': key,
                    'messages': [dict(m) for m in messages],
                    'tools': [t['name'] for t in tools],
                    **kw,
                }
            )
            nxt = rounds.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt

        shell = shell or _Shell()
        statuses, said = [], []
        with mock.patch.object(vendor_tools, 'tool_round', side_effect=tool_round):
            result = OwnedRunner(endpoint).run_turn(
                'Set up the project.',
                'SYSTEM',
                'endpoint/zz-qwen',
                self.root,
                cap,
                'no more reads',
                lambda name, args: statuses.append(name),
                lambda text, ids=(): said.append((text, list(ids))),
                sources=shell,
            )
        return result, seen, shell, statuses, said

    def test_a_turn_reads_runs_through_the_shell_and_ends_on_the_answer(self):
        rounds = [
            _round(
                'Reading it.', [{'id': 'a', 'name': 'read_file', 'input': {'path': 'package.json'}}]
            ),
            _round('', [{'id': 'b', 'name': 'run', 'input': {'argv': ['npm', 'install']}}]),
            _round('It runs.'),
        ]
        result, seen, shell, statuses, said = self._turn(rounds)
        self.assertEqual(result.text, 'It runs.')
        self.assertEqual(shell.calls, [('run', {'argv': ['npm', 'install']})])
        self.assertEqual(statuses, ['read_file', 'run'])
        self.assertEqual(said[0], ('Reading it.', ['a']))
        first = seen[0]
        self.assertEqual((first['provider'], first['key']), ('endpoint', 'zz-own'))
        self.assertEqual(first['base_url'], 'http://127.0.0.1:11434')
        self.assertEqual(first['system'], 'SYSTEM')
        self.assertIn('run', first['tools'])
        self.assertIn('read_file', first['tools'])
        read_back = seen[1]['messages'][-1]['content'][0]['content']
        self.assertIn('"dev": "vite"', read_back)

    def test_reads_past_the_cap_are_answered_with_the_cap_message(self):
        read = {'id': 'r', 'name': 'list_files', 'input': {}}
        rounds = [_round('', [read]), _round('', [dict(read, id='s')]), _round('done')]
        _, seen, *_ = self._turn(rounds, cap=1)
        self.assertNotIn('list_files', seen[1]['tools'])
        self.assertEqual(seen[2]['messages'][-1]['content'][0]['content'], 'no more reads')

    def test_a_small_window_trims_old_output_before_it_refuses(self):
        run = {'id': 'a', 'name': 'run', 'input': {'argv': ['cat', 'big']}}

        class _Loud(_Shell):
            def call(self, name, args):
                return 'x' * 40_000, False

        rounds = [_round('', [run]), _round('done')]
        result, seen, *_ = self._turn(rounds, {**SERVER, 'window': 12_000}, shell=_Loud())
        self.assertEqual(result.text, 'done')
        self.assertEqual(seen[1]['messages'][-1]['content'][0]['content'], TRIMMED)
        with self.assertRaises(PlannerUnavailable) as said:
            self._turn([_round('done')], {**SERVER, 'window': 100})
        self.assertIn('larger than your server’s context window', str(said.exception))

    def test_a_cloud_project_may_not_dial_a_private_address(self):
        with self.assertRaises(PlannerUnavailable):
            self._turn([_round('done')], {**SERVER, 'execution_mode': 'cloud'})

    def test_a_server_that_refuses_is_said_in_its_own_words(self):
        refused = vendor_tools.VendorRefused('endpoint', 'Your server rejected the key.', 401)
        with self.assertRaises(PlannerUnavailable) as said:
            self._turn([refused])
        self.assertEqual(str(said.exception), 'Your server rejected the key.')

    def test_a_turn_that_writes_nothing_is_asked_once_then_refused_never_empty(self):
        from llm_core import budget

        read = {'id': 'a', 'name': 'list_files', 'input': {}}
        result, seen, *_ = self._turn([_round('', [read]), _round(), _round('It runs.')])
        self.assertEqual(result.text, 'It runs.')
        self.assertEqual(seen[2]['messages'][-1]['content'][-1]['text'], budget.NUDGE_ANSWER)
        with self.assertRaises(PlannerUnavailable) as said:
            self._turn([_round('', [read]), _round(), _round()])
        self.assertIn('returned nothing', str(said.exception))


if __name__ == '__main__':
    unittest.main()
