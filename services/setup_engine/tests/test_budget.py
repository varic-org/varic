"""Bounded, and honest when it stops (R439 §3-§5): a step fails at most three times the same way,
the whole message has a working-time budget, a failure is read into one plain line, and a
started Docker is waited for rather than handed to the person.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_budget -v
"""

from __future__ import annotations

import shutil
import tempfile
import unittest

from setup_core.tests.test_diagnose import DAEMON_DOWN, DOCKER_DF, OVERLAY_IO
from setup_engine.budget import TRIES_PER_STEP, Budget
from setup_engine.home_harness import isolate_home
from setup_engine.local import LocalMachine
from setup_engine.shell import SetupShell
from setup_engine.tests.test_conversation import _Harness


class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def probe_with(answers):
    def probe(argv):
        for head, out in answers.items():
            if ' '.join(argv).startswith(head):
                return out() if callable(out) else out
        return ''

    return probe


UP = ['docker', 'compose', 'up', '--build']


class AttemptsTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_a_failure_is_read_into_one_line_for_the_agent_and_the_row(self):
        b = Budget()
        text, row = b.after(UP, 1, OVERLAY_IO, probe_with({'docker system df': DOCKER_DF}))
        self.assertIn("DIAGNOSIS: Out of disk space: Docker's disk is full -- 58.0 GB used", text)
        self.assertEqual(row['diagnosis']['cls'], 'disk_full')
        self.assertFalse(b.over())

    def test_the_third_same_failure_spends_the_step_and_stops_the_run(self):
        b = Budget()
        probe = probe_with({'docker system df': DOCKER_DF})
        for _ in range(2):
            b.after(UP, 1, OVERLAY_IO, probe)
        self.assertEqual(b.before(['docker-compose', 'up']), '')
        text, _ = b.after(['docker', 'compose', 'up', '-d'], 1, OVERLAY_IO, probe)
        self.assertIn('varic will not run this again: 3 attempts failed the same way', text)
        self.assertTrue(b.over())
        self.assertIn('varic will not run this again', b.before(UP))
        report = b.report()
        self.assertEqual(
            report['why'], 'Setup stopped: one step failed 3 times the same way in this message.'
        )
        self.assertIn("Docker's disk is full", report['failed'])
        self.assertEqual(len(report['tried']), 3)
        self.assertTrue(all(t.startswith('`docker compose up') for t in report['tried']))
        self.assertIn('docker system prune', report['you_do'])
        self.assertEqual((report['step'], report['tries']), ('docker compose up', 3))
        self.assertGreaterEqual(report['minutes'], 1)

    def test_a_different_cause_is_progress_not_a_repeat(self):
        b = Budget()
        probe = probe_with({'docker system df': DOCKER_DF})
        b.after(UP, 1, OVERLAY_IO, probe)
        b.after(UP, 1, OVERLAY_IO, probe)
        b.after(UP, 1, DAEMON_DOWN, probe)
        self.assertFalse(b.over())

    def test_a_second_port_taken_after_the_first_was_freed_is_progress(self):
        # The real run: a name clash, then 27017, then 6379 -- three causes, each fixed in
        # turn, and the run was stopped as if one thing had failed three times.
        b = Budget()
        clash = 'Error response from daemon: Conflict. The container name "/{}" is already in use\n'
        port = 'Bind for 0.0.0.0:{} failed: port is already allocated\n'
        for out in (clash.format('zz-search'), clash.format('zz-vectors')):
            b.after(UP, 1, out, probe_with({}))
        for n in (27017, 6379, 5432, 5555):
            b.after(UP, 1, port.format(n), probe_with({}))
        self.assertFalse(b.over())
        self.assertEqual(b.before(UP), '')

    def test_the_same_port_three_times_is_a_repeat(self):
        b = Budget()
        out = 'Bind for 0.0.0.0:6379 failed: port is already allocated\n'
        for _ in range(3):
            b.after(UP, 1, out, probe_with({}))
        self.assertTrue(b.over())
        self.assertIn('3 times the same way', b.report()['why'])

    def test_every_step_still_has_a_limit_however_it_fails(self):
        b = Budget()
        port = 'Bind for 0.0.0.0:{} failed: port is already allocated\n'
        b.after(['npm', 'ci'], 1, 'zz boom\n', probe_with({}))
        for n in range(TRIES_PER_STEP - 1):
            b.after(UP, 1, port.format(4000 + n), probe_with({}))
        self.assertFalse(b.over())
        text, _ = b.after(UP, 1, port.format(4999), probe_with({}))
        self.assertIn(f'it failed {TRIES_PER_STEP} times in this message', text)
        self.assertTrue(b.over())
        self.assertIn('varic will not run this again', b.before(UP))
        report = b.report()
        self.assertEqual(
            report['why'], f'Setup stopped: one step failed {TRIES_PER_STEP} times in this message.'
        )
        # The tries of the step it stopped on, not every failure of the message.
        self.assertEqual((report['step'], report['tries']), ('docker compose up', TRIES_PER_STEP))
        self.assertEqual(len(report['tried']), TRIES_PER_STEP + 1)

    def test_a_flags_value_is_not_a_different_step(self):
        b, ran = Budget(), 0
        for i in range(40):
            flag = ['-f', f'zz{i}.yml'] if i % 2 else ['--profile', f'p{i}']
            argv = ['docker', 'compose', *flag, 'up']
            if b.before(argv):
                break
            b.after(argv, 1, f'zz error {chr(97 + i % 26)}{chr(97 + i * 7 % 26)}\n', probe_with({}))
            ran += 1
        self.assertEqual(ran, TRIES_PER_STEP)
        self.assertEqual(b.stopped, 'tries')

    def test_one_image_or_container_failing_is_not_every_one_failing(self):
        b = Budget()
        for argv in (
            ['docker', 'run', '--rm', '-e', 'ZZ=1', 'zz-image-a'],
            ['docker', 'run', '--name', 'zz', 'zz-image-b'],
            ['docker', 'exec', 'zz-web-1', 'ls'],
            ['docker', 'exec', 'zz-db-1', 'ls'],
            ['docker', 'start', 'zz-web-1'],
            ['docker', 'start', 'zz-db-1'],
            ['docker', 'compose', 'exec', 'web', 'ls'],
            ['docker', 'compose', 'exec', 'db', 'ls'],
        ):
            b.after(argv, 1, 'zz boom\n', probe_with({}))
        self.assertFalse(b.over())
        for _ in range(2):
            b.after(
                ['docker', 'run', '--rm', '-e', 'ZZ=2', 'zz-image-a'],
                1,
                'zz boom\n',
                probe_with({}),
            )
        self.assertTrue(b.over())
        self.assertEqual(b.report()['step'], 'docker run zz-image-a')

    def test_probing_its_own_server_is_not_an_attempt(self):
        b = Budget()
        for _ in range(5):
            b.after(['curl', '-s', 'http://localhost:3000/'], 7, '', probe_with({}))
        self.assertFalse(b.over())
        self.assertIsNone(b.report())


class TimeTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_waiting_on_the_person_does_not_count_and_working_time_runs_out(self):
        clock = _Clock()
        b = Budget(run_s=60, clock=clock)
        clock.t = 40
        b.hold()
        clock.t = 400  # an ask held open: the person's time
        b.resume()
        self.assertFalse(b.over())
        clock.t = 421
        self.assertTrue(b.over())
        self.assertIn('1-minute budget', b.nudge())
        self.assertEqual(b.report()['why'], "Setup stopped at this message's 1-minute budget.")

    def test_the_time_a_command_itself_takes_is_not_working_time(self):
        clock = _Clock()
        b = Budget(run_s=60, clock=clock)
        clock.t = 500  # a build that took 480 of them
        b.ran(['docker', 'compose', 'build'], 480)
        self.assertFalse(b.over())
        clock.t = 545
        self.assertTrue(b.over())

    def test_choosing_to_wait_is_working_time(self):
        clock = _Clock()
        b = Budget(run_s=60, clock=clock)
        clock.t = 120
        b.ran(['sleep', '120'], 120)
        self.assertTrue(b.over())

    def test_what_commands_give_back_is_finite_so_a_message_still_ends(self):
        clock = _Clock()
        b = Budget(run_s=60, clock=clock)
        for _ in range(10):
            b.ran(['docker', 'compose', 'up', '-d'], 600)
        clock.t = 60 + 40 * 60 - 1
        self.assertFalse(b.over())
        clock.t += 2
        self.assertTrue(b.over())

    def test_a_port_or_a_name_something_else_holds_gives_its_call_back_ten_times(self):
        b = Budget()
        self.assertTrue(b.credit({'cls': 'port_in_use', 'key': 'port_in_use:6379'}))
        self.assertTrue(b.credit({'cls': 'container_name_taken'}))
        # The project's own failures give nothing back.
        self.assertFalse(b.credit({'cls': 'disk_full'}))
        self.assertFalse(b.credit(None))
        given = [b.credit({'cls': 'port_in_use'}) for _ in range(12)]
        self.assertEqual(given.count(True), 8)


