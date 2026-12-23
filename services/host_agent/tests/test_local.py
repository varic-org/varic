"""Run: PYTHONPATH=services python -m unittest host_agent.tests.test_local -v"""

import hashlib
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

SERVICES = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, SERVICES)

from host_agent import config, local, local_harness, setup_model, setup_unit_local, work
from host_agent.main import Agent
from host_agent.tests.test_agent import FakeClient
from host_agent.tests.test_setup_interactive import Recorder, wait_for
from proc_core import proctree
from setup_core import sandbox
from setup_engine import conversation
from setup_engine.home_harness import isolate_home

ROW = {
    'work_id': 4,
    'kind': 'setup',
    'project_id': 2,
    'github_repo': '',
    'auth_mode': 'subscription',
    'autonomy': 'auto',
}

_VERIFIED = (
    '# How to run\n\nsteps\n\n```setup-result\n'
    '{"end_check": [{"kind": "file_exists", "path": "ready.txt"}]}\n```'
)


def _git(repo, *args):
    return subprocess.run(
        ['git', '-C', repo, *args], capture_output=True, text=True, check=True
    ).stdout


def make_repo(test) -> str:
    repo = os.path.realpath(tempfile.mkdtemp(prefix='varic-local-repo-'))
    test.addCleanup(shutil.rmtree, repo, True)
    _git(repo, 'init', '-q')
    for name, text in (('svc.py', local_harness.SVC_PY), ('package.json', '{}')):
        with open(os.path.join(repo, name), 'w') as fh:
            fh.write(text)
    _git(repo, 'add', '-A')
    _git(repo, '-c', 'user.email=o@x.test', '-c', 'user.name=o', 'commit', '-q', '-m', 's')
    return repo


def checksums(root: str) -> dict:
    out = {}
    for base, dirs, files in os.walk(root):
        for name in dirs + files:
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root)
            mode = os.lstat(path).st_mode
            if os.path.islink(path):
                out[rel] = ('link', mode, os.readlink(path))
            elif os.path.isdir(path):
                out[rel] = ('dir', mode, '')
            else:
                with open(path, 'rb') as fh:
                    out[rel] = ('file', mode, hashlib.sha256(fh.read()).hexdigest())
    return out


def worktrees(repo: str) -> list:
    return [
        line
        for line in _git(repo, 'worktree', 'list', '--porcelain').splitlines()
        if line.startswith('worktree ')
    ]


class _Client(Recorder):
    cred = {
        'auth_mode': 'subscription',
        'oauth_token': 'project-token',
        'app_env': {},
        'setup_model': 'claude-sonnet-5-5',
    }

    def credential(self, work_id):
        return dict(self.cred)


class _Result:
    def __init__(self, text):
        self.text = text


class _Session:
    def __init__(self, script, shell, on_round):
        self.script, self.shell, self.on_round = script, shell, on_round

    def say(self, prompt, cap=None):
        text = self.script(self) or ''
        self.on_round(text, [])
        return _Result(text)

    def interrupt(self):
        pass

    def kill(self):
        pass

    def close(self):
        pass


