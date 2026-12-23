import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

from agents_core import gate, proxy, rules, varic_tools
from agents_core.harnesses import Claude, Codex, Pi
from agents_core.login import Login

AGENT = {'model': '', 'instructions': '', 'effort': '', 'tools': ['read'], 'workdir': 'W'}
URL = 'http://127.0.0.1:9/tok/__tools'


def ask(token, body):
    req = urllib.request.Request(f'http://127.0.0.1:{proxy.port()}/{token}/__tools',
                                 data=json.dumps(body).encode(), method='POST')  # fmt: skip
    return json.loads(urllib.request.urlopen(req, timeout=10).read())


class VaricToolsTests(unittest.TestCase):
    def setUp(self):
        self.home, self.steps = tempfile.mkdtemp(), []
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)

    def test_the_chats_group_offers_search_chats(self):
        self.assertEqual(varic_tools.names(['chats']), ['search_chats'])

    def test_the_web_group_is_search_and_fetch(self):
        self.assertEqual(varic_tools.names(['web']), ['web_search', 'web_fetch'])

    def test_the_build_report_group_is_report_results_with_an_outcome_per_mark(self):
        self.assertEqual(varic_tools.names(['build_report']), ['report_results'])
        (tool,) = varic_tools.GROUPS['build_report']
        row = tool['input_schema']['properties']['results']['items']
        self.assertEqual(row['required'], ['key', 'outcome'])
        self.assertEqual(
            row['properties']['outcome']['enum'], ['placed', 'could_not_place', 'noted']
        )

    def test_a_group_this_box_does_not_know_is_offered_as_nothing(self):
        self.assertEqual(varic_tools.names(['github', 'from-a-newer-server']), ['github'])
        varic_tools.write_tools(self.home, ['from-a-newer-server'])
        self.assertEqual(json.loads(Path(self.home, 'varic-tools.json').read_text()), [])

    def test_each_harness_gets_only_the_turns_groups(self):
        login = Login('pi', 'openai', {})
        pi = Pi(['pi'])
        args, _ = pi.spawn_args(AGENT, login, self.home)
        self.assertNotIn('slack_post', ' '.join(args))
        pi.tools_url, pi.tool_groups = URL, ('slack', 'github')
        args, env = pi.spawn_args(AGENT, login, self.home)
        self.assertEqual(env['VARIC_TOOLS_URL'], URL)
        self.assertIn(str(Path(self.home, 'varic-tools.ts')), args)
        self.assertTrue({'slack_post', 'github'} <= set(args[args.index('--tools') + 1].split(',')))
        self.assertEqual(
            [t['name'] for t in json.loads(Path(self.home, 'varic-tools.json').read_text())],
            varic_tools.names(['slack', 'github']),
        )

        claude = Claude(['claude'])
        claude.tools_url, claude.tool_groups = URL, ('github',)
        args, env = claude.spawn_args(AGENT, Login('claude', 'anthropic', {}), self.home)
        mcp = json.loads(args[args.index('--mcp-config') + 1])['mcpServers']['varic']
        self.assertEqual((mcp['command'], mcp['env']), ('node', {'VARIC_TOOLS_URL': URL}))
        self.assertIn('--strict-mcp-config', args)
        self.assertEqual(env['MCP_CONNECTION_NONBLOCKING'], '0')  # its first call has the tools

        codex = Codex(['codex'])
        codex.tools_url, codex.tool_groups = URL, ('slack',)
        with patch('agents_core.harnesses.check_codex_trust'):
            args, _ = codex.spawn_args(AGENT, Login('codex', 'openai', {}), self.home)
        self.assertIn(f'mcp_servers.varic.env.VARIC_TOOLS_URL="{URL}"', args)
        self.assertIn('mcp_servers.varic.startup_timeout_sec=60', args)

    def turn(self, handler):
        g = gate.Gate([], lambda *step: self.steps.append(step))
        self.addCleanup(g.close)
        varic_tools.HANDLERS[g.token] = handler
        self.addCleanup(varic_tools.HANDLERS.clear)
        return g

    def test_the_proxy_answers_for_a_live_turn_only(self):
        live = self.turn(lambda tool, args: f'{tool} {args["x"]}').token
        broken = self.turn(lambda tool, args: 1 / 0).token
        self.assertEqual(
            ask(live, {'tool': 'slack_post', 'input': {'x': 1}}), {'text': 'slack_post 1'}
        )
        self.assertEqual(ask('gone', {'tool': 'slack_post'}), {'error': 'This turn has ended.'})
        self.assertIn('division', ask(broken, {'tool': 'slack_post'})['error'])

    def waits(self, g, call):
        t = threading.Thread(target=call)
        t.start()
        while not g.pending:
            t.join(0.05)
        return t

    def test_a_write_that_skips_the_hook_still_asks(self):
        ran, answer = [], {}
        g = self.turn(lambda tool, args: ran.append(args) or 'done')
        write = {'method': 'DELETE', 'path': '/git/refs/heads/main'}
        t = self.waits(g, lambda: answer.update(ask(g.token, {'tool': 'github', 'input': write})))
        self.assertEqual(ran, [])
        g.resolve(next(iter(g.pending)), 'deny')
        t.join()
        self.assertEqual((ran, answer['error']), ([], 'The person said no. Do not retry it.'))

    def test_a_call_the_hook_allowed_runs_once_without_a_second_card(self):
        g = self.turn(lambda tool, args: 'done')
        write = {'method': 'POST', 'path': '/issues', 'body': {'title': 'x'}}
        t = self.waits(g, lambda: g.ask({'tool': 'mcp__varic__github', 'input': write}))
        g.resolve(next(iter(g.pending)), 'allow')
        t.join()
        self.assertEqual(ask(g.token, {'tool': 'github', 'input': write}), {'text': 'done'})
        self.assertEqual(len([s for s in self.steps if s[0] == 'approval']), 1)
        self.assertNotIn(gate.call_key('github', write), g.cleared)

    def test_a_call_waiting_on_the_person_is_asked_again_never_held_open(self):
        g = self.turn(lambda tool, args: 'scheduled')
        repeat = {'when': 'every 10m', 'prompt': 'x'}
        with patch.object(gate, 'POLL_S', 0.1):
            first = ask(g.token, {'tool': 'schedule_run', 'input': repeat})
            self.assertEqual(set(first), {'wait'})
            g.resolve(first['wait'], 'allow')
            self.assertEqual(ask(g.token, {'tool': 'schedule_run', 'input': repeat, 'wait': first['wait']}),
                             {'text': 'scheduled'})  # fmt: skip
        self.assertEqual(len([s for s in self.steps if s[0] == 'approval']), 1)

    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_the_mcp_server_lists_and_calls_through_the_proxy(self):
        t1 = self.turn(lambda tool, args: f'ran {tool} with {args}').token
        varic_tools.write_tools(self.home, ['slack'])
        script = shutil.copy(Path(varic_tools.__file__).with_name('varic-tools-mcp.js'), self.home)
        msgs = [{'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': 'x'}},
                {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
                {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
                 'params': {'name': 'slack_react', 'arguments': {'emoji': 'eyes'}}}]  # fmt: skip
        env = {**os.environ, 'VARIC_TOOLS_URL': f'http://127.0.0.1:{proxy.port()}/{t1}/__tools'}
        p = subprocess.Popen(['node', script], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env,
                             text=True)  # fmt: skip
        for m in msgs:
            p.stdin.write(json.dumps(m) + '\n')
        p.stdin.flush()
        out = [json.loads(p.stdout.readline()) for _ in range(3)]
        p.stdin.close()
        p.kill()
        p.wait()
        p.stdout.close()
        self.assertEqual(out[0]['result']['serverInfo']['name'], 'varic')
        self.assertEqual(
            [t['name'] for t in out[1]['result']['tools']], varic_tools.names(['slack'])
        )
        self.assertEqual(
            out[2]['result']['content'][0]['text'], "ran slack_react with {'emoji': 'eyes'}"
        )

    def test_github_reads_run_and_writes_ask(self):
        self.assertEqual(
            rules.decide([], 'mcp__varic__github', {'path': '/pulls?state=open'})[0], 'allow'
        )
        for name in ('github', 'varic.github', 'mcp__varic__github'):
            action, why, _ = rules.decide([], name, {'method': 'POST', 'path': '/pulls'})
            self.assertEqual((action, why), ('ask', 'changes something on GitHub'))

    def test_starting_a_watch_asks_and_stopping_one_does_not(self):
        action, why, _ = rules.decide(
            [], 'mcp__varic__slack_watch', {'job': 'errors', 'channel': '#errors'}
        )
        self.assertEqual((action, why), ('ask', 'starts reading every message in a channel'))
        self.assertEqual(rules.decide([], 'slack_unwatch', {})[0], 'allow')
