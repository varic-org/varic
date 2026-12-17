"""An AI's commit runs the repo's own git hooks, the way a developer's commit does.

Seen in prod: the warm-up's `npm install` in the shared clone ran husky's `prepare`, which
set a RELATIVE core.hooksPath in the shared .git/config and wrote `.husky/_` only in the
clone (gitignored). Every worktree ran the branch's tracked hook without its helper, and
failed on the missing `_/husky.sh` — every commit, on real edits.

So each new worktree gets a copy of the clone's generated hook helper (the branch's own hooks
then run), the repo's config is never written, and the worktrees live under a /tmp home whose
`node_modules` links to the repo's: a hook's tools resolve by walking up, and an agent's own
`npm install` stays in its worktree.

Run: cd services && python3 -m unittest runner.tests.test_worktree_home
"""

import glob
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from runner import main

RAN = 'echo "$1" >> "$(git rev-parse --git-common-dir)/hook-ran"\n'
V8_HOOK = '#!/usr/bin/env sh\n. "$(dirname -- "$0")/_/husky.sh"\n'
H9 = 'n=$(basename "$0")\ns=$(dirname "$(dirname "$0")")/$n\n[ ! -f "$s" ] && exit 0\nsh -e "$s" "$@"\n'
WRAP9 = '#!/usr/bin/env sh\n. "$(dirname "$0")/h"\n'
NODE = shutil.which('node')
NPM = shutil.which('npm')


def git(cwd, *args, check=True):
    return subprocess.run(
        ['git', '-C', cwd, '-c', 'user.email=t@t', '-c', 'user.name=t', *args],
        capture_output=True, text=True, check=check,
    )  # fmt: skip


def write(path, text, mode=0o755):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text)
    os.chmod(path, mode)


def forget_homes(repo_dir):
    """Remove every runner worktree home of `repo_dir`, whatever VARIC_TAG made it."""
    digest = os.path.basename(main._worktree_home.home(repo_dir)).rsplit('-', 1)[1]
    for d in glob.glob(f'/tmp/varic-worktrees*-{digest}'):
        shutil.rmtree(d, True)


def repo(layout, hook=RAN.replace('"$1"', 'branch')):
    """A clone after the warm-up installed its hook manager, by hand (no npm)."""
    d = os.path.realpath(tempfile.mkdtemp(prefix='wthome-'))
    git(d, 'init', '-q', '-b', 'main')
    write(f'{d}/.gitignore', 'node_modules\n', 0o644)
    write(f'{d}/a.txt', '1\n', 0o644)
    if layout == 'v8':
        write(f'{d}/.husky/pre-commit', V8_HOOK + hook)
    elif layout == 'v9':
        write(f'{d}/.husky/pre-commit', hook)
    elif layout == 'githooks':
        write(f'{d}/.githooks/pre-commit', '#!/bin/sh\n' + hook)
    git(d, 'add', '-A')
    git(d, 'commit', '-qm', 'base', '--no-verify')
    if layout == 'v8':
        write(f'{d}/.husky/_/.gitignore', '*\n', 0o644)
        write(f'{d}/.husky/_/husky.sh', '# helper\n', 0o644)
        git(d, 'config', 'core.hooksPath', '.husky')
    elif layout == 'v9':
        write(f'{d}/.husky/_/.gitignore', '*\n', 0o644)
        write(f'{d}/.husky/_/h', H9)
        write(f'{d}/.husky/_/pre-commit', WRAP9)
        git(d, 'config', 'core.hooksPath', '.husky/_')
    elif layout == 'githooks':
        git(d, 'config', 'core.hooksPath', '.githooks')
    return d


class Base(unittest.TestCase):
    layout = 'v8'

    def setUp(self):
        self.repo = repo(self.layout)
        self.addCleanup(shutil.rmtree, self.repo, True)
        first = self.repo
        self.addCleanup(lambda: [forget_homes(r) for r in {first, self.repo}])

    def worktree(self, name='varic-worktree-7', prepare=True):
        wt = main._worktree_home.path(name, self.repo)
        git(self.repo, 'worktree', 'add', '-q', '-b', name, wt, 'HEAD')
        if prepare:
            main._worktree_home.prepare(wt)
        return wt

    def commit(self, wt, text='2\n'):
        write(f'{wt}/a.txt', text, 0o644)
        return main._worktree_home.commit(wt, ['feat: x'])

    def ran(self):
        try:
            with open(f'{self.repo}/.git/hook-ran') as f:
                return f.read().split()
        except OSError:
            return []

    def config(self):
        with open(f'{self.repo}/.git/config', 'rb') as f:
            return f.read()


