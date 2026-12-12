"""A runner the kernel killed for memory is reported as that, with the limit that bit.

Run: PYTHONPATH=services python -m unittest host_agent.tests.test_runner_child_oom -v"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from host_agent import config, runner_child
from host_agent.tests.test_runner_child import BOX_TOKEN, FakeClient


class ShowingSystemd(runner_child.SystemdLauncher):
    """`systemctl show` answers from `units`; reset-failed wipes the unit's Result, as it does.
    `kills` is the runners slice's memory.events oom_kill, which outlives every unit."""

    def __init__(self, env_dir, units, kills=None):
        super().__init__()
        self.ENV_DIR = env_dir
        self.units = units
        self.kills = kills

    def _slice_oom_kills(self):
        return self.kills

    def _unit(self, verb, work_id, check=True):
        if verb == 'reset-failed':
            self.units.pop(int(work_id), None)

    def _ctl(self, *argv, check=True):
        out = ''
        if argv[0] == 'show':
            wid = int(argv[1].split('@')[1].split('.')[0])
            shown = {'ActiveState': 'inactive', 'ExecMainCode': '0', 'ExecMainStatus': '0'}
            shown.update(self.units.get(wid, {}))
            out = ''.join(f'{k}={v}\n' for k, v in shown.items())
        return subprocess.CompletedProcess(argv, 0, out, '')


def _finish(units, kills_at_start=None, kills_at_end=None):
    """Start work 41, let the slice count `kills_at_end` kills, then end it as `units` say."""
    env_dir = tempfile.mkdtemp()
    launcher = ShowingSystemd(env_dir, {}, kills_at_start)
    launcher.start(41, {'VARIC_URL': 'http://x'})
    launcher.units.update(units)
    launcher.kills = kills_at_end
    client = FakeClient()
    sup = runner_child.Supervisor(
        config.Config(url='http://x', token=BOX_TOKEN, name='b'), client, launcher
    )
    sup._finish(runner_child._Child(41, 'tickets', ()))
    shutil.rmtree(env_dir, ignore_errors=True)
    return client.results[0][1]


class TestOutOfMemory(unittest.TestCase):
    def test_an_oom_killed_unit_is_reported_as_oom_naming_its_limit(self):
        payload = _finish(
            {
                41: {
                    'ActiveState': 'failed',
                    'ExecMainCode': '2',
                    'ExecMainStatus': '15',
                    'Result': 'oom-kill',
                    'MemoryMax': str(5 * 1024**3),
                }
            }
        )
        self.assertFalse(payload['ok'])
        self.assertEqual(payload['error_kind'], 'oom')
        self.assertEqual(payload['signal'], 'SIGTERM')
        self.assertIn('ran out of memory', payload['error'])
        self.assertIn('5G', payload['error'])
        self.assertEqual(payload['detail'], {'memory_limit': '5G'})

    def test_an_unlimited_unit_still_says_memory_but_names_no_number(self):
        payload = _finish(
            {
                41: {
                    'ExecMainCode': '2',
                    'ExecMainStatus': '9',
                    'Result': 'oom-kill',
                    'MemoryMax': 'infinity',
                }
            }
        )
        self.assertEqual(payload['error_kind'], 'oom')
        self.assertNotIn('limit', payload['error'])
        self.assertEqual(payload['detail'], {'memory_limit': ''})

    # Measured (systemd 249, OOMPolicy=continue): the main process OOM-killed reads
    # Result=signal, ExecMainCode=2, ExecMainStatus=9 -- never oom-kill. Only the slice's
    # oom_kill counter, which rose while the unit ran, tells it from any other SIGKILL.
    KILLED = {
        41: {
            'ExecMainCode': '2',
            'ExecMainStatus': '9',
            'Result': 'signal',
            'MemoryMax': str(10 * 1024**3),
        }
    }

    def test_a_sigkilled_runner_while_the_slice_counted_a_kill_is_oom(self):
        payload = _finish(self.KILLED, kills_at_start=3, kills_at_end=4)
        self.assertEqual(payload['error_kind'], 'oom')
        self.assertEqual(payload['signal'], 'SIGKILL')
        self.assertEqual(payload['detail'], {'memory_limit': '10G'})

    def test_a_plain_kill_is_not_called_out_of_memory(self):
        payload = _finish(self.KILLED, kills_at_start=3, kills_at_end=3)
        self.assertEqual(payload['error_kind'], 'exited')
        self.assertEqual(payload['signal'], 'SIGKILL')

    def test_no_counter_to_read_claims_nothing(self):
        self.assertEqual(_finish(self.KILLED)['error_kind'], 'exited')
        self.assertEqual(_finish(self.KILLED, None, 4)['error_kind'], 'exited')

    def test_a_child_killed_under_continue_leaves_a_clean_runner_clean(self):
        # The build's node died; the runner reported the check skipped and exited idle.
        ok = {41: {'ExecMainCode': '1', 'ExecMainStatus': '0', 'Result': 'success'}}
        payload = _finish(ok, kills_at_start=3, kills_at_end=4)
        self.assertTrue(payload['ok'])

    def test_a_runner_that_exited_nonzero_is_not_oom_even_after_a_kill(self):
        failed = {41: {'ExecMainCode': '1', 'ExecMainStatus': '1', 'Result': 'exit-code'}}
        self.assertEqual(_finish(failed, 3, 4)['error_kind'], 'exited')

    def test_a_subprocess_sigkill_is_never_claimed_as_oom(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        launcher = runner_child.SubprocessLauncher(tmp, ['true'])
        with open(launcher._path(41, 'status'), 'w') as fh:
            fh.write('137')
        self.assertIsNone(launcher.oom(41))
        self.assertEqual(launcher.exit_status(41), (None, 'SIGKILL'))


class TestSliceCounter(unittest.TestCase):
    def test_it_reads_the_slice_cgroup_systemd_names(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        where = os.path.join(root, 'varic.slice', 'varic-box.slice')
        os.makedirs(where)
        with open(os.path.join(where, 'memory.events'), 'w') as fh:
            fh.write('low 0\nhigh 0\nmax 40\noom 7\noom_kill 6\n')
        launcher = runner_child.SystemdLauncher()
        launcher.CGROUP_ROOT = root
        shown = subprocess.CompletedProcess(
            [], 0, 'ControlGroup=/varic.slice/varic-box.slice\n', ''
        )
        with mock.patch.object(launcher, '_ctl', return_value=shown) as ctl:
            self.assertEqual(launcher._slice_oom_kills(), 6)
        self.assertEqual(ctl.call_args[0], ('show', 'varic-box.slice', '-p', 'ControlGroup'))
        launcher.CGROUP_ROOT = os.path.join(root, 'gone')
        with mock.patch.object(launcher, '_ctl', return_value=shown):
            self.assertIsNone(launcher._slice_oom_kills())


class TestMemoryText(unittest.TestCase):
    def test_bytes_read_as_a_person_would_write_them(self):
        cases = {
            str(5 * 1024**3): '5G',
            str(12 * 1024**3 + 512 * 1024**2): '12.5G',
            str(768 * 1024**2): '768M',
            'infinity': '',
            '': '',
        }
        for raw, want in cases.items():
            self.assertEqual(runner_child.memory_text(raw), want, raw)


if __name__ == '__main__':
    unittest.main()
