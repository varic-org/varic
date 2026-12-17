"""A model CLI that stops making progress is ended, on every runtime, and says why.

Ways a ticket used to sit "In Progress" for good: the CLI printed nothing more (a vendor
that stopped answering), and a person who wanted it stopped had no way to say so. `runtime/supervise.py` is the one loop every adapter streams through.

The children here are shell scripts. No model CLI, no network.

Run: python3 -m unittest runner.tests.test_supervise
"""

import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from runner.runtime import claude as rc
from runner.runtime import codex as rx
from runner.runtime import pi as rp
from runner.runtime import supervise

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures')
ENV = {'PATH': '/usr/bin:/bin'}


def _script(body: str, name: str = 'cli') -> str:
    d = tempfile.mkdtemp(prefix='fake-cli-')
    path = os.path.join(d, name)
    with open(path, 'w') as f:
        f.write('#!/bin/sh\n' + body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path


def _alive(pid: int) -> bool:
    """Still running. A zombie is not: where nothing reaps orphans (the CI box, whose PID 1 is
    the test gate itself) an ended grandchild stays one and still answers `kill -0`."""
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        with open(f'/proc/{pid}/stat') as f:
            return f.read().rsplit(')', 1)[1].split()[0] != 'Z'
    except (OSError, IndexError):
        return True  # no /proc (macOS)


def _gone(pid: int, within: float = 5.0) -> bool:
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return False


class NoProgressTest(unittest.TestCase):
    """No line for the whole window: the run is stopped and the reason names the window."""

    def setUp(self):
        patcher = mock.patch.dict(os.environ, {'VARIC_NO_PROGRESS_S': '1'})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _assert_stalls(self, run):
        started = time.monotonic()
        with self.assertRaises(supervise.RunInterrupted) as caught:
            run()
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(caught.exception.kind, 'timeout')
        self.assertIn('No progress for 1 second', caught.exception.message)
        return caught.exception

    def test_claude_that_prints_then_goes_silent_is_stopped(self):
        binary = _script('echo \'{"type":"system"}\'\nsleep 120\n', 'claude')
        exc = self._assert_stalls(
            lambda: rc.ClaudeRuntime(binary=binary).run(prompt='p', model='m', env=ENV)
        )
        self.assertEqual(exc.lines, ['{"type":"system"}\n'])

    def test_codex_that_prints_then_goes_silent_is_stopped(self):
        binary = _script('echo \'{"type":"turn.started"}\'\nsleep 120\n', 'codex')
        self._assert_stalls(
            lambda: rx.CodexRuntime(binary=binary).run(prompt='p', model='m', env=ENV)
        )

    def test_pi_on_gemini_that_prints_then_goes_silent_is_stopped(self):
        binary = _script('echo \'{"type":"agent_start"}\'\nsleep 120\n', 'pi')
        self._assert_stalls(
            lambda: rp.PiRuntime(binary=binary, profile=rp.HOSTED_PROFILE).run(
                prompt='p', model='gemini-4-hydrogen', env=ENV
            )
        )

    def test_a_child_that_keeps_printing_is_left_alone(self):
        binary = _script('for i in 1 2 3 4 5 6; do echo "{}"; sleep 0.4; done\n', 'claude')
        res = rc.ClaudeRuntime(binary=binary).run(prompt='p', model='m', env=ENV)
        self.assertEqual(len(res.lines), 6)

    def test_zero_turns_the_watchdog_off(self):
        with mock.patch.dict(os.environ, {'VARIC_NO_PROGRESS_S': '0'}):
            binary = _script('echo "{}"\nsleep 2\necho "{}"\n', 'claude')
            res = rc.ClaudeRuntime(binary=binary).run(prompt='p', model='m', env=ENV)
        self.assertEqual(len(res.lines), 2)

    def test_the_default_window_is_fifteen_minutes_and_a_bad_value_falls_back_to_it(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('VARIC_NO_PROGRESS_S', None)
            self.assertEqual(supervise.no_progress_seconds(), 900)
        with mock.patch.dict(os.environ, {'VARIC_NO_PROGRESS_S': 'soon'}):
            self.assertEqual(supervise.no_progress_seconds(), 900)


class StopTest(unittest.TestCase):
    """A stop asked for while the CLI runs kills the CLI and everything it started."""

    def test_stop_kills_the_whole_tree_and_reports_stopped(self):
        pidfile = os.path.join(tempfile.mkdtemp(prefix='stop-'), 'pids')
        binary = _script(
            f'sleep 300 &\necho "$! $$" > {pidfile}\necho \'{{"type":"system"}}\'\nwait\n', 'claude'
        )
        asked = threading.Event()
        caught = []

        def run():
            with supervise.scope(asked):
                try:
                    rc.ClaudeRuntime(binary=binary).run(prompt='p', model='m', env=ENV)
                except supervise.RunInterrupted as exc:
                    caught.append(exc)

        worker = threading.Thread(target=run)
        worker.start()
        deadline = time.monotonic() + 10
        while not os.path.exists(pidfile) and time.monotonic() < deadline:
            time.sleep(0.05)
        time.sleep(0.2)
        with open(pidfile) as f:
            grandchild, child = (int(p) for p in f.read().split())
        self.assertTrue(_alive(grandchild))
        asked.set()
        worker.join(timeout=15)
        self.assertFalse(worker.is_alive(), 'the run did not end after the stop')
        self.assertEqual([e.kind for e in caught], ['stopped'])
        self.assertEqual(caught[0].message, 'Stopped by you.')
        self.assertTrue(_gone(child), 'the CLI survived the stop')
        self.assertTrue(_gone(grandchild), 'a process the CLI started survived the stop')

    def test_a_stop_already_asked_never_starts_the_cli(self):
        marker = os.path.join(tempfile.mkdtemp(prefix='stop-'), 'ran')
        binary = _script(f'touch {marker}\n', 'claude')
        asked = threading.Event()
        asked.set()
        with supervise.scope(asked), self.assertRaises(supervise.RunInterrupted) as caught:
            rc.ClaudeRuntime(binary=binary).run(prompt='p', model='m', env=ENV)
        self.assertEqual(caught.exception.kind, 'stopped')
        self.assertFalse(os.path.exists(marker))

    def test_the_scope_ends_with_its_block(self):
        asked = threading.Event()
        asked.set()
        with supervise.scope(asked):
            self.assertTrue(supervise.stop_requested())
        self.assertFalse(supervise.stop_requested())
        supervise.check()  # no scope: nothing to raise


def _fixture(name: str) -> list:
    with open(os.path.join(FIXTURES, name)) as f:
        return f.readlines()


class CodexQuotaTest(unittest.TestCase):
    """codex 0.144 on OpenAI's 429 `insufficient_quota` (recorded against a local server):
    it gives up inside a second and keeps only the status, not OpenAI's sentence."""

    def test_the_recorded_run_fails_and_names_the_two_things_a_429_can_mean(self):
        lines = _fixture('codex_quota_429.jsonl')
        kind, said = rx.classify_stream_failure(lines)
        self.assertEqual(kind, 'infra')
        self.assertIn('OpenAI answered 429', said)
        self.assertIn('no quota left', said)
        self.assertIn('exceeded retry limit, last status: 429 Too Many Requests', said)


class ClaudeRateLimitTest(unittest.TestCase):
    """claude on Anthropic's 429 (recorded against a local server): ten retries that it
    announces as it goes, about three minutes, then an error result."""

    def test_the_recorded_run_ends_by_itself_and_is_an_infra_failure(self):
        lines = _fixture('claude_rate_limit_429.jsonl')
        self.assertTrue(any('"subtype":"api_retry"' in ln for ln in lines))
        kind, said = rc.classify_stream_failure(lines)
        self.assertEqual(kind, 'infra')
        self.assertIn('429', said)


class SpawnContractTest(unittest.TestCase):
    """What the adapters' own suites pin about the stream loop still holds."""

    def test_a_deadline_only_kills_where_the_adapter_asked_for_one(self):
        binary = _script('sleep 2\necho "{}"\n', 'claude')
        res = rc.ClaudeRuntime(binary=binary).run(prompt='p', model='m', env=ENV, timeout=1)
        self.assertEqual(res.lines, ['{}\n'])  # claude: the timeout is the reap's, as before

    def test_claude_and_codex_stay_in_the_runners_process_group(self):
        """They always did. A supervisor that kills the runner's GROUP takes its CLI with
        it, and a session of its own would take the CLI out of that group."""
        for runtime, name in ((rc.ClaudeRuntime, 'claude'), (rx.CodexRuntime, 'codex')):
            out = os.path.join(tempfile.mkdtemp(prefix='pgid-'), 'pgid')
            binary = _script(f'ps -o pgid= -p $$ > {out}\necho "{{}}"\n', name)
            runtime(binary=binary).run(prompt='p', model='m', env=ENV)
            with open(out) as f:
                self.assertEqual(int(f.read()), os.getpgid(0), name)

    def test_pi_keeps_a_group_of_its_own(self):
        out = os.path.join(tempfile.mkdtemp(prefix='pgid-'), 'pgid')
        binary = _script(f'ps -o pgid= -p $$ > {out}\necho "{{}}"\n', 'pi')
        rp.PiRuntime(binary=binary).run(prompt='p', model='gemini-4-hydrogen', env=ENV)
        with open(out) as f:
            self.assertNotEqual(int(f.read()), os.getpgid(0))

    def test_spawn_failure_is_still_an_oserror(self):
        with self.assertRaises(OSError):
            supervise.stream(['/nonexistent/cli'], env=ENV)

    def test_capture_mode_is_untouched(self):
        binary = _script('echo out\n', 'claude')
        with mock.patch.object(supervise, 'stream', side_effect=AssertionError('streamed')):
            res = rc.ClaudeRuntime(binary=binary).run(
                prompt='p', model='m', env=ENV, stream=False, output=None
            )
        self.assertEqual(res.lines, ['out\n'])
        self.assertIsInstance(res.exit_code, int)
        self.assertEqual(subprocess.run([binary], capture_output=True).returncode, 0)


if __name__ == '__main__':
    unittest.main()
