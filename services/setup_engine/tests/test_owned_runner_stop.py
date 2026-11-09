"""Stop ends setup's own loop on the user's server, not only the conversation's wait on it.

The conversation stops waiting the moment Stop is pressed (`until_cancelled`); the loop it
let go used to carry on -- more rounds, more reads -- and a silent server held it for the
round's whole 600 s timeout. Here a real server that accepts and never answers holds a real
round, and Stop ends the loop within a second.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_owned_runner_stop -v
"""

from __future__ import annotations

import os
import socket
import tempfile
import threading
import time
import unittest
from unittest import mock

from llm_core.providers import vendor_tools
from llm_core.providers.base import RoundResult
from setup_engine.owned_runner import OwnedRunner


class _Shell:
    def tools(self):
        return []

    def call(self, name, args):
        raise AssertionError('no command may run after Stop')


class _Silent:
    """Accepts every connection and never says a word."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(8)
        self.held = []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            self.held.append(conn)

    @property
    def url(self):
        return f'http://127.0.0.1:{self.sock.getsockname()[1]}/v1'

    def close(self):
        for conn in self.held:
            conn.close()
        self.sock.close()


def _turn(runner, root):
    return runner.run_turn(
        'Set up the project.', 'SYSTEM', 'endpoint/zz-qwen', root, 60, 'no more', sources=_Shell()
    )


class StopEndsTheLoopTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        with open(os.path.join(self.root, 'README.md'), 'w') as f:
            f.write('hello')

    def test_stop_on_a_silent_server_ends_the_loop_within_a_second(self):
        server = _Silent()
        self.addCleanup(server.close)
        cancel = threading.Event()
        endpoint = {'base_url': server.url, 'token': 'zz', 'execution_mode': 'local'}
        runner = OwnedRunner({**endpoint, 'wire': 'chat-completions'}, cancel=cancel)
        pressed = []

        def stop_once_the_round_is_out():
            while not server.held:
                time.sleep(0.02)
            time.sleep(0.2)
            pressed.append(time.monotonic())
            cancel.set()

        threading.Thread(target=stop_once_the_round_is_out, daemon=True).start()
        result = _turn(runner, self.root)
        self.assertLess(time.monotonic() - pressed[0], 1.0)
        self.assertEqual(result.text, '')
        time.sleep(0.3)
        self.assertEqual(len(server.held), 1, 'the loop dialled again after Stop')

    def test_stop_after_a_round_runs_no_read_and_no_further_round(self):
        cancel = threading.Event()
        rounds, reads = [], []

        def tool_round(*args, **kwargs):
            rounds.append(1)
            read = {'id': 'a', 'name': 'read_file', 'input': {'path': 'README.md'}}
            return RoundResult('Reading.', [read], 'tool_use', 'm')

        server = {'base_url': 'http://127.0.0.1:9/v1', 'token': 'zz', 'execution_mode': 'local'}
        with (
            mock.patch.object(vendor_tools, 'tool_round', side_effect=tool_round),
            mock.patch('setup_engine.owned_runner._read', side_effect=lambda *a: reads.append(a)),
        ):
            result = OwnedRunner(server, cancel).run_turn(
                'Set up.',
                'SYSTEM',
                'endpoint/zz-qwen',
                self.root,
                60,
                'no more',
                None,
                lambda *said: cancel.set(),  # Stop pressed as the round's answer arrives
                sources=_Shell(),
            )
        self.assertEqual((len(rounds), reads), (1, []))
        self.assertEqual(result.text, 'Reading.')


if __name__ == '__main__':
    unittest.main()
