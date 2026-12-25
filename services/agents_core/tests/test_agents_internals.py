import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from agents_core import gate, internals, memory, sandbox, turn
from agents_core.harnesses import Pi
from agents_core.login import Login

FAKE = [sys.executable, str(Path(__file__).with_name('agents_fake_pi.py'))]
H = sandbox.HOME


HOST_HOME = '/host/chats/1'
CODEX_ENV = {'HOME': HOST_HOME, 'CODEX_HOME': f'{HOST_HOME}/codex-home'}
SHOT = f'{H}/browser-{"ab12" * 8}/screenshot-x.png'


def box_walls(workdir='/host/repo', mount=None, env=None):
    agent = {'workdir': workdir, 'mount': mount, 'memory': '/host/mem'}
    return internals.walls(agent, HOST_HOME, env or {'CLAUDE_CONFIG_DIR': HOST_HOME}, boxed=True)


class BoxWallTests(unittest.TestCase):
    def setUp(self):
        self.w = box_walls()

    def denied(self, tool, args):
        return self.w.deny(tool, args)

    def test_a_file_tool_on_the_harness_home_is_denied(self):
        for tool, args in (
            ('read', {'path': f'{H}/auth.json'}),
            ('Read', {'file_path': f'{H}/varic-gate.js'}),
            ('ls', {'path': H}),
            ('Write', {'file_path': f'{H}/models.json'}),
            ('Read', {'file_path': '../../agent/home/auth.json'}),
            ('Read', {'file_path': f'{sandbox.WORK}/../../agent/home/sessions/a.jsonl'}),
            ('Glob', {'pattern': f'{H}/**/*.json'}),
            ('Glob', {'pattern': '*.ts', 'path': H}),
            ('Grep', {'pattern': 'x', 'glob': f'{H}/*.json'}),
            ('find', {'pattern': f'{H}/*'}),
            ('grep', {'pattern': 'x', 'path': f'{H}/codex-home'}),
        ):
            with self.subTest(tool=tool, args=args):
                self.assertTrue(self.denied(tool, args))

    def test_a_file_tool_outside_the_harness_home_is_open(self):
        for tool, args in (
            ('Read', {'file_path': '/usr/lib/python3/site-packages/requests/api.py'}),
            ('Read', {'file_path': '/etc/os-release'}),
            ('Read', {'file_path': '/agent'}),
            ('ls', {'path': '/'}),
            ('Glob', {'pattern': '/agent/**/*.json'}),
            ('Grep', {'pattern': 'x', 'path': '/agent'}),
            ('Grep', {'pattern': 'def get', 'path': '/usr/lib/python3/site-packages'}),
        ):
            with self.subTest(tool=tool, args=args):
                self.assertFalse(self.denied(tool, args))

    def test_the_project_memory_skills_files_and_tmp_are_open(self):
        for path in (
            'src/app.py',
            f'{sandbox.WORK}/README.md',
            f'{sandbox.WORK}/.repos/other/a.py',
            f'{memory.MEM}/MEMORY.md',
            f'{H}/skills/deploy/SKILL.md',
            f'{H}/codex-home/skills/agent/x/SKILL.md',
            f'{H}/files/report.csv',
            '/tmp/out.txt',
        ):
            with self.subTest(path=path):
                self.assertFalse(self.denied('Read', {'file_path': path}))
        self.assertFalse(self.denied('Glob', {'pattern': '**/*.py'}))
        self.assertFalse(self.denied('Grep', {'pattern': '/agent/home', 'path': 'src'}))

    def test_codex_own_skills_beside_its_config_stay_hidden(self):
        self.assertTrue(self.denied('Read', {'file_path': f'{H}/codex-home/config.toml'}))
        self.assertTrue(self.denied('Read', {'file_path': f'{H}/codex-home/skills/.system/a'}))

    def test_a_command_naming_the_harness_home_is_denied(self):
        for cmd in (
            f'cat {H}/auth.json',
            f'ls -la {H}',
            f'cd {H} && cat models.json',
            'cat ../../agent/home/varic-tools.json',
            f'dd if={H}/auth.json of=/tmp/a',
            f'tar -czf /tmp/x.tgz --directory={H} .',
            f'H={H}; cat $H/auth.json',
            'cat $CLAUDE_CONFIG_DIR/auth.json',
            'cd ${CLAUDE_CONFIG_DIR} && cat auth.json',
            'cat ${PI_CODING_AGENT_DIR}/models.json',
            'ls $CODEX_HOME',
            f'cat {H}/browser-x/../auth.json',
        ):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.denied('bash', {'command': cmd}))

    def test_a_command_on_the_project_or_the_system_is_open(self):
        for cmd in (
            'ls -la',
            'cat src/app.py',
            f'ls {sandbox.WORK}',
            '/usr/bin/python3 -V',
            'pytest -q > /tmp/out.txt',
            'grep -r /agent/home src',
            f'cat {H}/files/a.txt',
            f'cat {SHOT}',
            'export PATH="$HOME/.local/bin:$PATH"',
            'pip install --user x && ~/.local/bin/x',
            'cd ~ && ls',
            'cd && ls',
            'cd $HOME; ls',
            'make PREFIX=/tmp/out install',
            'cat /etc/os-release',
            'ls /agent',
            'find / -name auth.json',
            'grep -r key /',
            f'cd {sandbox.WORK}/src && ls',
        ):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.denied('bash', {'command': cmd}))

    def test_a_patch_on_the_harness_home_is_denied(self):
        patch = f'*** Begin Patch\n*** Add File: {H}/varic-gate.ts\n+x\n*** End Patch'
        self.assertTrue(self.denied('apply_patch', {'input': patch}))
        ok = '*** Begin Patch\n*** Add File: src/a.py\n+x\n*** End Patch'
        self.assertFalse(self.denied('apply_patch', {'input': ok}))

    def test_a_worktree_inside_the_mount_works_from_its_box_path(self):
        w = box_walls('/host/repo/wt/one', mount='/host/repo')
        self.assertEqual(w.cwd, f'{sandbox.WORK}/wt/one')
        self.assertFalse(w.deny('Read', {'file_path': 'a.py'}))
        self.assertTrue(w.deny('Read', {'file_path': '../../../../agent/home/auth.json'}))

    def test_claude_s_saved_tool_results_stay_readable(self):
        path = f'{H}/projects/-work-app/abc/tool-results/t1.txt'
        self.assertFalse(self.denied('Read', {'file_path': path}))

    def test_the_browser_s_screenshots_and_downloads_stay_readable(self):
        self.assertFalse(self.denied('Read', {'file_path': SHOT}))
        self.assertFalse(self.denied('read', {'path': SHOT}))
        self.assertFalse(self.denied('Read', {'file_path': f'{H}/browser-{"0" * 32}/report.pdf'}))
        for path in (
            f'{H}/browser-x/../auth.json',
            f'{H}/browser-x/a.png',
            f'{H}/browser-{"0" * 32}x/a',
        ):
            with self.subTest(path=path):
                self.assertTrue(self.denied('Read', {'file_path': path}))

    def test_codex_s_home_is_its_harness_home_so_tilde_stays_hidden(self):
        w = box_walls(env=CODEX_ENV)
        for cmd in ('cat ~/auth.json', 'cat $HOME/models.json', 'cd ~ && cat auth.json',
                    'cd && cat auth.json', 'cd $HOME; cat varic-tools.json', 'cat ${HOME}/auth.json',
                    'cat $CODEX_HOME/config.toml'):  # fmt: skip
            with self.subTest(cmd=cmd):
                self.assertTrue(w.deny('bash', {'command': cmd}))
        self.assertFalse(w.deny('bash', {'command': 'cd /tmp && ls'}))

    def test_varic_tools_and_containers_are_not_file_calls(self):
        self.assertFalse(self.denied('codemode', {'code': f'read("{H}/auth.json")'}))
        self.assertFalse(self.denied('mcp__varic__github', {'path': '/repos/a/b'}))


