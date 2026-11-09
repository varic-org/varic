"""Run: PYTHONPATH=services python -m unittest host_agent.tests.test_check_unit -v"""

import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from host_agent import agent_unit, check_unit, config
from host_agent.main import Agent
from host_agent.tests.test_agent import DOCKER, FakeClient


class CheckUnitTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(root.cleanup)
        self.cfg = config.Config(url='https://v', token='t' * 8, name='b', workspace_root=root.name)
        self.client = FakeClient()
        post = mock.patch.object(check_unit, '_post')
        self.posted = post.start()
        self.addCleanup(post.stop)

    def run_script(self, script):
        work = {
            'work_id': 5,
            'project_id': 1,
            'script': script,
            'repo_path': self.cfg.workspace_root,
        }
        self.client.credential = lambda work_id: {'github_token': 'ghp_x', 'github_repo': 'o/r'}
        with mock.patch.dict(os.environ, {'VARIC_TOKEN': 'box-secret', 'KEPT': 'mine'}):
            return check_unit.run(self.cfg, self.client, work)

    def test_it_prints_with_the_github_login_and_without_the_box_s_own_settings(self):
        got = self.run_script('echo "$GH_TOKEN $GH_REPO [$VARIC_TOKEN] $KEPT"')
        self.assertEqual(got, {'ok': True, 'detail': {'output': 'ghp_x o/r [] mine\n'}})
        self.posted.assert_called_once_with(self.client, 5, got)

    def test_a_failing_script_says_why_and_a_slow_one_is_stopped(self):
        got = self.run_script('echo nope >&2; exit 3')
        self.assertEqual((got['ok'], got['error']), (False, 'exit 3: nope'))
        with mock.patch.object(check_unit, 'TIMEOUT_S', 0.3):
            got = self.run_script('sleep 5')
        self.assertFalse(got['ok'])
        self.assertIn('timed out', got['error'])

    def test_secrets_are_masked_in_the_output_and_in_the_error(self):
        fake = {
            'MY_API_KEY': 'fake-value-123456',
            'DB_PASSWORD': 'p4ss-fake-9876543',
            'SHORT_TOKEN': 'tiny',
        }
        shapes = ['ghp_' + 'a' * 24, 'github_pat_' + 'b' * 24, 'xoxb-1234567890-abcdef', 'sk-' + 'c' * 24,
                  'AKIA' + 'D' * 16, 'Bearer ' + 'e' * 24]  # fmt: skip
        text = ' '.join([*fake.values(), *shapes, 'plain'])
        for done in (
            mock.Mock(returncode=0, stdout=text, stderr=''),
            mock.Mock(returncode=1, stdout='', stderr=text),
        ):
            with mock.patch.object(check_unit.subprocess, 'run', return_value=done):
                with mock.patch.dict(os.environ, fake):
                    got = self.run_script('true')
            shown = got['detail']['output'] if got['ok'] else got['error']
            for secret in (fake['MY_API_KEY'], fake['DB_PASSWORD'], *shapes):
                self.assertNotIn(secret.split()[-1], shown)
            self.assertIn('tiny', shown)
            self.assertIn('plain', shown)
            self.assertGreaterEqual(shown.count('[secret]'), 8)

    def test_the_box_s_own_token_is_masked_when_a_script_prints_it(self):
        token = 'box-token-' + 'z' * 24
        with mock.patch.dict(os.environ, {'VARIC_HOST_TOKEN': token}):
            got = self.run_script(f'echo {token}')  # as read from the parent's environment
        self.assertNotIn(token, got['detail']['output'])
        self.assertIn('[secret]', got['detail']['output'])

    def test_a_job_of_an_agent_with_no_project_runs_in_the_workspace_root_with_its_github(self):
        work = {'work_id': 5, 'project_id': None, 'script': 'true', 'repo_path': ''}
        gh = {'project_id': None, 'github_token': 'ghp_ws', 'github_repo': 'acme/web'}
        self.client.credential = lambda work_id: gh
        done = mock.Mock(returncode=0, stdout='')
        with mock.patch.object(check_unit.subprocess, 'run', return_value=done) as run:
            got = check_unit.run(self.cfg, self.client, work)
        self.assertTrue(got['ok'])
        self.assertEqual(run.call_args.kwargs['cwd'], self.cfg.workspace_root)
        env = run.call_args.kwargs['env']
        self.assertEqual((env['GH_TOKEN'], env['GH_REPO']), ('ghp_ws', 'acme/web'))

    def test_its_bash_gets_no_stdin_because_the_box_s_is_the_tether_pipe(self):
        done = mock.Mock(returncode=0, stdout='')
        with mock.patch.object(check_unit.subprocess, 'run', return_value=done) as run:
            self.run_script('true')
        self.assertIs(run.call_args.kwargs['stdin'], subprocess.DEVNULL)


class CheckAsksTests(unittest.TestCase):
    def test_a_box_that_serves_agents_asks_for_checks_too_even_when_full(self):
        cfg = config.Config(url='https://x', token='y', name='b', kinds=('setup', 'agents'))
        client = FakeClient()
        asked = []
        client.next_work = lambda kinds: asked.append(kinds)
        client.settings = {**client.settings, 'work_kinds': ['setup', 'agents']}
        agent = Agent(cfg, client=client, runtime=DOCKER)
        agent.tick()
        self.assertIn('check', asked[0])
        with mock.patch.object(agent, 'in_flight', return_value=1):
            agent.tick()
        self.assertEqual(asked[1], [*agent_unit.KINDS, *check_unit.KINDS])


if __name__ == '__main__':
    unittest.main()
