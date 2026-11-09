"""The box bundle the web image serves at /box/varic-host.tar.gz, unauthenticated.

Dockerfile.web builds it with infra/scripts/box_bundle.sh from a build context with no .git,
so the script cannot `git archive HEAD` there: it indexes the tree in a throwaway repo and
archives that, letting the tree's own .gitignore rules decide what ships. A plain tar of the
tree (the first cut) shipped what lies around a real checkout — the main checkout's bundle
carried services/runner/metrics/ticket_costs.jsonl and a .pytest_cache (bughunter, 2026-10-30).

Every tree here is HEAD's box paths with the files PLANTED beside them; nothing reads or
writes the real checkout. The docker class runs the real Dockerfile.web box stage (skipped
without docker).
"""

import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = 'infra/scripts/box_bundle.sh'
#: A user's global git config must not decide what ships.
GIT_ENV = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
#: What lies around a real checkout under the box paths: names .gitignore ignores, and two
#: (.env.local, debug.log) it does not, which box_bundle.sh refuses itself.
PLANTED = (
    'services/runner/metrics/ticket_costs.jsonl',
    'services/host_agent/.pytest_cache/v/cache/lastfailed',
    'services/runner/.env',
    'services/llm_core/.env.local',
    'services/runner/debug.log',
    'services/host_agent/varic_host.egg-info/PKG-INFO',
    'services/agents_core/.venv/bin/python',
)


def head_tree(test, plant=False):
    """HEAD's box paths with no .git, plus the scripts and ignore files as they are now."""
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    tree = Path(tmp.name, 'tree')
    tree.mkdir()
    paths = subprocess.run(
        ['bash', '-c', '. infra/scripts/box_code_paths.sh; echo $BOX_CODE_PATHS'],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    archive = subprocess.run(
        ['git', '-C', str(ROOT), 'archive', '--format=tar', 'HEAD', '--', *paths, '.claude/agents'],
        capture_output=True,
        check=True,
    ).stdout
    subprocess.run(['tar', '-xf', '-', '-C', str(tree)], input=archive, check=True)
    for f in (SCRIPT, 'infra/scripts/box_code_paths.sh', '.gitignore', '.dockerignore', 'VERSION'):
        (tree / f).parent.mkdir(parents=True, exist_ok=True)
        (tree / f).write_bytes((ROOT / f).read_bytes())
    for f in PLANTED if plant else ():
        (tree / f).parent.mkdir(parents=True, exist_ok=True)
        (tree / f).write_text('ticket=1 cost=9.99 SECRET=planted\n')
    return tree


def bundle_files(out):
    """The files (not directories) in <out>/varic-host.tar.gz."""
    with tarfile.open(Path(out, 'varic-host.tar.gz')) as tar:
        return {m.name for m in tar.getmembers() if not m.isdir()}


def runner_version(out, name='RUNNER_VERSION'):
    with tarfile.open(Path(out, 'varic-host.tar.gz')) as tar:
        return tar.extractfile(name).read()


#: The release the bundle names beside RUNNER_VERSION: the tree's root VERSION file.
RELEASE = (ROOT / 'VERSION').read_bytes()


class NoCheckoutBundle(unittest.TestCase):
    def test_it_ships_exactly_what_a_checkout_ships_and_nothing_planted(self):
        tree = head_tree(self, plant=True)
        out, from_git = Path(tree.parent, 'out'), Path(tree.parent, 'git')
        run = subprocess.run(['bash', str(ROOT / SCRIPT), str(from_git)], capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        env = {**GIT_ENV, 'RUNNER_VERSION': 'abc123'}
        run = subprocess.run(['bash', str(tree / SCRIPT), str(out)], capture_output=True, env=env)
        self.assertEqual(run.returncode, 0, run.stderr)
        got = bundle_files(out)
        self.assertEqual(got & set(PLANTED), set())
        self.assertFalse([n for n in got if 'SECRET' in n or '/.env' in n])
        self.assertEqual(got, bundle_files(from_git))
        self.assertFalse([n for n in got if '/tests/' in n])
        self.assertTrue([n for n in got if n.startswith('.claude/agents/')])
        self.assertEqual(runner_version(out), b'abc123\n')
        self.assertEqual(runner_version(out, 'VERSION'), RELEASE)

    def test_it_refuses_without_a_version(self):
        tree = head_tree(self)
        env = {k: v for k, v in GIT_ENV.items() if k != 'RUNNER_VERSION'}
        for version in (None, ''):
            if version is not None:
                env['RUNNER_VERSION'] = version
            run = subprocess.run(
                ['bash', str(tree / SCRIPT), str(Path(tree.parent, 'out'))],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertNotEqual(run.returncode, 0, version)
            self.assertIn('set RUNNER_VERSION', run.stderr)


def docker_ok():
    if not shutil.which('docker'):
        return False
    return subprocess.run(['docker', 'info'], capture_output=True, timeout=30).returncode == 0


@unittest.skipUnless(docker_ok(), 'docker not available')
class WebImageBoxStage(unittest.TestCase):
    """The real Dockerfile.web box stage, built from a context holding the planted files."""

    def build(self, tree, *args):
        return subprocess.run(
            ['docker', 'build', '--progress=plain', '-f', str(ROOT / 'Dockerfile.web')]
            + ['--target', 'box', *args, str(tree)],
            capture_output=True,
            text=True,
            timeout=900,
        )

    def test_the_image_bundle_carries_none_of_the_planted_files(self):
        tree = head_tree(self, plant=True)
        tag = f'varic-box-stage-test:{os.getpid()}'
        r = self.build(tree, '--build-arg', 'RUNNER_VERSION=abc123', '-t', tag)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        self.addCleanup(subprocess.run, ['docker', 'rmi', '-f', tag], capture_output=True)
        blob = subprocess.run(
            ['docker', 'run', '--rm', '--entrypoint', 'cat', tag, '/box/varic-host.tar.gz'],
            capture_output=True,
            check=True,
        ).stdout
        img = Path(tree.parent, 'img')
        img.mkdir()
        (img / 'varic-host.tar.gz').write_bytes(blob)
        got = bundle_files(img)
        self.assertEqual(got & set(PLANTED), set())
        self.assertTrue([n for n in got if n.startswith('services/host_agent/')])
        self.assertTrue([n for n in got if n.startswith('.claude/agents/')])
        self.assertEqual(runner_version(img), b'abc123\n')
        self.assertEqual(runner_version(img, 'VERSION'), RELEASE)

    def test_a_build_that_names_no_commit_fails(self):
        # compose passes ${VARIC_RUNNER_VERSION:-}: empty is what a forgotten one looks like,
        # and no arg at all is the Dockerfile's own (default-less) ARG.
        tree = head_tree(self)
        for args in (('--build-arg', 'RUNNER_VERSION='), ()):
            r = self.build(tree, *args)
            self.assertNotEqual(r.returncode, 0, args)
            self.assertIn('set RUNNER_VERSION', r.stdout + r.stderr, args)


if __name__ == '__main__':
    unittest.main()