class HostWallTests(unittest.TestCase):
    def test_the_agent_home_is_denied_and_the_rest_left_to_the_ask(self):
        with tempfile.TemporaryDirectory() as root:
            home, work = Path(root, 'chats', '1'), Path(root, 'work')
            mem = Path(root, 'mem')
            for p in (home / 'files', work, mem):
                p.mkdir(parents=True)
            agent = {'workdir': str(work), 'memory': str(mem)}
            w = internals.walls(agent, str(home), {'CLAUDE_CONFIG_DIR': str(home)}, boxed=False)
            self.assertTrue(w.deny('Read', {'file_path': str(home / 'auth.json')}))
            self.assertTrue(w.deny('bash', {'command': f'cat {home}/models.json'}))
            self.assertFalse(w.deny('Read', {'file_path': str(home / 'files' / 'a.txt')}))
            self.assertFalse(w.deny('Read', {'file_path': str(mem / 'MEMORY.md')}))
            self.assertFalse(w.deny('Read', {'file_path': 'a.py'}))
            self.assertFalse(w.deny('Read', {'file_path': os.path.join(root, 'elsewhere.txt')}))

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.home, self.work = self.root / 'agents' / 'a' / 'chats' / '1', self.root / 'work'
        for p in (self.home, self.work):
            p.mkdir(parents=True)
        agent = {'workdir': str(self.work)}
        self.w = internals.walls(
            agent, str(self.home), {'CLAUDE_CONFIG_DIR': str(self.home)}, False
        )

    def test_a_path_in_the_home_is_denied(self):
        home = self.home
        for tool, args in (
            ('Read', {'file_path': str(home / 'auth.json')}),
            ('Glob', {'pattern': f'{home}/**/*.json'}),
            ('bash', {'command': f'cat {home}/*.json'}),
            ('bash', {'command': f'tar -czf /tmp/x.tgz --directory={home} .'}),
            ('bash', {'command': 'cat "$CLAUDE_CONFIG_DIR/auth.json"'}),
        ):
            with self.subTest(tool=tool, args=args):
                self.assertTrue(self.w.deny(tool, args))

    def test_a_folder_holding_the_home_is_left_to_the_ask(self):
        root, parent = self.root, self.home.parent
        for tool, args in (
            ('Grep', {'pattern': 'sk-or', 'path': str(root / 'agents' / 'a')}),
            ('Glob', {'pattern': '*.json', 'path': str(parent)}),
            ('Glob', {'pattern': f'{parent}/**/auth.json'}),
            ('bash', {'command': f'grep -r key {root}'}),
            ('bash', {'command': f'find {root} -name auth.json'}),
            ('bash', {'command': f'cat {parent}/*/models.json'}),
            ('bash', {'command': f'ls {root}'}),
            ('bash', {'command': f'ls -ltr {root}'}),
            ('bash', {'command': f'cat {root}/notes.txt'}),
            ('ls', {'path': str(root)}),
            ('Grep', {'pattern': 'x', 'path': str(self.work)}),
            ('Glob', {'pattern': '**/*.py'}),
            ('bash', {'command': f'grep -r key {self.work}'}),
            ('bash', {'command': 'rg TODO src'}),
            ('bash', {'command': f'grep {root} src/a.py'}),
        ):
            with self.subTest(tool=tool, args=args):
                self.assertFalse(self.w.deny(tool, args))


