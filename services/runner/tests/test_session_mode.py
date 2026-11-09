"""A runner session: which lanes it serves and when it stops on its own.

A box spawns one runner per unit of work and needs it to exit once that work is done;
a plain `start` must keep running forever exactly as before. The server is faked at
`requests.get`, the clock is simulated, and the cells themselves are stubbed.

    cd services && python3 -m unittest runner.tests.test_session_mode
"""

import os
import sys
import unittest
import uuid
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner import main, session_mode  # noqa: E402


class _Stop(Exception):
    pass


class _Clock:
    def __init__(self, limit):
        self.now = 1000.0
        self.limit = limit

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.now += s
        if self.now - 1000.0 > self.limit:
            raise _Stop


def _resp(status, body=None):
    r = mock.MagicMock(status_code=status)
    r.json.return_value = body or {}
    return r


class SessionCase(unittest.TestCase):
    def setUp(self):
        self.token = f'test-{uuid.uuid4().hex}'
        lock = f'/tmp/varic-runner-{self.token[:16]}.lock'
        self.addCleanup(lambda: os.path.exists(lock) and os.remove(lock))
        self.clock = _Clock(limit=100_000)
        self.calls = []
        self.jobs = []
        self.scans = []
        self.ran = []
        for target, new in (
            ('runner.runtime.claude.shutil.which', mock.MagicMock(return_value='/bin/claude')),
            ('runner.session_mode.time', self.clock),
            ('runner.main.PER_PROJECT_REPO', '0'),
            ('runner.main.LOCAL_REPO', ''),
            ('runner.main.RUN_DB', '0'),
            ('runner.main._AUDITOR_PERSONA', 'auditor'),
            ('runner.main._run_cell', lambda data, *a: self.ran.append(('job', data))),
            ('runner.scan._run_scan_cell', lambda data, *a: self.ran.append(('scan', data))),
            ('requests.get', self._get),
        ):
            p = mock.patch(target, new)
            p.start()
            self.addCleanup(p.stop)

    def _get(self, url, **_):
        self.calls.append(url)
        if url.endswith(main.NEXT_JOB_PATH):
            return self.jobs.pop(0) if self.jobs else _resp(204)
        if url.endswith('/next-scan/'):
            return self.scans.pop(0) if self.scans else _resp(204)
        return _resp(204)

    def run_session(self, **kw):
        return session_mode.run_session(self.token, 'http://srv', **kw)

    def polled(self, suffix):
        return [u for u in self.calls if u.endswith(suffix)]


class IdleExitTest(SessionCase):
    def test_no_work_exits_after_the_idle_window(self):
        code = self.run_session(idle_exit_s=60)
        self.assertEqual(code, 0)
        self.assertGreaterEqual(self.clock.now - 1000.0, 60)
        self.assertLess(self.clock.now - 1000.0, 120)
        self.assertEqual(self.ran, [])

    def test_a_queued_ticket_runs_then_the_session_exits(self):
        self.jobs = [_resp(200, {'job_id': 7})]
        code = self.run_session(idle_exit_s=30, lanes=frozenset({'tickets'}))
        self.assertEqual(code, 0)
        self.assertEqual(self.ran, [('job', {'job_id': 7})])
        self.assertGreater(len(self.polled(main.NEXT_JOB_PATH)), 1)

    def test_a_pending_scan_is_claimed_on_the_scan_lane(self):
        self.scans = [_resp(200, {'scan_id': 'S1'})]
        code = self.run_session(idle_exit_s=30, lanes=frozenset({'scan'}))
        self.assertEqual(code, 0)
        self.assertEqual(self.ran, [('scan', {'scan_id': 'S1'})])
        self.assertEqual(self.polled(main.NEXT_JOB_PATH), [])
        self.assertEqual(self.polled('/next-merge-op/'), [])

    def test_a_401_stops_the_session_with_the_token_message(self):
        self.jobs = [_resp(401)]
        with mock.patch('builtins.print') as out:
            code = self.run_session()
        self.assertEqual(code, session_mode.TOKEN_REFUSED)
        self.assertEqual(code, 3)
        self.assertIn(mock.call('Invalid token. Check VARIC_RUNNER_TOKEN.'), out.call_args_list)


class DefaultStartTest(SessionCase):
    def test_plain_start_serves_every_lane_and_never_exits_on_its_own(self):
        self.clock.limit = 10_000
        with self.assertRaises(_Stop):
            main.start(self.token, 'http://srv')
        self.assertTrue(self.polled(main.NEXT_JOB_PATH))
        self.assertTrue(self.polled('/next-scan/'))
        self.assertTrue(self.polled('/next-merge-op/'))


