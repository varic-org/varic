"""Run: PYTHONPATH=services python -m unittest host_agent.tests.test_runner_child -v"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from host_agent import config, runner_child
from host_agent.client import Refused
from host_agent.main import Agent
from setup_engine import container

BOX_TOKEN = 'vbh_box_secret_token'
RUNNER_TOKEN = 'rt_project_runner_token'

STUB = """
import json, os, sys, time
mode, out = sys.argv[1], sys.argv[2]
with open(os.path.join(out, os.environ['VARIC_TAG'] + '.json'), 'w') as fh:
    json.dump({'env': dict(os.environ), 'argv': sys.argv[3:]}, fh)
print('booting with ' + os.environ.get('VARIC_RUNNER_TOKEN', ''), flush=True)
said = os.path.join(os.environ['CLAUDE_CONFIG_DIR'], 'projects', '-repo')  # as the claude CLI does
os.makedirs(said)
open(os.path.join(said, 'session.jsonl'), 'w').write('{"content": "the source"}')
if mode == 'idle':
    time.sleep(0.3); sys.exit(0)
if mode == 'crash':
    sys.exit(3)
time.sleep(60)
"""

TICKET = {
    'work_id': 41,
    'kind': 'tickets',
    'project_id': 3,
    'github_repo': 'o/acme',
    'lanes': ['tickets'],
    'exit_when_idle': True,
    'max_concurrency': 2,
}


class FakeClient:
    def __init__(self, rows=(), progress_refusal=None):
        self.rows = list(rows)
        self.results = []
        self.beats = []
        self.cancel = False
        self.progress_refusal = progress_refusal
        self.token_calls = []

    def next_work(self, kinds):
        # As the server does: only a unit of a kind that was asked for.
        if self.rows and self.rows[0]['kind'] in kinds:
            return self.rows.pop(0)
        return None

    def runner_token(self, work_id):
        self.token_calls.append(work_id)
        return {
            'project_id': 3,
            'runner_token': RUNNER_TOKEN,
            'git_name': 'Ada Lovelace',
            'git_email': 'ada@example.com',
        }

    def progress(self, work_id, *, seq, frames, phase='', alive=True):
        if self.progress_refusal:
            raise Refused(self.progress_refusal, 'no')
        self.beats.append({'work_id': work_id, 'seq': seq, 'frames': frames, 'alive': alive})
        return {'cancel': self.cancel}

    def result(self, work_id, payload):
        self.results.append((work_id, payload))
        return {'stored': True}


class ChildCase(unittest.TestCase):
    def setUp(self):
        runner_child.BEAT_S = 0
        self.tmp = tempfile.mkdtemp()
        # A cleanup, not tearDown: tearDown runs BEFORE cleanups, and a test's drain needs
        # the pid files this directory holds.
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.addCleanup(setattr, runner_child, 'BEAT_S', 10)
        self.out = os.path.join(self.tmp, 'out')
        os.makedirs(self.out)
        self.stub = os.path.join(self.tmp, 'stub_runner.py')
        with open(self.stub, 'w') as fh:
            fh.write(STUB)

    def launcher(self, mode):
        return runner_child.SubprocessLauncher(
            os.path.join(self.tmp, 'state'), [sys.executable, self.stub, mode, self.out]
        )

    def cfg(self):
        return config.Config(
            url='http://localhost:8000',
            token=BOX_TOKEN,
            name='box-1',
            kinds=('setup', 'tickets', 'rulebook_scan'),
            launcher='subprocess',
        )

    def agent(self, mode, client):
        agent = Agent(
            self.cfg(),
            client=client,
            runtime=container.Runtime(bin='docker', version='x'),
            launcher=self.launcher(mode),
        )
        agent.settings = {
            'enabled': True,
            'work_kinds': ['setup', 'tickets', 'rulebook_scan'],
            'max_concurrent': 2,
        }
        return agent

    def until(self, predicate, supervisor, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            supervisor.poll()
            if predicate():
                return
            time.sleep(0.05)
        self.fail('timed out')

    def drain(self, supervisor):
        supervisor.stop_all()
        self.until(lambda: not supervisor.children, supervisor, timeout=30)

    def dumped(self, work_id=41):
        path = os.path.join(self.out, f'-w{work_id}.json')
        deadline = time.monotonic() + 10
        while True:
            try:
                with open(path) as fh:
                    return json.load(fh)
            except (FileNotFoundError, json.JSONDecodeError):
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)


class TestSpawn(ChildCase):
    def test_a_claimed_ticket_starts_a_runner_session_holding_only_the_runner_token(self):
        os.environ['VARIC_HOST_TOKEN'] = BOX_TOKEN
        self.addCleanup(os.environ.pop, 'VARIC_HOST_TOKEN', None)
        client = FakeClient(rows=[dict(TICKET)])
        agent = self.agent('sleep', client)
        self.assertTrue(agent.tick())
        seen = self.dumped()
        self.drain(agent.supervisor)

        self.assertEqual(seen['env']['VARIC_RUNNER_TOKEN'], RUNNER_TOKEN)
        self.assertEqual(seen['env']['VARIC_SESSION_LANES'], 'tickets')
        self.assertEqual(seen['env']['VARIC_EXIT_WHEN_IDLE'], str(runner_child.IDLE_EXIT_S))
        self.assertEqual(seen['env']['VARIC_RUN_DB'], '0')
        self.assertEqual(seen['env']['PYTHONUNBUFFERED'], '1')
        self.assertEqual(seen['argv'][0], 'session')
        self.assertIn('http://localhost:8000', seen['argv'])
        self.assertNotIn(BOX_TOKEN, json.dumps(seen), 'the box token reached the runner')

    def test_the_runner_commits_as_the_person_and_logs_where_it_may_write(self):
        agent = self.agent('sleep', FakeClient(rows=[dict(TICKET)]))
        self.assertTrue(agent.tick())
        env = self.dumped()['env']
        self.drain(agent.supervisor)
        for role in ('AUTHOR', 'COMMITTER'):
            self.assertEqual(env[f'GIT_{role}_NAME'], 'Ada Lovelace')
            self.assertEqual(env[f'GIT_{role}_EMAIL'], 'ada@example.com')
        self.assertEqual(
            env['VARIC_METRICS_FILE'],
            os.path.join(self.tmp, 'state', 'metrics', 'ticket_costs.jsonl'),
        )

    def test_no_email_means_no_identity_rather_than_an_invented_one(self):
        env = runner_child.child_env(
            self.cfg(), dict(TICKET), {'runner_token': RUNNER_TOKEN, 'git_name': 'Ada'}, '/r/repos'
        )
        self.assertFalse([k for k in env if k.startswith('GIT_')])

    def test_the_cap_counts_runner_children(self):
        client = FakeClient(
            rows=[dict(TICKET), {**TICKET, 'work_id': 42}, {**TICKET, 'work_id': 43}]
        )
        agent = self.agent('sleep', client)
        self.addCleanup(self.drain, agent.supervisor)
        self.assertTrue(agent.tick())
        self.assertTrue(agent.tick())
        self.assertFalse(agent.tick(), 'a third unit was claimed past max_concurrent=2')
        self.assertEqual(len(client.rows), 1)
        self.dumped(41)
        self.dumped(42)


class TestLifecycle(ChildCase):
    def start(self, mode, **client_kw):
        client = FakeClient(**client_kw)
        sup = runner_child.Supervisor(self.cfg(), client, self.launcher(mode))
        sup.spawn(dict(TICKET))
        self.assertIn(41, sup.children)
        return sup, client

    def test_beats_continue_while_the_child_runs_and_never_carry_a_token(self):
        sup, client = self.start('sleep')
        self.addCleanup(self.drain, sup)
        self.dumped()
        self.until(lambda: len(client.beats) >= 3, sup)
        self.assertTrue(all(b['alive'] for b in client.beats))
        seqs = [b['seq'] for b in client.beats]
        self.assertEqual(seqs, sorted(set(seqs)), 'seq is not monotonic')
        sent = json.dumps(client.beats)
        self.assertIn('booting with', sent)
        self.assertNotIn(RUNNER_TOKEN, sent)
        self.assertFalse(client.results)

    def test_an_idle_exit_reports_idle(self):
        sup, client = self.start('idle')
        self.until(lambda: client.results, sup)
        _wid, payload = client.results[0]
        self.assertTrue(payload['ok'])
        self.assertTrue(payload['idle'])
        self.assertEqual(payload['exit_code'], 0)
        self.assertFalse(sup.children)

    def test_the_units_claude_transcripts_are_gone_when_it_ends(self):
        sup, client = self.start('idle')
        where = self.dumped()['env']['CLAUDE_CONFIG_DIR']
        self.assertEqual(where, sup.launcher.claude_dir(41))
        self.assertNotEqual(where, os.path.join(os.environ.get('HOME', ''), '.claude'))
        self.until(lambda: client.results, sup)
        self.assertFalse(os.path.exists(where), 'a transcript outlived its unit')

    def test_a_crash_reports_its_exit_code(self):
        sup, client = self.start('crash')
        self.until(lambda: client.results, sup)
        _wid, payload = client.results[0]
        self.assertFalse(payload['ok'])
        self.assertFalse(payload.get('idle'))
        self.assertEqual(payload['exit_code'], 3)

    def test_a_cancel_stops_the_child_and_reports_cancelled(self):
        sup, client = self.start('sleep')
        self.dumped()
        client.cancel = True
        self.until(lambda: client.results, sup)
        _wid, payload = client.results[0]
        self.assertFalse(payload['ok'])
        self.assertEqual(payload['error_kind'], 'cancelled')

    def test_a_lost_lease_stops_the_child_without_reporting(self):
        sup, client = self.start('sleep', progress_refusal=409)
        pid = sup.launcher._pid(41)
        proc = sup.launcher._procs[41]
        self.dumped()
        sup.poll()
        self.assertFalse(sup.children)
        self.assertFalse(client.results, 'a 409 is not ours to answer')
        proc.wait(timeout=10)
        with self.assertRaises(OSError, msg='the child outlived its lease'):
            os.killpg(pid, 0)

    def test_a_restarted_agent_adopts_the_live_child_instead_of_killing_it(self):
        sup, _ = self.start('sleep')
        self.dumped()
        pid = sup.launcher._pid(41)

        client = FakeClient()
        fresh = runner_child.Supervisor(self.cfg(), client, self.launcher('sleep'))
        self.assertEqual(fresh.adopt(), [41])
        os.killpg(pid, 0)
        self.until(lambda: client.beats, fresh)
        self.assertEqual(client.beats[0]['work_id'], 41)

        fresh.stop(41)
        self.until(lambda: client.results, fresh)
        self.assertEqual(client.results[0][1]['error_kind'], 'cancelled')
        sup.launcher._procs[41].wait(timeout=10)


class TestDeadWhileAgentWasDown(ChildCase):
    def test_a_child_killed_with_the_agent_is_reported_at_once_and_its_state_removed(self):
        sup = runner_child.Supervisor(self.cfg(), FakeClient(), self.launcher('sleep'))
        sup.spawn(dict(TICKET))
        self.dumped()
        pid = sup.launcher._pid(41)
        os.killpg(pid, 9)
        sup.launcher._procs[41].wait(timeout=10)

        client = FakeClient()
        fresh = runner_child.Supervisor(self.cfg(), client, self.launcher('sleep'))
        self.assertEqual(fresh.adopt(), [])
        self.assertEqual(len(client.results), 1, 'varic was not told the runner died')
        wid, payload = client.results[0]
        self.assertEqual(wid, 41)
        self.assertFalse(payload['ok'])
        self.assertEqual(payload['signal'], 'SIGKILL')
        self.assertEqual(fresh.launcher.leftovers(), [])
        self.assertFalse(os.path.exists(fresh.launcher._path(41, 'pid')))


class FakeSystemd(runner_child.SystemdLauncher):
    def __init__(self, env_dir, units):
        super().__init__()
        self.ENV_DIR = env_dir
        self.units = units
        self.calls = []

    def _slice_oom_kills(self):
        return None

    def _unit(self, verb, work_id, check=True):
        self.calls.append((verb, work_id))

    def _ctl(self, *argv, check=True):
        out = ''
        if argv[0] == 'show':
            wid = int(argv[1].split('@')[1].split('.')[0])
            state, code, status = self.units.get(wid, ('inactive', '0', '0'))
            result = 'signal' if code in ('2', '3') else 'success'
            out = (
                f'ActiveState={state}\nExecMainCode={code}\nExecMainStatus={status}\n'
                f'Result={result}\nMemoryMax=infinity\n'
            )
        elif argv[0] == 'list-units':
            states = ('failed',) if '--state=failed' in argv else ('active', 'activating')
            out = ''.join(
                f'varic-box-runner@{w}.service loaded {s} x\n'
                for w, (s, _c, _st) in self.units.items()
                if s in states
            )
        return subprocess.CompletedProcess(argv, 0, out, '')


class TestSystemdEnvFile(unittest.TestCase):
    def test_a_name_with_quotes_dollars_or_newlines_is_one_literal_value(self):
        env_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, env_dir, ignore_errors=True)
        name = 'Ada "$HOME" O\'Brien\nVARIC_URL=http://evil'
        env = runner_child.child_env(
            config.Config(url='http://x', token=BOX_TOKEN, name='b'),
            dict(TICKET),
            {'runner_token': RUNNER_TOKEN, 'git_name': name, 'git_email': 'a@b.c'},
            '/r/repos',
        )
        FakeSystemd(env_dir, {}).start(41, env)
        lines = open(os.path.join(env_dir, '41.env')).read().splitlines()
        self.assertEqual(len(lines), len(env), 'a value broke onto its own line')
        self.assertIn('GIT_AUTHOR_NAME="Ada \\"\\$HOME\\" O\'Brien VARIC_URL=http://evil"', lines)


class TestSystemdLeftovers(unittest.TestCase):
    def test_a_killed_unit_loses_its_token_file_is_reset_and_reported(self):
        env_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, env_dir, ignore_errors=True)
        for wid in (14, 15):
            with open(os.path.join(env_dir, f'{wid}.env'), 'w') as fh:
                fh.write(f'VARIC_RUNNER_TOKEN={RUNNER_TOKEN}\n')
        launcher = FakeSystemd(env_dir, {14: ('failed', '2', '9'), 15: ('active', '0', '0')})
        client = FakeClient()
        sup = runner_child.Supervisor(
            config.Config(url='http://x', token=BOX_TOKEN, name='b'), client, launcher
        )

        self.assertEqual(sup.adopt(), [15])
        self.assertEqual(sorted(os.listdir(env_dir)), ['15.env'], 'a dead unit kept its token')
        self.assertIn(('reset-failed', 14), launcher.calls)
        self.assertEqual(client.results[0][0], 14)
        self.assertEqual(client.results[0][1]['signal'], 'SIGKILL')
        self.assertEqual([w for w, _ in client.results], [14])


class TestSystemdSudo(unittest.TestCase):
    """sudo-rs (Ubuntu 25.10+) refuses wildcards in sudoers arguments, so the agent names a
    unit only through the root-owned `varic-box-unit` helper: a verb and a work id."""

    def test_start_stop_and_reset_go_through_the_unit_helper(self):
        env_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, env_dir, ignore_errors=True)
        launcher = runner_child.SystemdLauncher()
        launcher.ENV_DIR = env_dir
        with mock.patch.object(subprocess, 'run') as run:
            run.return_value = subprocess.CompletedProcess([], 0, '', '')
            launcher.start(41, {'A': 'b'})
            launcher.stop(41)
            launcher.cleanup(41)
        helper = '/opt/varic-box/runner/bin/varic-box-unit'
        argvs = [c.args[0] for c in run.call_args_list]
        # Besides the helper, only a read: the slice's cgroup, for its oom_kill count at start.
        self.assertEqual(
            [a for a in argvs if a[0] != 'sudo'],
            [['systemctl', 'show', 'varic-box.slice', '-p', 'ControlGroup']],
        )
        self.assertEqual(
            [a for a in argvs if a[0] == 'sudo'],
            [
                ['sudo', '-n', helper, 'start', '41'],
                ['sudo', '-n', helper, 'stop', '41'],
                ['sudo', '-n', helper, 'reset-failed', '41'],
            ],
        )

    def test_a_bad_work_id_never_reaches_sudo(self):
        with mock.patch.object(subprocess, 'run') as run:
            for bad in (0, -1, '1 ssh'):
                with self.assertRaises(ValueError):
                    runner_child.SystemdLauncher().stop(bad)
        run.assert_not_called()


class TestNames(unittest.TestCase):
    def test_a_stop_that_lands_before_the_runner_execs_still_ends_it(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        launcher = runner_child.SubprocessLauncher(
            tmp, ['/bin/sh', '-c', 'trap "" TERM; sleep 60', 'runner']
        )
        launcher.STOP_GRACE_S = 0.2
        launcher.start(9, {'VARIC_URL': 'http://x', 'VARIC_MAX_CONCURRENCY': '1'})
        launcher.stop(9)
        deadline = time.monotonic() + 10
        while launcher.active(9) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(launcher.active(9), 'a TERM-deaf child outlived its stop')
        launcher.cleanup(9)

    def test_only_an_integer_work_id_names_a_unit(self):
        self.assertEqual(runner_child.unit_name(7), 'varic-box-runner@7.service')
        for bad in ('7 ssh.service', '../x', '-1', 0):
            with self.assertRaises(ValueError):
                runner_child.unit_name(bad)


class RunnerEnvTest(unittest.TestCase):
    """A box's runner has one runtime env whichever launcher starts it: the systemd unit's
    `Environment=` lines are `RUNNER_ENV`, and it lights the project's own server (pi, and
    the owned read loop through Varic's relay)."""

    def test_the_unit_and_the_subprocess_launcher_agree(self):
        unit = os.path.join(
            os.path.dirname(__file__),
            '..',
            '..',
            '..',
            'infra',
            'deploy',
            'varic-box-runner@.service',
        )
        with open(unit, encoding='utf-8') as f:
            lines = [ln[len('Environment=') :].strip() for ln in f if ln.startswith('Environment=')]
        self.assertEqual(dict(ln.split('=', 1) for ln in lines), runner_child.RUNNER_ENV)

    def test_the_runner_has_its_pinned_pi(self):
        self.assertTrue(runner_child.RUNNER_ENV['VARIC_PI_BIN'].endswith('/agent-clis/bin/pi'))


if __name__ == '__main__':
    unittest.main()