class BoxLayoutTests(unittest.TestCase):
    """The walls open what Box.wrap binds into the box, and hide the harness home it binds."""

    def test_every_folder_the_box_binds_but_the_harness_home_is_open(self):
        rt = SimpleNamespace(bin='podman', name='podman')
        box = sandbox.Box(rt, 'tag', 'tok', None, 'http://relay', 'net', False)
        agent = {'workdir': '/host/repo/wt', 'mount': '/host/repo', 'memory': '/host/mem',
                 'tools': ['read']}  # fmt: skip
        with mock.patch.object(sandbox, '_git_config', return_value=''):
            argv, _ = box.wrap(['pi'], {}, agent, HOST_HOME, 'n')
        targets = [
            v.split('target=')[1].split(',')[0]
            for f, v in zip(argv, argv[1:], strict=False)
            if f == '--mount'
        ]
        w = internals.walls(agent, HOST_HOME, {}, boxed=True)
        self.assertIn(H, targets)
        self.assertEqual(w.cwd, argv[argv.index('--workdir') + 1])
        for target in targets:
            with self.subTest(target=target):
                self.assertEqual(w.deny('Read', {'file_path': f'{target}/a'}), target == H)

    def test_the_box_home_the_walls_check_is_the_one_wrap_sets(self):
        rt = SimpleNamespace(bin='podman', name='podman')
        box = sandbox.Box(rt, 'tag', 'tok', None, 'http://relay', 'net', False)
        agent = {'workdir': '/host/repo', 'tools': ['read']}
        for env, inside in (({'HOME': '/Users/me'}, sandbox.TMP_HOME), (CODEX_ENV, H)):
            with mock.patch.object(sandbox, '_git_config', return_value=''):
                argv, _ = box.wrap(['x'], env, agent, HOST_HOME, 'n')
            pairs = [argv[i + 1] for i, a in enumerate(argv) if a == '--env']
            self.assertIn(f'HOME={inside}', pairs)
            self.assertEqual(internals.walls(agent, HOST_HOME, env, True).names['HOME'], inside)


