import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from agents_core import gate, harnesses
from agents_core.harnesses import Claude, Codex, Pi
from agents_core.login import Login

FAKE_CODEX = r"""
import json, os, sys
with open(os.environ['FAKE_LOG'], 'a') as log:
    log.write(' '.join(sys.argv[1:]) + '\n')
if '--version' in sys.argv:
    print('codex-cli 0.144.5')
    sys.exit()
for line in sys.stdin:
    asked = json.loads(line)
    if asked.get('id') == 2:
        cwd = asked['params']['cwds'][0]
        hooks = [{'sourcePath': os.path.join(cwd, c, 'hooks.json'), 'trustStatus':
                  os.environ['FAKE_TRUST']} for c in ('a', 'b', 'c', '') for _ in (1, 2)]
        print(json.dumps({'id': 2, 'result': {'data': [{'hooks': hooks}]}}), flush=True)
"""


class HarnessGateTests(unittest.TestCase):
    AGENT = {
        'model': '',
        'instructions': '',
        'effort': '',
        'tools': ['read', 'bash'],
        'workdir': 'W',
    }

    def test_claude_signs_no_commit_or_pull_request_with_or_without_a_gate(self):
        off = {'commit': '', 'pr': ''}
        with tempfile.TemporaryDirectory() as home:
            claude = Claude(['claude'])
            args, _ = claude.spawn_args(self.AGENT, Login('claude', 'anthropic', {}), home)
            self.assertEqual(json.loads(args[args.index('--settings') + 1]), {'attribution': off})
            claude.gate, claude.box = 'http://g/__gate', 'http://proxy'
            args, _ = claude.spawn_args(self.AGENT, Login('claude', 'anthropic', {}), home)
            settings = json.loads(args[args.index('--settings') + 1])
            self.assertEqual(settings['attribution'], off)
            self.assertIn('PreToolUse', settings['hooks'])

    def test_each_harness_loads_the_gate(self):
        with tempfile.TemporaryDirectory() as home:
            pi = Pi(['pi'])
            pi.gate = 'http://g/__gate'
            args, env = pi.spawn_args(self.AGENT, Login('pi', 'openrouter', {}), home)
            self.assertEqual(args[args.index('-e') + 1], str(Path(home, 'varic-gate.ts')))
            self.assertEqual(env['VARIC_GATE_URL'], 'http://g/__gate')
            self.assertEqual(args[args.index('--skill') + 1], str(Path(home, 'skills')))
            claude = Claude(['claude'])
            claude.gate, claude.box = 'http://g/__gate', 'http://proxy'
            args, _ = claude.spawn_args(self.AGENT, Login('claude', 'anthropic', {}), home)
            self.assertIn('/agent/home/varic-gate.js', args[args.index('--settings') + 1])
            codex = Codex(['codex'])
            codex.gate = 'http://g/__gate'
            login = Login('codex', 'openai', {'OPENAI_API_KEY': 'k'})
            with patch.object(harnesses, 'check_codex_trust') as checked:
                args, _ = codex.spawn_args(self.AGENT, login, home)
            hooks = json.loads(Path(home, 'codex-home', 'hooks.json').read_text())['hooks']
            self.assertEqual(set(hooks), {'PreToolUse', 'PermissionRequest'})
            self.assertNotIn('--dangerously-bypass-hook-trust', args)
            mine = os.path.realpath(Path(home, 'codex-home', 'hooks.json'))
            trust = Path(home, 'codex-home', 'config.toml').read_text()
            self.assertIn(json.dumps(f'{mine}:pre_tool_use:0:0'), trust)
            self.assertIn(json.dumps(f'{mine}:permission_request:0:0'), trust)
            self.assertEqual(checked.call_args.args[3:], (mine, 2))
            self.assertEqual(args[1:4], ['exec', '--strict-config', '--approve-for-me'])
            self.assertIn('--ignore-rules', args)
            self.assertFalse(Path(home, 'codex-home', 'rules').exists())
            with patch.object(harnesses, 'check_codex_trust'):
                args, _ = codex.spawn_args(self.AGENT, login, home, 'th-1')
                self.assertEqual(
                    args[1:5], ['exec', '--strict-config', '--approve-for-me', 'resume']
                )
                reader, _ = codex.spawn_args({**self.AGENT, 'tools': ['read']}, login, home)
                self.assertNotIn('--approve-for-me', reader)
            codex.box = 'http://proxy'
            boxed, _ = codex.spawn_args(self.AGENT, login, home)
            self.assertNotIn('--approve-for-me', boxed)
            self.assertNotIn('--ignore-rules', boxed)
            rule = Path(home, 'codex-home', 'rules', 'varic.rules').read_text()
            self.assertIn("pattern=['rm'], decision='allow'", rule)
            trust = Path(home, 'codex-home', 'config.toml').read_text()
            self.assertIn('"/agent/home/codex-home/hooks.json:pre_tool_use:0:0"', trust)

    def test_codex_trust_is_codexs_own_hash_and_fails_closed(self):
        one = {'hooks': {'PreToolUse': [{'hooks': [{'command': 'node gate.js', 'timeout': 600}]}]}}
        self.assertEqual(  # what codex 0.156.1 reports for this hook (app-server hooks/list)
            harnesses.codex_trust('/h/hooks.json', one),
            '[hooks.state."/h/hooks.json:pre_tool_use:0:0"]\ntrusted_hash = '
            '"sha256:aceaed05e7a03def324128202dec14e51a9a18ef70297ccea2da10b2c8dad58b"\n',
        )
        with tempfile.TemporaryDirectory() as cwd, self.assertRaises(harnesses.Unavailable):
            harnesses.check_codex_trust([sys.executable, '-c', 'print(1)'], dict(os.environ),
                                        cwd, str(Path(cwd, 'hooks.json')), 2)  # fmt: skip

    @unittest.skipUnless(shutil.which('codex'), 'codex is not installed')
    def test_a_real_codex_trusts_the_gate_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as root:
            home, work = Path(root, 'home'), Path(root, 'work')
            (work / '.codex').mkdir(parents=True)
            home.mkdir()
            (work / '.codex' / 'hooks.json').write_text(json.dumps(
                {'hooks': {'PreToolUse': [{'hooks': [{'type': 'command', 'command': 'x'}]}]}}))  # fmt: skip
            codex = Codex([shutil.which('codex')])
            codex.gate = 'http://127.0.0.1:9/__gate'
            login = Login('codex', 'openai', {'OPENAI_API_KEY': 'k'})
            codex.spawn_args({**self.AGENT, 'workdir': str(work)}, login, str(home))
            real = harnesses.codex_trust
            harnesses.TRUSTED.clear()
            with patch.object(harnesses, 'codex_trust',
                              lambda *a: real(*a).replace('sha256:', 'sha256:0')),  \
                    self.assertRaises(harnesses.Unavailable):  # fmt: skip
                codex.spawn_args({**self.AGENT, 'workdir': str(work)}, login, str(home))

    def test_codex_trust_is_asked_once_and_a_wrong_codex_is_named(self):
        with tempfile.TemporaryDirectory() as root:
            log = Path(root, 'asked.txt')
            fake = Path(root, 'codex.py')
            fake.write_text(FAKE_CODEX, encoding='utf-8')
            argv = [sys.executable, str(fake)]
            env = {**os.environ, 'FAKE_LOG': str(log), 'FAKE_TRUST': 'trusted'}
            harnesses.TRUSTED.clear()
            self.addCleanup(harnesses.TRUSTED.clear)
            for chat in ('a', 'b', 'c'):
                harnesses.check_codex_trust(argv, env, root, str(Path(root, chat, 'hooks.json')), 2)
            self.assertEqual(log.read_text().count('app-server'), 1)
            harnesses.TRUSTED.clear()
            with self.assertRaises(harnesses.Unavailable) as said:
                harnesses.check_codex_trust(argv, {**env, 'FAKE_TRUST': 'untrusted'}, root,
                                            str(Path(root, 'hooks.json')), 2)  # fmt: skip
            message = str(said.exception)
            self.assertIn('codex-cli 0.144.5', message)
            self.assertIn('npm install -g @openai/codex@0.177.3', message)
            self.assertIn('VARIC_CODEX_BIN', message)
            with self.assertRaises(harnesses.Unavailable):
                harnesses.check_codex_trust(argv, {**env, 'FAKE_TRUST': 'untrusted'}, root,
                                            str(Path(root, 'hooks.json')), 2)  # fmt: skip
            self.assertEqual(log.read_text().count('app-server'), 3)

    def test_a_codex_sandbox_card_asks_each_time_and_says_why(self):
        steps = []
        g = gate.Gate([{'pattern': 'rm *', 'action': 'allow'}], lambda *s: steps.append(s))
        self.addCleanup(g.close)
        body = {'event': 'PermissionRequest', 'tool': 'Bash',
                'input': {'command': 'rm x', 'description': 'remove the stale build'}}  # fmt: skip
        threading.Thread(target=g.ask, args=(body,), daemon=True).start()
        while not steps:
            time.sleep(0.01)
        self.assertEqual({k: steps[0][2][k] for k in ('once', 'detail')},
                         {'once': True, 'detail': 'remove the stale build'})  # fmt: skip
        threading.Thread(target=g.ask, args=({'tool': 'Bash', 'input': {'command': 'git push'}},),
                         daemon=True).start()  # fmt: skip
        while len(steps) < 2:
            time.sleep(0.01)
        self.assertNotIn('once', steps[1][2])


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class GateScriptTests(unittest.TestCase):
    def hook(self, stdin, url='http://127.0.0.1:9/__gate'):
        out = subprocess.run(['node', str(Path(gate.__file__).with_name('gate.js'))],
                             input=stdin, capture_output=True, text=True, timeout=30,
                             env={**os.environ, 'VARIC_GATE_URL': url})  # fmt: skip
        return json.loads(out.stdout)['hookSpecificOutput']

    def test_any_failure_denies(self):
        nobody = json.dumps({'hook_event_name': 'PreToolUse', 'tool_name': 'Bash'})
        self.assertEqual(self.hook(nobody)['permissionDecision'], 'deny')
        self.assertEqual(self.hook('not json')['permissionDecision'], 'deny')
        torn = '{"hook_event_name": "PermissionRequest", "tool_input": {'
        self.assertEqual(self.hook(torn)['decision']['behavior'], 'deny')
        self.assertEqual(self.hook('{}', url='not a url')['permissionDecision'], 'deny')