class TestALocalAgentIsNotABox(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='varic-local-root-')
        self.addCleanup(shutil.rmtree, self.root, True)
        self.cfg = local.local_config(
            config.Config(url='http://127.0.0.1:9', token='t', name='', workspace_root=self.root),
            environ={},
        )

    def test_it_asks_for_setup_only_and_never_a_moves_clone_or_purge(self):
        client = FakeClient()
        asked = []
        client.next_work = lambda kinds: asked.append(list(kinds))
        Agent(self.cfg, client=client, local=True).tick()
        self.assertEqual(asked, [['setup']])

    def test_it_starts_none_of_a_boxs_machinery(self):
        client = FakeClient()
        agent = Agent(self.cfg, client=client, local=True)
        agent.tick = lambda: setattr(agent, 'stopping', True)
        never = mock.Mock(side_effect=AssertionError('a box-only step ran'))
        with (
            mock.patch('host_agent.main.container.detect', never),
            mock.patch('host_agent.main.probe.run', never),
            mock.patch('host_agent.main.work.sweep', never),
            mock.patch('host_agent.main.Channel', never),
            mock.patch('host_agent.main.runner_child.launcher_for', never),
        ):
            agent = Agent(self.cfg, client=client, local=True)
            agent.tick = lambda: setattr(agent, 'stopping', True)
            self.assertEqual(agent.run_local(), 0)
        self.assertNotIn('isolation', client.observed_payload)
        self.assertEqual(client.observed_payload['container_runtime'], '')

    def test_a_token_varic_no_longer_knows_ends_it_instead_of_polling_on(self):
        from host_agent.client import Refused

        client = FakeClient()
        client.observed = mock.Mock(side_effect=Refused(401, 'no'))
        self.assertEqual(Agent(self.cfg, client=client, local=True).run_local(), 4)

    def test_a_laptops_disk_floor_is_not_a_boxs(self):
        self.assertEqual(self.cfg.min_free_gb, local.MIN_FREE_GB)
        kept = local.local_config(self.cfg, environ={config.MIN_FREE_ENV: '7'})
        self.assertIs(kept, self.cfg)

    def test_without_the_flag_the_agent_is_built_exactly_as_before(self):
        with mock.patch('host_agent.main.runner_child.launcher_for', return_value='L') as made:
            agent = Agent(self.cfg, client=FakeClient())
        made.assert_called_once()
        self.assertFalse(agent.local)
        self.assertEqual(agent.supervisor.launcher, 'L')


