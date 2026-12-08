"""The box posts what setup is doing right now on every beat (R733): the server answers "what's
the status?" from it with no model, and the page draws it.

Run: PYTHONPATH=services python -m unittest host_agent.tests.test_setup_live_status -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from host_agent import client as host_client
from host_agent import work
from host_agent.tests.test_setup_interactive import Recorder, run, wait_for
from setup_engine.shell import SetupShell


class Wire:
    def __init__(self):
        self.bodies = []

    def progress(self, work_id, **kw):
        self.bodies.append(kw)
        return {}


class ThePipeCarriesTheSnapshot(unittest.TestCase):
    def test_each_post_carries_what_status_of_reads(self):
        wire = Wire()
        pipe = work._Pipe(wire, 5)
        pipe.status_of = lambda: {'state': 'working', 'command': 'npm install'}
        pipe.post()
        self.assertEqual(wire.bodies[-1]['status'], {'state': 'working', 'command': 'npm install'})

    def test_no_snapshot_sends_no_status(self):
        wire = Wire()
        pipe = work._Pipe(wire, 5)
        pipe.post()
        self.assertNotIn('status', wire.bodies[-1])

    def test_the_client_puts_it_on_the_progress_body(self):
        c = host_client.Client.__new__(host_client.Client)
        with mock.patch.object(host_client.Client, '_call', return_value={}) as call:
            c.progress(5, seq=1, frames=[], status={'state': 'done'})
        self.assertEqual(call.call_args.kwargs['json']['status'], {'state': 'done'})


class TheSetupUnitWiresTheConversation(unittest.TestCase):
    def test_a_running_conversation_is_posted_as_it_stands(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        client = Recorder()

        def agent(conv, **_k):
            conv.shell = SetupShell(root)
            self.assertTrue(
                wait_for(lambda: any(s and s['state'] == 'working' for s in client.statuses))
            )

        run(agent, client)
        posted = next(s for s in client.statuses if s)
        self.assertEqual(posted['command'], '')
        self.assertEqual((posted['done'], posted['failed'], posted['questions']), (0, 0, 0))


if __name__ == '__main__':
    unittest.main()