class GateDenyTests(unittest.TestCase):
    def setUp(self):
        self.steps = []
        self.gate = gate.Gate([], lambda *s: self.steps.append(s))
        self.addCleanup(self.gate.close)
        self.gate.walls = box_walls()

    def test_the_harness_home_is_denied_before_allow_all_and_the_decision_model(self):
        self.gate.allow_all = True
        self.gate.auto = lambda tool, text: 1.0
        said = self.gate.ask({'tool': 'Read', 'input': {'file_path': f'{H}/auth.json'}})
        self.assertEqual(said, {'decision': 'deny', 'reason': internals.KEPT})
        self.assertEqual([s for s in self.steps if s[0] == 'approval'], [])

    def test_an_allow_rule_does_not_open_the_harness_home(self):
        self.gate.rules = [{'pattern': 'read', 'action': 'allow'}]
        said = self.gate.ask({'tool': 'read', 'input': {'path': f'{H}/models.json'}})
        self.assertEqual(said['decision'], 'deny')

    def test_a_project_read_is_still_allowed(self):
        said = self.gate.ask({'tool': 'Read', 'input': {'file_path': 'src/app.py'}})
        self.assertEqual(said, {'decision': 'allow'})


def sink():
    return SimpleNamespace(step=lambda *a: None, live=lambda t: None, cancelled=lambda: True,
                           started=lambda h, p: None, waiting=lambda: False)  # fmt: skip


class TurnWiringTests(unittest.TestCase):
    def test_a_boxed_turn_hands_its_gate_the_box_walls(self):
        g = gate.Gate([], lambda *s: None)
        self.addCleanup(g.close)
        login = Login('pi', 'openrouter', {'OPENROUTER_API_KEY': 'test-key'})
        box = mock.Mock(login=login, token='sandbox-token', rt=SimpleNamespace(name='docker'))
        box.wrap.return_value = ([], {})
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            agent = {'workdir': work, 'tools': ['read'], 'effort': '', 'model': '',
                     'instructions': ''}  # fmt: skip
            with (
                mock.patch.object(turn.sandbox, 'open_box', return_value=box),
                mock.patch.object(turn, 'Proc'),
                mock.patch.object(turn.proxy, 'url', return_value='http://proxy'),
            ):
                turn.run(agent, 'Hello', login, Pi(), home, sink(), gate=g.token)
        self.assertEqual(g.walls.cwd, sandbox.WORK)
        self.assertTrue(g.walls.deny('Read', {'file_path': f'{H}/auth.json'}))
        self.assertIsNone(g.folder)

    def test_a_host_turn_hands_its_gate_the_host_walls(self):
        g = gate.Gate([], lambda *s: None)
        self.addCleanup(g.close)
        login = Login('pi', 'openrouter', {'OPENROUTER_API_KEY': 'sk-or-real-key-42'})
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            home, work = Path(root, 'home'), Path(root, 'work')
            home.mkdir(), work.mkdir()
            agent = {'workdir': str(work), 'instructions': '', 'model': 'fake', 'effort': '',
                     'tools': ['read']}  # fmt: skip
            turn.run(agent, 'read', login, Pi(FAKE), str(home), sink(), gate=g.token)
            self.assertTrue(g.walls.deny('Read', {'file_path': str(home / 'auth.json')}))
        self.assertEqual(g.folder, str(work))


if __name__ == '__main__':
    unittest.main()
