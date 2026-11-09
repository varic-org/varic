"""Where a box's setup works, and what it says when the box -- not the project -- fails.

Real box, 2026-09-27: the agent unit runs with `PrivateTmp=yes`, the setup workspace was a
`mkdtemp` in the agent's private /tmp, and docker resolved the bind mount in the HOST's /tmp.
The container saw an empty, root-owned /work/app, the agent answered "blocked", and the page
told the person it needed "a change only you can make". Two fixes, pinned here: the workspace
goes under the directory the box names, and an empty mount is a box fault said as one.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_box_workspace -v
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from setup_core import flag
from setup_engine import agent as setup_agent
from setup_engine import cage as setup_cage
from setup_engine import container
from setup_engine.conversation import Conversation
from setup_engine.home_harness import isolate_home


def _done(code=0, out='', err=''):
    return subprocess.CompletedProcess([], code, stdout=out, stderr=err)


class WorkspaceRootTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.base, True)
        self.repo = os.path.join(self.base, 'repo')
        os.makedirs(self.repo)
        with open(os.path.join(self.repo, 'package.json'), 'w') as fh:
            fh.write('{}')

    def test_the_throwaway_copy_is_made_under_the_root_it_is_given(self):
        root = os.path.join(self.base, 'workspaces', '4', 'wt')
        os.makedirs(root)
        ws = setup_agent._Workspace(self.repo, root)
        self.addCleanup(ws.close)
        self.assertEqual(os.path.dirname(ws.path), root)
        self.assertTrue(os.path.isfile(os.path.join(ws.path, 'package.json')))

    def test_a_machine_that_cannot_start_leaves_no_workspace_behind(self):
        root = os.path.join(self.base, 'wt')
        os.makedirs(root)

        def broken(path):
            raise setup_cage.BoxFault('the sandbox did not start')

        with mock.patch('llm_core.harnesses.claude.agent_sdk', create=True):
            with self.assertRaises(setup_cage.BoxFault):
                Conversation(self.repo, model='m', machine=broken, scratch_root=root).run()
        # Moved aside at once and deleted behind (a Stop does not wait on node_modules).
        for _ in range(100):
            if not os.listdir(root):
                break
            time.sleep(0.05)
        self.assertEqual(os.listdir(root), [])


class EmptyMountIsABoxFaultTest(unittest.TestCase):
    """An unseen bind mount is not an error to docker -- it makes an empty directory -- so the
    only way to catch it is to ask the container what it sees before the agent does."""

    def setUp(self):
        isolate_home(self)
        self.checkout = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.checkout, True)
        with open(os.path.join(self.checkout, 'package.json'), 'w') as fh:
            fh.write('{}')
        for patch in (
            mock.patch.dict(os.environ, {flag.ENABLED_ENV: '1'}),
            mock.patch.object(setup_cage.cage_net, 'network', return_value=''),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.machine = setup_cage.CageMachine(
            self.checkout,
            image='node:22',
            name='varic-setup-9',
            runtime=container.Runtime('docker'),
        )

    def _start(self, *answers):
        with mock.patch.object(setup_cage.subprocess, 'run', side_effect=list(answers)):
            self.machine.start_container()

    def test_a_container_that_sees_an_empty_project_is_the_boxs_fault(self):
        with self.assertRaises(setup_cage.BoxFault) as caught:
            self._start(_done(out='cid\n'), _done(out=''))
        self.assertIn('empty project folder', str(caught.exception))
        self.assertIn(self.checkout, str(caught.exception))

    def test_a_container_that_sees_the_files_starts(self):
        self._start(_done(out='cid\n'), _done(out='package.json\n'), _done(out='/usr/bin:/bin'))
        self.assertTrue(self.machine._started)

    def test_a_runtime_that_refuses_to_start_is_the_boxs_fault(self):
        with self.assertRaises(setup_cage.BoxFault) as caught:
            self._start(_done(125, err='Cannot connect to the Docker daemon'))
        self.assertIn('Docker daemon', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
