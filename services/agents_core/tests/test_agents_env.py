"""What a workstream's app starts with: the person's own env files, copied into the chat's
worktree and never into a commit, and the project's variables, beside the harness's own.

python3 -m unittest agents_core.tests.test_agents_env -v
"""

import os
import shutil
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from agents_core import app_env, sandbox, turn, worktree_git, worktrees
from agents_core.harnesses import Pi
from agents_core.login import from_key

from . import test_agents_sandbox as boxes
from .test_agents_worktrees_hooks import git

AGENT, KEY = boxes.AGENT, boxes.KEY
SECRET = 'FIREBASE=throwaway-value\n'


class EnvFiles(unittest.TestCase):
    def setUp(self):
        self.repo = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.repo, True)
        git(self.repo, 'init', '-q')
        self.put('.gitignore', '.env*\n!.env.shared\nnode_modules/\ndist/\n')
        self.put('.env.shared', 'FROM=branch\n')
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-qm', 'base')
        self.put('.env.local', SECRET)
        self.tree = worktrees.enter(self.repo, '5-1', boxed=False)

    def put(self, name, text, root=None):
        path = (root or self.repo) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def bring(self):
        return worktrees.envs(self.repo, self.tree, boxed=False)

    def step(self):
        return worktrees.step(self.repo, self.tree, 'step', boxed=False)

    def history(self):
        return git(self.tree, 'log', '-p', '--format=%s', 'HEAD').stdout

    def test_only_ignored_env_files_at_the_top_are_copied(self):
        for name in ('.env', 'node_modules/x.js', 'dist/.env', 'web/.env', '.env.d/x', 'notes.env'):
            self.put(name, 'x')
        self.assertEqual(self.bring(), ['.env', '.env.local'])
        self.assertEqual((self.tree / '.env.local').read_text(), SECRET)
        for name in ('node_modules', 'dist', 'web', '.env.d', 'notes.env'):
            self.assertFalse((self.tree / name).exists(), name)

    def test_the_branchs_own_file_is_never_overwritten(self):
        self.put('.env.shared', 'FROM=mine\n')
        self.put('.env.local', 'on the branch\n', self.tree)
        git(self.tree, 'add', '-f', '.env.local')
        git(self.tree, 'commit', '-qm', 'committed env')
        self.assertEqual(self.bring(), [])
        self.assertEqual((self.tree / '.env.shared').read_text(), 'FROM=branch\n')
        self.assertEqual((self.tree / '.env.local').read_text(), 'on the branch\n')

    def test_an_edit_in_the_project_folder_comes_along_and_the_chats_own_edit_stays(self):
        self.bring()
        self.assertEqual(self.bring(), [])
        self.put('.env.local', 'NEW=1\n')
        self.assertEqual(self.bring(), ['.env.local'])
        self.put('.env.local', 'CHAT=1\n', self.tree)
        self.put('.env.local', 'NEW=2\n')
        self.assertEqual(self.bring(), [])
        self.assertEqual((self.tree / '.env.local').read_text(), 'CHAT=1\n')

    def test_a_link_is_not_followed(self):
        os.symlink('/etc/hosts', self.repo / '.env')
        self.assertEqual(self.bring(), ['.env.local'])

    def test_no_step_holds_a_copy_added_by_hand_by_force_or_no_longer_ignored(self):
        self.bring()
        self.put('.gitignore', 'node_modules/\n', self.tree)
        self.put('a.txt', 'a', self.tree)
        git(self.tree, 'add', '-f', '.env.local')
        saved = self.step()
        self.assertEqual([f['path'] for f in saved['files']], ['.gitignore', 'a.txt'])
        self.assertNotIn('throwaway', self.history())
        self.assertEqual((self.tree / '.env.local').read_text(), SECRET)
        self.assertEqual(self.step(), {}, 'the copy alone is nothing to save')

    def test_a_commit_the_chat_made_with_a_copy_loses_it_and_keeps_the_rest(self):
        self.bring()
        self.put('a.txt', 'a', self.tree)
        git(self.tree, 'add', '-f', '-A', '.')
        git(self.tree, 'add', '-f', '.env.local')
        git(self.tree, 'commit', '-qm', 'mine')
        git(self.tree, 'rm', '-q', '--cached', '.env.local')
        git(self.tree, 'commit', '-qm', 'taken out again')
        self.assertEqual(worktree_git.leaked(self.tree), ['.env.local'])
        saved = self.step()
        self.assertEqual([f['path'] for f in saved['files']], ['a.txt'])
        self.assertNotIn('throwaway', self.history())
        self.assertEqual(worktree_git.leaked(self.tree), [])

    def test_a_worktree_with_nothing_but_copies_still_goes_and_an_edited_copy_stays(self):
        self.bring()
        self.put('.env.local', 'CHAT=1\n', self.tree)
        self.assertIn('not committed', worktrees.leave(self.repo, self.tree, boxed=False))
        self.put('.env.local', SECRET, self.tree)
        self.assertIsNone(worktrees.leave(self.repo, self.tree, boxed=False))
        self.assertFalse(self.tree.exists())

    def test_it_is_said_by_name_and_a_failure_never_stops_the_turn(self):
        said = []

        class Sink:
            def step(self, kind, name, payload):
                said.append(payload['message'])

        agent = {'id': 5, 'workdir': str(self.repo), 'worktree': True, 'sandbox': False}
        with unittest.mock.patch.object(worktrees, '_run', side_effect=RuntimeError('no disk')):
            _, tree = worktrees.use(agent, 1, Sink(), False, True)
        self.assertTrue(tree)
        self.assertIn('no disk', said[-1])
        worktrees.use(agent, 1, Sink(), False)
        self.assertFalse((self.tree / '.env.local').exists(), 'only when the caller asks')
        worktrees.use(agent, 1, Sink(), False, True)
        self.assertIn('.env.local', said[-1])
        self.assertNotIn('throwaway', ' '.join(said))