class Layouts(Base):
    def test_the_prod_failure_without_the_helper(self):
        wt = self.worktree(prepare=False)
        head, kind, _hook, out = self.commit(wt)
        self.assertEqual((head, kind), ('', 'infra'), 'a hook that cannot run is not the AI')
        self.assertIn('husky.sh', out)

    def test_v8_helper_copied_the_branchs_hook_runs_the_config_untouched(self):
        before = self.config()
        wt = self.worktree()
        self.assertTrue(wt.startswith('/tmp/varic-worktrees'))
        write(f'{wt}/.husky/pre-commit', V8_HOOK + RAN.replace('"$1"', 'changed-on-branch'))
        self.assertTrue(self.commit(wt)[0])
        self.assertEqual(self.ran(), ['changed-on-branch'])
        self.assertEqual(self.config(), before, 'the repo config is never written')
        self.assertEqual(git(wt, 'status', '--porcelain').stdout, '', 'the helper is ignored')

    def test_v9_layout(self):
        self.repo = repo('v9')
        self.addCleanup(shutil.rmtree, self.repo, True)
        before = self.config()
        self.assertTrue(self.commit(self.worktree())[0])
        self.assertEqual(self.ran(), ['branch'])
        self.assertEqual(self.config(), before)

    def test_a_plain_hooks_dir_with_no_package_json(self):
        self.repo = repo('githooks')
        self.addCleanup(shutil.rmtree, self.repo, True)
        with mock.patch('builtins.print') as say:
            wt = self.worktree()
        self.assertNotIn('WARNING', str(say.call_args_list))
        self.assertTrue(self.commit(wt)[0])
        self.assertEqual(self.ran(), ['branch'])

    def test_hooks_declared_but_never_installed_warn_and_go_on(self):
        self.repo = repo('v9')
        self.addCleanup(shutil.rmtree, self.repo, True)
        shutil.rmtree(f'{self.repo}/.husky/_')
        with mock.patch('builtins.print') as say:
            wt = self.worktree()
        self.assertIn('WARNING', str(say.call_args))
        self.assertTrue(self.commit(wt)[0], 'as on a laptop that never ran its install')

    def test_ticket_worktrees_sit_beside_the_run_worktree(self):
        run = self.worktree()
        batch = mock.Mock(single=False, worktree_path=run, branch='b', job_num='7',
                          rulebook_export='')  # fmt: skip
        with mock.patch.object(main, '_MATERIALISED_ENV_FILES', []):
            cwd, _, wt = main.prepare_ticket_workspace(batch, main.SharedState(), 'T-1')
        self.assertEqual(os.path.dirname(wt), os.path.dirname(run))
        self.assertTrue(self.commit(cwd)[0])


class Tools(Base):
    def setUp(self):
        super().setUp()
        write(f'{self.repo}/node_modules/fake-lint/index.js', '\n', 0o644)
        write(f'{self.repo}/node_modules/.bin/fake-bin', '#!/bin/sh\nexit 0\n')

    def hook(self, body):
        write(f'{self.repo}/.husky/pre-commit', V8_HOOK + body)
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-qm', 'hook', '--no-verify')

    def test_the_home_links_the_repos_node_modules(self):
        wt = self.worktree()
        link = os.path.join(os.path.dirname(wt), 'node_modules')
        self.assertEqual(os.path.realpath(link), f'{self.repo}/node_modules')
        self.assertFalse(os.path.lexists(f'{wt}/node_modules'), 'nothing in the worktree')

    def test_a_bare_bin_resolves_through_path(self):
        self.hook('fake-bin\n')
        self.assertTrue(self.commit(self.worktree())[0])

    @unittest.skipUnless(NODE, 'needs node')
    def test_require_and_an_esm_config_resolve_by_walking_up(self):
        write(f'{self.repo}/node_modules/esm-lib/package.json',
              '{"type": "module", "exports": "./index.js"}', 0o644)  # fmt: skip
        write(f'{self.repo}/node_modules/esm-lib/index.js', 'export default 1\n', 0o644)
        write(f'{self.repo}/eslint.config.mjs', "import x from 'esm-lib'\nexport default x\n")
        self.hook('node -e "require(\'fake-lint\')" && node eslint.config.mjs\n')
        head, kind, _hook, out = self.commit(self.worktree())
        self.assertTrue(head, out)

    @unittest.skipUnless(NPM, 'needs npm')
    def test_an_agents_npm_install_stays_in_its_worktree(self):
        wt = self.worktree()
        write(f'{wt}/loc/package.json', '{"name": "loc", "version": "1.0.0"}', 0o644)
        write(
            f'{wt}/package.json',
            json.dumps({'name': 'w', 'dependencies': {'loc': 'file:./loc'}}),
            0o644,
        )
        before = sorted(os.listdir(f'{self.repo}/node_modules'))
        subprocess.run([NPM, 'install', '--offline', '--no-audit', '--no-fund'], cwd=wt,
                       capture_output=True, check=True)  # fmt: skip
        self.assertTrue(
            os.path.isdir(f'{wt}/node_modules/loc') or os.path.islink(f'{wt}/node_modules/loc')
        )
        self.assertEqual(sorted(os.listdir(f'{self.repo}/node_modules')), before)


class ThePromptForbidsSkippingHooks(unittest.TestCase):
    def test_worker_prompt(self):
        prompt = main._worker_prompt({'id': 'T-1', 'raw_markdown': 'x'}, '')
        self.assertIn('--no-verify', prompt)
        self.assertIn('"commit_message"', prompt)
        for words in (
            'fix what it reports in the code and commit again',
            'lint-staged',
            'commitlint',
            'never edit or disable',
            'report BLOCKED',
        ):
            self.assertIn(words, main._worktree_home.HOOK_RULE)
            self.assertIn(words, prompt)

    def test_fix_prompt(self):
        seen = {}
        with mock.patch.object(main, 'run_model', lambda **kw: seen.update(kw)):
            main._fix_attempt({'id': 'T-1'}, ['lint'], os.getcwd(), '', '', 'claude-sonnet-4-6')
        self.assertIn(main._worktree_home.HOOK_RULE, seen['prompt'])


if __name__ == '__main__':
    unittest.main()
