"""Run: PYTHONPATH=services python -m unittest host_agent.tests.test_work -v"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from host_agent import agent_unit, config, work
from host_agent.client import Refused


class LostLeaseClient:
    def __init__(self, status):
        self.status, self.sent = status, []

    def progress(self, work_id, *, seq, frames, phase='', **kw):
        self.sent.append(frames)
        if self.status:
            raise Refused(self.status, 'not yours')
        return {}


class PipeTests(unittest.TestCase):
    def test_a_lost_lease_stops_the_unit_and_drops_its_frames(self):
        for status in (409, 401):
            client = LostLeaseClient(status)
            pipe = work._Pipe(client, 5)
            pipe.on_cancel = mock.Mock()
            pipe.event({'event': 'step'})
            pipe.post()
            self.assertTrue(pipe.cancel.is_set(), status)
            pipe.on_cancel.assert_called_once()
            client.status = 0
            pipe.post()
            self.assertEqual(client.sent[-1], [], status)

    def test_a_network_blip_keeps_the_frames_and_the_unit(self):
        client = LostLeaseClient(0)
        pipe = work._Pipe(client, 5)
        pipe.event({'event': 'step'})
        with mock.patch.object(client, 'progress', side_effect=OSError('down')):
            pipe.post()
        self.assertFalse(pipe.cancel.is_set())
        pipe.post()
        self.assertEqual(client.sent[-1], [{'event': 'step'}])


@unittest.skipUnless(shutil.which('git'), 'git is not installed')
class CloneTests(unittest.TestCase):
    def test_a_clone_that_fails_halfway_is_cloned_again_next_turn(self):
        root = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(root.cleanup)
        origin = Path(root.name, 'origin')
        origin.mkdir()
        git = lambda *a: subprocess.run(['git', *a], cwd=origin, check=True, capture_output=True)
        git('init', '-q', '-b', 'main')
        (origin / 'a.txt').write_text('hi')
        git('add', '.')
        git('-c', 'user.email=a@b', '-c', 'user.name=a', 'commit', '-q', '-m', 'one')
        cfg = config.Config(url='https://v', token='t' * 8, name='b', workspace_root=root.name)
        spec = {'agent_id': 3, 'project_id': 1, 'github_repo': 'o/r', 'github_token': 'ghs_x'}
        with (
            mock.patch.object(work, '_remote', return_value=str(origin)),
            mock.patch.object(work.executor_git, 'SYNC_PROTOCOLS', ('file',)),
        ):
            with self.assertRaises(work.CloneFailed):
                agent_unit._workdir(cfg, {**spec, 'default_branch': 'gone'})
            path = Path(agent_unit._workdir(cfg, {**spec, 'default_branch': 'main'}))
        self.assertEqual((path / 'a.txt').read_text(), 'hi')


if __name__ == '__main__':
    unittest.main()