class TestTheCredentialIsTheProjects(unittest.TestCase):
    AMBIENT = {
        'ANTHROPIC_API_KEY': 'sk-ant-AMBIENT',
        'ANTHROPIC_AUTH_TOKEN': 'AMBIENT-auth',
        'ANTHROPIC_BASE_URL': 'http://ambient.invalid',
        'CLAUDE_CODE_OAUTH_TOKEN': 'AMBIENT-oauth',
        'OPENAI_API_KEY': 'sk-AMBIENT-openai',
        'GEMINI_API_KEY': 'AMBIENT-gemini',
        'GOOGLE_API_KEY': 'AMBIENT-google',
        'OPENROUTER_API_KEY': 'sk-or-AMBIENT',
        'VARIC_HOST_TOKEN': 'vbh_AGENT',
        'PATH': '/usr/bin:/bin',
        'HOME': '/nonexistent-home',
    }

    def _cli_env(self, cred):
        from llm_core.harnesses.claude.auth import _sdk_env

        with mock.patch.dict(os.environ, self.AMBIENT, clear=True):
            gone = local.seal_env()
            self.assertEqual(sorted(gone), sorted(set(self.AMBIENT) - {'PATH', 'HOME'}))
            with mock.patch.object(setup_model, '_cli', return_value='/pinned/claude'):
                credential = setup_model.conversation_kwargs(
                    {**cred, 'setup_model': 'claude-sonnet-5-5'}, '/tmp/cfg-home'
                )['oauth_token']
            self.assertEqual(credential.cli_path, '/pinned/claude')
            env = _sdk_env(credential)
            return {**os.environ, **env}

    def test_the_ambient_opt_in_keeps_this_machines_logins_and_drops_the_host_token(self):
        env = {**self.AMBIENT, 'VARIC_ALLOW_AMBIENT_AUTH': '1'}
        self.assertEqual(local.seal_env(env), ['VARIC_HOST_TOKEN'])
        self.assertEqual(env['OPENAI_API_KEY'], 'sk-AMBIENT-openai')

    def test_a_subscription_project_hands_its_token_and_no_key(self):
        env = self._cli_env({'auth_mode': 'subscription', 'oauth_token': 'PROJECT-token'})
        self.assertEqual(env['CLAUDE_CODE_OAUTH_TOKEN'], 'PROJECT-token')
        self.assertFalse(env.get('ANTHROPIC_API_KEY'))
        self.assertEqual(env['HOME'], '/tmp/cfg-home')
        self.assertFalse([v for v in env.values() if 'AMBIENT' in v or 'AGENT' in v], env)

    def test_an_api_key_project_hands_its_key_a_throwaway_config_and_nothing_else(self):
        env = self._cli_env({'auth_mode': 'api_key', 'anthropic_key': 'sk-ant-PROJECT'})
        self.assertEqual(env['ANTHROPIC_API_KEY'], 'sk-ant-PROJECT')
        self.assertEqual(env['HOME'], '/tmp/cfg-home')
        self.assertFalse(env.get('CLAUDE_CODE_OAUTH_TOKEN'))
        self.assertFalse([v for v in env.values() if 'AMBIENT' in v or 'AGENT' in v], env)

    def test_no_credential_is_a_sentence_and_never_the_machines_own_login(self):
        for cred, word in (
            ({'auth_mode': 'subscription', 'oauth_token': ''}, 'subscription'),
            ({'auth_mode': 'api_key', 'anthropic_key': ''}, 'API key'),
            ({'auth_mode': 'subscription', 'oauth_token': 'tok'}, 'Claude CLI'),
        ):
            client = _Client()
            client.cred = {**cred, 'app_env': {}, 'setup_model': 'claude-sonnet-5-5'}
            cfg = config.Config(url='http://x', token='t', name='', workspace_root='/nonexistent')
            with mock.patch.object(setup_model, '_cli', return_value=None):
                payload = work.run_unit(
                    cfg, client, {**ROW, 'repo_path': tempfile.gettempdir()}, runtime=None,
                    local=True,
                )  # fmt: skip
            self.assertEqual(payload['error_kind'], 'not_ready')
            self.assertIn(word, payload['error'])

    def test_a_folder_that_is_gone_is_said_before_anything_runs(self):
        client = _Client()
        cfg = config.Config(url='http://x', token='t', name='', workspace_root='/nonexistent')
        payload = work.run_unit(
            cfg, client, {**ROW, 'repo_path': '/nonexistent/project'}, runtime=None, local=True
        )
        self.assertEqual(payload['error_kind'], 'not_ready')
        self.assertIn('/nonexistent/project', payload['error'])


