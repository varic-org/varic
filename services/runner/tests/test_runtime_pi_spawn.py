"""The pi child as a real process: the prompt rides stdin whatever its size, a timeout kills
the whole process group, and a failed exit says so in pi's own words.

A stand-in `pi` script (VARIC_PI_BIN) answers in pi's JSON event shape; no network, no real
CLI. Run:
    cd services && python3 -m unittest runner.tests.test_runtime_pi_spawn -v
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import main  # noqa: E402

pi = main._rt_pi

FAKE_PI = f"""#!{sys.executable}
import json, os, subprocess, sys, time
mode = os.environ.get('FAKE_PI', 'answer')
with open(os.environ['FAKE_PI_ARGV'], 'w') as f:
    json.dump(sys.argv[1:], f)
if mode == 'silent':
    child = subprocess.Popen(['sleep', '60'])
    with open(os.environ['FAKE_PI_ARGV'] + '.pid', 'w') as f:
        f.write(str(child.pid))
    time.sleep(60)
if mode == 'crash':
    print('Error: models.json: provider endpoint has no models', flush=True)
    sys.exit(3)
if mode == 'leak':
    print('401 for key ' + os.environ['VARIC_ENDPOINT_KEY'] + ' and sk-' + 'x' * 24, flush=True)
    sys.exit(1)
prompt = sys.stdin.read()
out = lambda e: print(json.dumps(e, separators=(',', ':')))  # pi's compact lines
out({{'type': 'session'}})
out({{'type': 'message_update', 'delta': 'x'}})
out({{'type': 'tool_execution_update', 'partial': 'y'}})
if mode == 'mute':
    sys.exit(0)
text = f'{{len(prompt)}} chars, ends {{prompt[-6:]}}'
end = {{'role': 'assistant', 'content': [{{'type': 'text', 'text': text}}], 'stopReason': 'stop'}}
out({{'type': 'message_end', 'message': end}})
"""


class _FakePi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        binary = os.path.join(self.tmp.name, 'pi')
        with open(binary, 'w') as f:
            f.write(FAKE_PI)
        os.chmod(binary, 0o755)
        self.argv_file = os.path.join(self.tmp.name, 'argv.json')
        patch = mock.patch.dict(os.environ, {'VARIC_PI_BIN': binary})
        patch.start()
        self.addCleanup(patch.stop)

    def _run(self, mode='answer', env_extra=None, **kw):
        env = {'PATH': os.environ['PATH'], 'FAKE_PI': mode, 'FAKE_PI_ARGV': self.argv_file}
        env.update(env_extra or {})
        return pi.RUNTIME.run(model='endpoint/qwen3:8b', env=env, **kw)

    def _argv(self):
        with open(self.argv_file) as f:
            return json.load(f)


class StdinPromptTest(_FakePi):
    def test_a_prompt_past_the_linux_argv_cap_arrives_whole_on_stdin(self):
        prompt = 'a' * (210 * 1024) + 'THEEND'
        for stream in (True, False):
            res = self._run(prompt=prompt, stream=stream)
            self.assertEqual(res.status, 'ok', res.error_message)
            self.assertEqual(
                pi.RUNTIME.assistant_text(res.lines), f'{len(prompt)} chars, ends THEEND'
            )
            self.assertFalse(any('aaaa' in a for a in self._argv()), 'the prompt rode argv')

    def test_the_prompt_and_stdin_input_are_one_message(self):
        res = self._run(prompt='first', stdin_input='second')
        self.assertEqual(pi.RUNTIME.assistant_text(res.lines), '13 chars, ends second')

    def test_callers_that_ask_the_profile_send_the_prompt_on_stdin(self):
        self.assertTrue(pi.PROFILE.can('stdin-prompt'))

    def test_deltas_are_never_collected(self):
        res = self._run(prompt='p')
        self.assertFalse(any('_update"' in ln for ln in res.lines))


class FailureTest(_FakePi):
    def test_a_non_zero_exit_says_pi_exited_and_what_it_printed(self):
        res = self._run(prompt='p')
        self.assertEqual(res.status, 'ok')
        res = self._run('crash', prompt='p')
        self.assertEqual((res.status, res.error_kind), ('error', 'infra'))
        self.assertTrue(res.error_message.startswith('pi exited 3: '), res.error_message)
        self.assertIn('models.json', res.error_message)
        res = self._run('crash', prompt='p', stream=False)
        self.assertTrue(res.error_message.startswith('pi exited 3: '), res.error_message)

    def test_the_error_never_echoes_the_servers_key_or_a_key_shape(self):
        env = {'VARIC_ENDPOINT_KEY': 'own-server-key-123'}
        res = self._run('leak', prompt='p', env_extra=env)
        self.assertTrue(res.error_message.startswith('pi exited 1: '), res.error_message)
        self.assertNotIn('own-server-key-123', res.error_message)
        self.assertNotIn('sk-xxxx', res.error_message)

    def test_exit_0_with_no_answer_is_infra(self):
        res = self._run('mute', prompt='p')
        self.assertEqual((res.status, res.error_kind), ('error', 'infra'))
        self.assertIn('without an answer', res.error_message)

    def test_no_permission_to_act_means_no_tools(self):
        self._run(prompt='p', skip_permissions=False)
        self.assertIn('--no-tools', self._argv())


def _zombie(pid):
    try:
        with open(f'/proc/{pid}/stat') as f:
            return f.read().rsplit(')', 1)[1].split()[0] == 'Z'
    except OSError:  # no /proc (macOS): kill(pid, 0) already answers
        return False


class WallClockTest(_FakePi):
    def _assert_group_dead(self):
        with open(self.argv_file + '.pid') as f:
            grandchild = int(f.read())
        for _ in range(40):
            try:
                os.kill(grandchild, 0)
            except ProcessLookupError:
                return
            if _zombie(grandchild):  # dead; a container's PID 1 need not reap orphans
                return
            time.sleep(0.05)
        self.fail('the grandchild outlived the timeout')

    def test_a_silent_child_and_its_children_die_at_the_timeout(self):
        for stream in (True, False):
            started = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                self._run('silent', prompt='p', timeout=1.5, stream=stream)
            self.assertLess(time.monotonic() - started, 10)
            self._assert_group_dead()


class HelperTest(_FakePi):
    """pi's grep and find run rg and fd, found first in its agent dir's bin/. PI_OFFLINE stops
    it downloading them, so the copies staged beside the pinned pi are linked into the jail."""

    def test_the_rg_and_fd_beside_pi_are_in_the_jails_bin(self):
        for name in ('rg', 'fd'):
            with open(os.path.join(self.tmp.name, name), 'w') as f:
                f.write('#!/bin/sh\n')
        jail = os.path.join(self.tmp.name, 'jail')
        for _ in range(2):  # a second turn in the same jail finds them there
            got = self._run(prompt='p', env_extra={'PI_CODING_AGENT_DIR': jail})
            self.assertEqual(got.status, 'ok', got.error_message)
        for name in ('rg', 'fd'):
            self.assertEqual(os.path.realpath(os.path.join(jail, 'bin', name)),
                             os.path.realpath(os.path.join(self.tmp.name, name)))  # fmt: skip

    def test_no_helper_beside_pi_links_nothing(self):
        jail = os.path.join(self.tmp.name, 'jail')
        self._run(prompt='p', env_extra={'PI_CODING_AGENT_DIR': jail})
        self.assertFalse(os.path.exists(os.path.join(jail, 'bin')))


if __name__ == '__main__':
    unittest.main()