class BootTest(SessionCase):
    """A runner needs the CLI of the runtimes it runs, never claude by name."""

    def _with_only(self, *available):
        for rid in main._runtime_seam.registered_runtimes():
            rt = main._runtime_seam.get_runtime(rid)
            p = mock.patch.object(rt, 'available', return_value=rid in available)
            p.start()
            self.addCleanup(p.stop)

    def test_a_machine_with_only_pi_boots(self):
        self._with_only('endpoint')
        self.assertEqual(self.run_session(idle_exit_s=30), 0)

    def test_a_machine_with_no_model_cli_at_all_refuses_to_boot(self):
        self._with_only()
        with mock.patch('builtins.print'), self.assertRaises(SystemExit) as done:
            self.run_session(idle_exit_s=30)
        self.assertEqual(done.exception.code, 1)


class CliTest(unittest.TestCase):
    def _cli(self, argv, env=None):
        with (
            mock.patch.object(sys, 'argv', ['varic-runner', *argv]),
            mock.patch.dict(os.environ, {'VARIC_RUNNER_TOKEN': 'tok', **(env or {})}),
            mock.patch('runner.session_mode.run_session', return_value=0) as run,
            self.assertRaises(SystemExit) as done,
        ):
            main.cli()
        return run, done.exception.code

    def test_session_flags_reach_the_session(self):
        run, code = self._cli(['session', '--lanes', 'tickets', '--exit-when-idle', '45'])
        self.assertEqual(code, 0)
        run.assert_called_once_with('tok', 'http://localhost:8000', 1, frozenset({'tickets'}), 45)

    def test_session_reads_lanes_and_idle_window_from_the_environment(self):
        run, _ = self._cli(
            ['session'], {'VARIC_SESSION_LANES': 'scan', 'VARIC_EXIT_WHEN_IDLE': '20'}
        )
        run.assert_called_once_with('tok', 'http://localhost:8000', 1, frozenset({'scan'}), 20)

    def test_unknown_lane_is_refused(self):
        with (
            mock.patch.object(sys, 'argv', ['varic-runner', 'session', '--lanes', 'nope']),
            mock.patch('sys.stderr'),
            self.assertRaises(SystemExit) as done,
        ):
            main.cli()
        self.assertEqual(done.exception.code, 2)


if __name__ == '__main__':
    unittest.main()


class LocalFolderTest(SessionCase):
    """Local mode starts only on a folder whose `.git` is a directory holding a repository.
    The backend refuses the others when the project is created
    (`devtools/local_box.py::folder_problem`); this is the runner agreeing with it."""

    def setUp(self):
        super().setUp()
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.addCleanup(os.chdir, os.getcwd())
        self.addCleanup(setattr, main, 'REPO_ROOT', main.REPO_ROOT)

    def folder(self, name, git=None):
        path = os.path.join(self.root, name)
        os.makedirs(path)
        if git == 'file':  # a linked worktree or a submodule
            with open(os.path.join(path, '.git'), 'w') as f:
                f.write('gitdir: /elsewhere/.git/worktrees/x\n')
        elif git in ('empty', 'repo'):
            os.makedirs(os.path.join(path, '.git'))
        if git == 'repo':
            with open(os.path.join(path, '.git', 'HEAD'), 'w') as f:
                f.write('ref: refs/heads/main\n')
        return path

    def boot(self, path):
        with mock.patch('runner.main.LOCAL_REPO', path), mock.patch('builtins.print') as out:
            try:
                code = self.run_session(idle_exit_s=1)
            except SystemExit as stop:
                code = f'exit {stop.code}'
        return code, ' '.join(str(c.args[0]) for c in out.call_args_list if c.args)

    def test_a_linked_worktree_an_empty_git_folder_and_a_plain_folder_are_refused(self):
        for git in ('file', 'empty', None):
            with self.subTest(git=git):
                code, said = self.boot(self.folder(f'f-{git}', git))
                self.assertEqual(code, 'exit 1')
                self.assertIn('VARIC_LOCAL_REPO is not a git repo', said)
                self.assertEqual(self.calls, [])

    def test_a_repository_is_served_in_place(self):
        path = self.folder('repo', 'repo')
        code, said = self.boot(path)
        self.assertEqual(code, 0)
        self.assertIn(f'Operating in local repo (no clone, no fetch): {path}', said)