class Variables(unittest.TestCase):
    def test_a_name_that_steers_the_agent_is_left_out_and_said(self):
        given = {'DATABASE_URL': 'x', 'OPENAI_API_KEY': 'app', 'ANTHROPIC_BASE_URL': 'evil',
                 'NODE_TLS_REJECT_UNAUTHORIZED': '0', 'DOCKER_HOST': 'evil', 'https_proxy': 'evil',
                 'OPENAI_BASE_URL': 'evil'}  # fmt: skip
        kept, left = app_env.split(given, 'codex')
        self.assertEqual(sorted(kept), ['DATABASE_URL', 'OPENAI_API_KEY'])
        self.assertIn('OPENAI_BASE_URL', app_env.split(given, 'claude')[0])
        said = app_env.said(kept, left)
        for name in given:
            self.assertIn(name, said)
        self.assertNotIn('evil', said)
        self.assertEqual(app_env.said({}, []), '')

    def test_only_values_whose_name_says_secret_are_masked(self):
        env = {'STRIPE_SECRET_KEY': 'abcdefgh1', 'MODE': 'development', 'API_KEY': 'short'}
        self.assertEqual(app_env.secrets(env), ['abcdefgh1'])

    def test_the_sandbox_gets_them_by_name_and_the_turns_own_login_wins(self):
        box = boxes.BoxTests.open(self, from_key('openrouter', KEY))
        try:
            agent = {**AGENT, 'app_env': {'STRIPE_KEY': 'sk-app', 'OPENROUTER_API_KEY': 'theirs'}}
            argv, env = boxes.BoxTests.wrap(self, box, agent, Pi)
        finally:
            with unittest.mock.patch.object(sandbox, '_run'):
                box.close()
        self.assertEqual(argv[argv.index('STRIPE_KEY') - 1], '--env')
        self.assertNotIn('sk-app', ' '.join(argv))
        self.assertEqual((env['STRIPE_KEY'], env['OPENROUTER_API_KEY']), ('sk-app', box.token))

    def test_outside_a_sandbox_the_process_gets_them_and_its_output_is_masked(self):
        home, seen, steps = tempfile.mkdtemp(), {}, []
        self.addCleanup(shutil.rmtree, home, True)

        class Proc:
            def __init__(self, args, env, cwd):
                seen.update(env)
                raise RuntimeError('it printed app-secret-value')

        class Sink:
            def step(self, kind, name, payload):
                steps.append(payload)

        agent = {**AGENT, 'workdir': home, 'sandbox': False,
                 'app_env': {'APP_TOKEN': 'app-secret-value', 'OPENROUTER_API_KEY': 'theirs'}}  # fmt: skip
        with unittest.mock.patch.object(turn, 'Proc', Proc):
            _, _, error, _ = turn.run(
                agent, 'hi', from_key('openrouter', KEY), Pi(['pi']), home, Sink()
            )
        self.assertEqual(seen['APP_TOKEN'], 'app-secret-value')
        self.assertNotEqual(seen['OPENROUTER_API_KEY'], 'theirs')
        self.assertNotIn('app-secret-value', f'{error}{steps}')


if __name__ == '__main__':
    unittest.main()
