"""A `plain` turn (the rulebook scan): the named read tools and nothing else.

Run: PYTHONPATH=services python -m unittest agents_core.tests.test_agents_harness_plain -v
"""

import tempfile
import unittest

from agents_core.harnesses import Claude, Codex, Pi
from agents_core.login import Login
from agents_core.routing import READ_ONLY

AGENT = {'model': 'm', 'instructions': '', 'effort': '', 'tools': list(READ_ONLY),
         'network': False, 'workdir': '.', 'plain': True}  # fmt: skip


class PlainTurnTests(unittest.TestCase):
    def test_claude_gets_the_read_tools_alone_and_nothing_the_repo_configures(self):
        login = Login('claude', 'anthropic', {})
        with tempfile.TemporaryDirectory() as home:
            args, _ = Claude(['claude']).spawn_args(AGENT, login, home)
            self.assertEqual(args[args.index('--tools') + 1], 'Glob,Grep,Read')
            self.assertIn('--strict-mcp-config', args)
            self.assertEqual(args[args.index('--setting-sources') + 1], 'user')
            usual, _ = Claude(['claude']).spawn_args({**AGENT, 'plain': False}, login, home)
            self.assertIn('Skill', usual[usual.index('--tools') + 1].split(','))
            self.assertNotIn('--setting-sources', usual)

    def test_pi_gets_the_read_tools_alone(self):
        login = Login('pi', 'openrouter', {'OPENROUTER_API_KEY': 'k'})
        with tempfile.TemporaryDirectory() as home:
            args, _ = Pi(['pi']).spawn_args(AGENT, login, home)
            self.assertEqual(args[args.index('--tools') + 1], 'read,ls,find,grep')
            self.assertNotIn('builtin:codemode', args)
            self.assertIn('-ne', args)

    def test_codex_runs_in_its_read_only_sandbox(self):
        login = Login('codex', 'openai', {}, files={'auth.json': '{}'})
        with tempfile.TemporaryDirectory() as home:
            args, _ = Codex(['codex']).spawn_args(AGENT, login, home)
            said = ' '.join(args)
            self.assertIn('sandbox_mode="read-only"', said)
            self.assertNotIn('workspace-write', said)
            self.assertNotIn('danger-full-access', said)


if __name__ == '__main__':
    unittest.main()