class WaitsTest(unittest.TestCase):
    def test_a_pause_a_poll_and_a_read_of_a_log_are_waits_and_work_is_not(self):
        from setup_engine.shell_checks import waits

        for argv in (
            ['sleep', '60'],
            ['curl', '-s', 'http://localhost:8000/'],
            ['docker', 'compose', 'logs', 'web', '--tail', '50'],
            ['docker', 'compose', 'ps'],
            ['docker', 'logs', 'zz-web-1'],
        ):
            with self.subTest(argv=argv):
                self.assertTrue(waits(argv))
        for argv in (
            ['docker', 'compose', 'up', '-d'],
            ['docker', 'compose', 'exec', '-T', 'web', 'python', 'manage.py', 'migrate'],
            ['npm', 'ci'],
            ['ls'],
        ):
            with self.subTest(argv=argv):
                self.assertFalse(waits(argv))


class StopNamesWhatStillFailsTest(unittest.TestCase):
    """A stop names what was still failing, never what setup had already put right."""

    def setUp(self):
        isolate_home(self)

    def _out_of_time(self, b, clock):
        clock.t = 10_000
        self.assertTrue(b.over())
        return b.report()

    def test_a_failure_since_put_right_is_not_in_the_stop(self):
        clock = _Clock()
        b = Budget(run_s=60, clock=clock)
        up = ['docker', 'compose', 'up', '-d']
        b.after(up, 1, 'Bind for 0.0.0.0:6379 failed: port is already allocated', probe_with({}))
        b.after(up, 0, '', probe_with({}))
        report = self._out_of_time(b, clock)
        self.assertEqual(report['tried'], [])
        self.assertIn('nothing was failing', report['failed'])
        self.assertEqual(report['you_do'], 'Send a message to carry on from here.')

    def test_what_was_still_failing_is(self):
        clock = _Clock()
        b = Budget(run_s=60, clock=clock)
        b.after(['docker', 'compose', 'up', '-d'], 1, 'boom', probe_with({}))
        b.after(['docker', 'compose', 'up', '-d'], 0, '', probe_with({}))
        b.after(['npm', 'run', 'build'], 1, 'Module not found', probe_with({}))
        report = self._out_of_time(b, clock)
        self.assertEqual(len(report['tried']), 1)
        self.assertIn('npm run build', report['failed'])

    def test_asking_what_is_installed_is_not_a_failed_step(self):
        clock = _Clock()
        b = Budget(run_s=60, clock=clock)
        b.after(['python3.11', '--version'], 71, 'No such file or directory', probe_with({}))
        self.assertEqual(self._out_of_time(b, clock)['tried'], [])