class TestSetupLeavesTheFolderAsItWas(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.repo = make_repo(self)
        self.root = tempfile.mkdtemp(prefix='varic-local-root-')
        self.addCleanup(shutil.rmtree, self.root, True)
        self.cfg = config.Config(
            url='http://127.0.0.1:9', token='t', name='', workspace_root=self.root
        )

    def test_a_verified_run_with_a_live_service_changes_nothing_under_the_folder(self):
        seen = {'replies': []}

        def script(s):
            seen['root'] = s.shell.root
            for name, args in (
                ('write_file', {'path': '.env', 'content': 'PORT=1\n'}),
                ('write_file', {'path': 'ready.txt', 'content': 'ok'}),
                ('write_file', {'path': '.varic/SETUP.md', 'content': '# run\n'}),
                ('run', {'argv': ['git', 'status', '--short']}),
                ('run', {'argv': ['git', 'add', '-A']}),
                ('run', {'argv': ['sleep', '600'], 'background': True, 'name': 'web'}),
            ):
                if args.get('argv') == ['git', 'add', '-A'] and not sandbox.available():
                    continue
                seen['replies'].append((name, *s.shell.call(name, args)))
            return _VERIFIED

        def open_session(*, shell, on_round, **_kw):
            return _Session(script, shell, on_round)

        client = _Client()
        before = checksums(self.repo)
        head = _git(self.repo, 'rev-parse', 'HEAD').strip()
        done = {}
        with (
            mock.patch.object(work, 'FLUSH_S', 0.01),
            mock.patch.object(work, 'BEAT_S', 0.05),
            mock.patch.object(work, 'FAST_S', 0.02),
            mock.patch.object(conversation, 'open_session', side_effect=open_session),
            mock.patch.object(setup_model, '_cli', return_value='/pinned/claude'),
        ):
            self.addCleanup(client.stop.set)
            runner = threading.Thread(
                daemon=True,
                target=lambda: done.update(
                    payload=work.run_unit(
                        self.cfg,
                        client,
                        {**ROW, 'repo_path': self.repo, 'approve': ['git add -A']},
                        runtime=None,
                        local=True,
                    )
                ),
            )
            runner.start()
            self.assertTrue(wait_for(lambda: client.checkpoints, 30), seen)
            during = checksums(self.repo)
            added = sorted(set(during) - set(before))
            # Only git's own worktree note, if anything: a verified run rests by itself (R865),
            # so its teardown may already have removed the note by now.
            self.assertTrue(all(a.startswith('.git/worktrees') for a in added), added)
            self.assertEqual({k: during[k] for k in before}, before)
            # A verified run ends by itself (R865): no Stop, or a fast one beats the rest.
            runner.join(20)
            self.assertFalse(runner.is_alive())
            self.assertTrue(wait_for(lambda: not setup_unit_local.OPEN, 20), 'never torn down')

        after = checksums(self.repo)
        self.assertEqual(after, before)
        self.assertEqual(len(worktrees(self.repo)), 1)
        self.assertEqual(_git(self.repo, 'status', '--porcelain'), '')
        self.assertFalse([p for p in os.listdir(self.repo) if p.startswith('.varic')])
        self.assertEqual(os.listdir(os.path.join(self.root, 'setups')), [])

        if sandbox.available():
            add = next(r for r in seen['replies'] if r[0] == 'run' and r[2])
            self.assertIn('unable to create temporary file', add[1])
        # Verified: it rests by itself (R865), recorded as verified.
        self.assertEqual((done['payload']['ok'], done['payload']['verified']), (True, True))
        self.assertTrue(done['payload']['frame'].get('paused'))
        checkpoint = client.checkpoints[0]
        self.assertTrue(checkpoint['verified'])
        self.assertEqual(checkpoint['commit'], head)
        self.assertEqual(checkpoint['machine']['where'], 'this machine')
        self.assertFalse(os.path.realpath(seen['root']).startswith(self.repo))


class TestStopWaitsForWhatFollowsATeardown(unittest.TestCase):
    def test_the_note_is_gone_by_the_time_stop_returns(self):
        class Conv:
            torn = threading.Event()

            def quit(self):
                self.torn.set()

        conv, removed = Conv(), []

        def closer():
            conv.torn.wait()
            time.sleep(0.1)
            removed.append('note')

        thread = threading.Thread(target=closer, daemon=True)
        thread.start()
        with (
            mock.patch.dict(setup_unit_local.OPEN, {7: conv}, clear=True),
            mock.patch.dict(setup_unit_local.CLOSING, {7: thread}, clear=True),
            mock.patch.object(proctree, 'tree', return_value=([], [])),
            mock.patch.object(proctree, 'release'),
        ):
            local.stop()
        self.assertEqual(removed, ['note'])


class TestItEndsWithTheApp(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo(self)
        self.out = os.path.realpath(tempfile.mkdtemp(prefix='varic-local-out-'))
        self.addCleanup(shutil.rmtree, self.out, True)
        self.pids = []
        self.addCleanup(lambda: [self._kill(p) for p in self.pids])
        for name in ('home', 'tmp'):
            os.mkdir(os.path.join(self.out, name))
        self.env = {
            'PATH': os.environ['PATH'],
            'HOME': os.path.join(self.out, 'home'),
            'TMPDIR': os.path.join(self.out, 'tmp'),
            'LANG': 'en_US.UTF-8',
            'PYTHONPATH': SERVICES,
            'PYTHONUNBUFFERED': '1',
            'ANTHROPIC_API_KEY': 'sk-ant-AMBIENT',
            'CLAUDE_CODE_OAUTH_TOKEN': 'AMBIENT-oauth',
        }
        self.before = checksums(self.repo)

    @staticmethod
    def _kill(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass

    #: Zombie-aware: where nothing reaps an orphan it still answers `kill -0`.
    _alive = staticmethod(proctree._alive)

    def _start(self):
        self.log = open(os.path.join(self.out, 'log'), 'w+')
        self.addCleanup(self.log.close)
        agent = subprocess.Popen(
            [
                sys.executable,
                '-m',
                'proc_core.tether',
                'host_agent.local_harness',
                self.repo,
                self.out,
            ],
            stdin=subprocess.PIPE,
            stdout=self.log,
            stderr=subprocess.STDOUT,
            env=self.env,
            cwd=SERVICES,
        )
        self.addCleanup(lambda: (self._kill(agent.pid), agent.wait(), agent.stdin.close()))
        started = os.path.join(self.out, 'started')
        self.assertTrue(wait_for(lambda: os.path.exists(started), 40), self._log())
        with open(started) as fh:
            service, child = map(int, re.search(r'PIDS (\d+) (\d+)', fh.read()).groups())
        self.pids += [service, child]
        self.assertTrue(self._alive(service) and self._alive(child))
        self.assertEqual(len(worktrees(self.repo)), 2, 'the run works in its own worktree')
        return agent, service, child

    def _log(self):
        self.log.flush()
        with open(self.log.name) as fh:
            return fh.read()

    def _gone(self, agent, service, child, began, how):
        agent.wait(timeout=6)
        took = time.monotonic() - began
        self.assertTrue(wait_for(lambda: not (self._alive(service) or self._alive(child)), 2))
        self.assertLess(took, 4.0, f'{how}: {self._log()}')
        self.assertTrue(wait_for(lambda: len(worktrees(self.repo)) == 1, 2), worktrees(self.repo))
        self.assertEqual(checksums(self.repo), self.before)
        self.assertEqual(os.listdir(os.path.join(self.out, 'box', 'setups')), [])
        self.assertEqual(self._cli_homes(), [])

    def _cli_homes(self):
        return [n for n in os.listdir(self.env['TMPDIR']) if n.startswith('varic-claude-')]

    def test_sigterm_ends_the_agent_its_setup_service_and_that_services_own_child(self):
        agent, service, child = self._start()
        self.assertIn('ignoring ANTHROPIC_API_KEY, CLAUDE_CODE_OAUTH_TOKEN', self._log())
        began = time.monotonic()
        agent.send_signal(signal.SIGTERM)
        self._gone(agent, service, child, began, 'SIGTERM')

    def test_the_app_dying_ends_them_the_same_way(self):
        agent, service, child = self._start()
        began = time.monotonic()
        agent.stdin.close()
        self._gone(agent, service, child, began, 'tether closed')

    def test_a_killed_agents_worktree_is_removed_at_the_next_start(self):
        agent, service, child = self._start()
        agent.kill()
        agent.wait()
        self.assertEqual(len(worktrees(self.repo)), 2, 'a SIGKILL cleans nothing')
        self.assertEqual(len(self._cli_homes()), 1, "nor the home of the setup's CLI")
        subprocess.run(
            [
                sys.executable,
                '-c',
                'import sys; from host_agent import config, local; '
                "print(local.prune(config.Config(url='http://x', token='t', name='', "
                'workspace_root=sys.argv[1])))',
                os.path.join(self.out, 'box'),
            ],
            env=self.env,
            cwd=SERVICES,
            check=True,
            capture_output=True,
        )
        self.assertEqual(len(worktrees(self.repo)), 1)
        self.assertEqual(checksums(self.repo), self.before)
        self.assertEqual(os.listdir(os.path.join(self.out, 'box', 'setups')), [])
        self.assertEqual(self._cli_homes(), [])


if __name__ == '__main__':
    unittest.main()
