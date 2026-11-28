import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agents_core import sandbox, worktree_git, worktrees

from .test_agents_worktrees import commit, git


class BoxedGitTests(unittest.TestCase):
    def test_its_git_runs_like_a_turn_with_no_network(self):
        repo = Path(tempfile.mkdtemp())
        done = SimpleNamespace(stdout='{"ok": null}', stderr='')
        rt = SimpleNamespace(bin='docker', name='docker')
        with (
            patch.object(sandbox, 'runtime', return_value=rt),
            patch.object(sandbox, 'has_image', return_value=True),
            patch.object(worktrees.subprocess, 'run', return_value=done) as run,
        ):
            self.assertIsNone(worktrees.leave(repo, repo / worktrees.DIR / '5-1', boxed=True))
        argv = run.call_args.args[0]
        for flag in ('--network', 'none', '--cap-drop=ALL', '--read-only', sandbox.tag(),
                     f'type=bind,source={repo},target=/work/app', *sandbox.user(rt)):  # fmt: skip
            self.assertIn(flag, argv)
        self.assertEqual(argv[-7:-1], ['python3', '-I', '-', 'leave', '/work/app', '5-1'])
        self.assertEqual(run.call_args.kwargs['input'], worktrees.SOURCE)

    def test_a_comma_in_the_repo_path_reaches_docker_as_one_path(self):
        from agents_core.tests.test_agents_sandbox import mounts

        repo = Path(tempfile.mkdtemp(), 'a,b')
        done = SimpleNamespace(stdout='{"ok": null}', stderr='')
        rt = SimpleNamespace(bin='docker', name='docker')
        with (
            patch.object(sandbox, 'runtime', return_value=rt),
            patch.object(sandbox, 'has_image', return_value=True),
            patch.object(worktrees.subprocess, 'run', return_value=done) as run,
        ):
            worktrees.leave(repo, repo / worktrees.DIR / '5-1', boxed=True)
        self.assertIn(['type=bind', f'source={repo}', 'target=/work/app'],
                      mounts(run.call_args.args[0]))  # fmt: skip

    def test_with_the_sandbox_on_and_not_ready_no_git_runs_at_all(self):
        repo = Path(tempfile.mkdtemp())
        git(repo, 'init', '-q')
        with (
            patch.object(sandbox, 'runtime', return_value=None),
            patch.object(worktree_git, 'git') as host_git,
            self.assertRaisesRegex(RuntimeError, 'the sandbox is not ready'),
        ):
            worktrees.enter(repo, '5-16', boxed=True)
        host_git.assert_not_called()

    def test_a_container_still_running_at_the_timeout_is_removed(self):
        rt = SimpleNamespace(bin='docker', name='docker')

        def run(argv, **kw):
            if argv[1] == 'run':
                raise subprocess.TimeoutExpired(argv, kw['timeout'])  # kills the client only
            return SimpleNamespace(returncode=0)

        with (
            patch.object(sandbox, 'runtime', return_value=rt),
            patch.object(sandbox, 'has_image', return_value=True),
            patch.object(worktrees.subprocess, 'run', side_effect=run) as spy,
            self.assertRaisesRegex(RuntimeError, 'took over 120 s and was stopped'),
        ):
            worktrees.leave(Path(tempfile.mkdtemp()), Path('5-1'), boxed=True)
        argv = spy.call_args_list[0].args[0]
        self.assertEqual(
            spy.call_args.args[0], ['docker', 'rm', '-f', argv[argv.index('--name') + 1]]
        )

    def turn(self, required, old=()):
        repo = Path(tempfile.mkdtemp())
        git(repo, 'init', '-q')
        commit(repo, 'base')
        steps = []
        sink = SimpleNamespace(step=lambda kind, name, data: steps.append(data['message']))
        agent = {'id': 5, 'worktree': True, 'workdir': str(repo), 'sandbox': True}
        rt = SimpleNamespace(bin='docker', name='docker')
        with (
            patch.object(sandbox, 'runtime', return_value=rt),
            patch.object(sandbox, 'has_image', return_value=False),
            patch.object(sandbox, '_old_images', return_value=list(old)),
            patch.object(sandbox, 'image') as build,
            patch.object(worktrees, '_run') as run,
        ):
            _, tree = worktrees.use(agent, 6, sink, required)
        return steps, tree, build, run

    def test_not_set_up_here_its_git_runs_on_the_host_like_the_turn(self):
        steps, tree, build, run = self.turn(required=False)
        self.assertEqual(steps, ['Working in its own worktree: .varic/worktrees/5-6.'])
        self.assertIsNone(run.call_args.args[0])
        build.assert_not_called()

    def test_set_up_here_and_not_ready_says_there_is_no_worktree(self):
        steps, tree, build, run = self.turn(required=True)
        self.assertIsNone(tree)
        self.assertEqual(steps, ['No worktree (the sandbox is not ready, and git on a sandboxed '
                                 'repo runs only in it): working in the folder itself.'])  # fmt: skip
        run.assert_not_called()

    def test_an_image_a_dockerfile_change_outdated_is_updated_first_like_a_turns(self):
        steps, tree, build, run = self.turn(required=True, old=['varic-agent:0ld'])
        build.assert_called_once()
        self.assertEqual(run.call_args.args[0].bin, 'docker')
        self.assertEqual(steps[0], 'Updating the sandbox — a one-time download of a few minutes.')
        self.assertTrue(tree)


class BoxMountTests(unittest.TestCase):
    def test_the_box_mounts_the_repo_and_works_in_the_worktree(self):
        from agents_core.tests.test_agents_sandbox import AGENT, KEY, BoxTests, Login, Pi

        case = BoxTests()
        box = case.open(Login('pi', 'openrouter', {'OPENROUTER_API_KEY': KEY}))
        try:
            agent = {**AGENT, 'tools': ['read', 'edit'], 'mount': r'C:\work\todo',
                     'workdir': r'C:\work\todo\.varic\worktrees\5-1'}  # fmt: skip
            argv, _ = case.wrap(box, agent, Pi)
        finally:
            box.close()
        self.assertIn('type=bind,source=C:\\work\\todo,target=/work/app', argv)
        self.assertEqual(argv[argv.index('--workdir') + 1], '/work/app/.varic/worktrees/5-1')