class OwnProjectTest(unittest.TestCase):
    """Naming this run's own compose project is not aiming at another one."""

    def test_the_runs_own_project_name_is_dropped_and_any_other_is_kept(self):
        from setup_core.classify import steered
        from setup_engine.shell_checks import own_project

        mine = 'varic-zz-app-7'
        for typed in (
            ['docker', 'compose', '-p', mine, 'up', '-d'],
            ['docker', 'compose', '--project-name', mine, 'up', '-d'],
            ['docker', 'compose', f'--project-name={mine}', 'up', '-d'],
        ):
            with self.subTest(typed=typed):
                plain = own_project(typed, mine)
                self.assertEqual(plain, ['docker', 'compose', 'up', '-d'])
                self.assertEqual(steered(plain), [])
        for typed in (
            ['docker', 'compose', '-p', 'zz-someone-elses', 'up', '-d'],
            ['docker', 'compose', '-p', mine + '-2', 'down'],
            ['docker', '-H', 'tcp://zz-other:2375', 'compose', '-p', mine, 'ps'],
            ['env', 'COMPOSE_PROJECT_NAME=zz-other', 'docker', 'compose', 'up'],
        ):
            with self.subTest(typed=typed):
                self.assertTrue(steered(own_project(typed, mine)))
        # No name of its own: nothing is dropped.
        self.assertEqual(
            own_project(['docker', 'compose', '-p', 'x', 'up'], ''),
            ['docker', 'compose', '-p', 'x', 'up'],
        )


class DockerWaitTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_starting_docker_waits_for_the_daemon(self):
        clock = _Clock()
        answers = iter(['', '', 'Client:\nServer:\n Server Version: 27.3.1\n'])
        b = Budget(clock=clock, sleep=clock.sleep)
        text, _ = b.after(
            ['open', '-a', 'Docker'], 0, '', probe_with({'docker info': lambda: next(answers)})
        )
        self.assertIn('Docker is up (docker info answered after 6s)', text)

    def test_a_daemon_that_never_answers_is_said(self):
        clock = _Clock()
        b = Budget(clock=clock, sleep=clock.sleep, docker_wait_s=9)
        text, _ = b.after(['open', '-a', 'Docker'], 0, '', probe_with({}))
        self.assertIn('did not answer `docker info` within 9s', text)


class _Scripted(LocalMachine):
    def __init__(self, root, outputs):
        super().__init__(root)
        self.outputs = outputs

    def run(self, argv, *, cwd, timeout_s):
        if argv[:2] == ['docker', 'compose']:
            return {'exit_code': 1, 'output': OVERLAY_IO, 'duration_s': 1.0}
        return {'exit_code': 0, 'output': self.outputs.get(' '.join(argv), ''), 'duration_s': 0}


class ShellHookTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_the_shell_says_the_cause_refuses_a_fourth_try_and_withdraws(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        events: list = []
        shell = SetupShell(
            machine=_Scripted(root, {'docker system df': DOCKER_DF}),
            consent=lambda *a: True,
            on_event=events.append,
        )
        shell.budget = Budget()
        replies = [shell.call('run', {'argv': UP}) for _ in range(3)]
        self.assertIn('DIAGNOSIS: Out of disk space', replies[0][0])
        self.assertIn('varic will not run this again', replies[2][0])
        text, is_error = shell.call('run', {'argv': ['npm', 'ci']})
        self.assertTrue(is_error)
        self.assertIn('Varic stopped you: one step failed 3 times the same way', text)
        finished = [e for e in events if e['event'] == 'step_finished']
        self.assertEqual(finished[0]['diagnosis']['cls'], 'disk_full')


class StopReportTest(_Harness, unittest.TestCase):
    """The owner's run: Docker's disk full, three tries, then "running" over half an app. Now it
    stops, says what failed, what it tried and the one thing to do, and leaves nothing open."""

    def test_a_spent_step_ends_the_message_with_varics_stop_report(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                for _ in range(4):
                    s.shell.call('run', {'argv': UP})
                return 'The frontend is up; the backend would not start.'
            return 'still nothing'

        conv = self._conv(
            script,
            approved=['docker compose up'],
            machine=lambda ws: _Scripted(ws, {'docker system df': DOCKER_DF}),
        )
        self._start(conv)
        out = self._wait('done')['outcome']
        self.assertFalse(out['verified'])
        report = out['stop_report']
        self.assertEqual(len(report['tried']), 3)
        self.assertIn('docker system prune', report['you_do'])
        self.assertIn('one step failed 3 times', out['blocked_by'])
        self.assertIn('Varic stopped you', self.sessions[0].prompts[1])
        self.assertEqual(conv.inbox.pending(), [])


if __name__ == '__main__':
    unittest.main()
