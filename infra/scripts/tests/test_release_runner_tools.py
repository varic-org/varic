"""Production's runner has its tools before the hour of builds, and its jobs run on it as written.

1.0.16's first production run failed four times on the Mac runner, one missing tool at a time
(envsubst, the docker credential helper, docker), then on `container: ubuntu:22.04` — the
`cond && '' || x` expression is always x, because '' is falsy.
"""

import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[3]
WF = (ROOT / '.github/workflows/release.yml').read_text()
SCRIPT = ROOT / 'infra/scripts/release_runner_tools.sh'
CHECK = 'bash infra/scripts/release_runner_tools.sh check'
# Every tool the check looks for, stubbed, so the test proves the script and not this machine:
# the CI box has no rsync. python3 is the real one (the script runs it).
TOOLS = re.search(r'^TOOLS=\((.*)\)$', SCRIPT.read_text(), re.M).group(1).split()
STUBS = tuple(t for t in TOOLS if t != 'python3')


def job(name):
    m = re.search(rf'^  {re.escape(name)}:\n(.*?)(?=^  [a-z][a-z-]*:\n|\Z)', WF, re.S | re.M)
    assert m, name
    return m.group(1)


class Workflow(unittest.TestCase):
    def test_no_expression_picks_an_empty_string_in_the_middle(self):
        # GitHub's `a && '' || b` never yields '' — it yields b.
        self.assertNotRegex(WF, r"&&\s*''\s*\|\|")

    def test_a_macos_runner_gets_no_container(self):
        for name in ('deploy', 'publish-desktop', 'extension'):
            line = next(ln for ln in job(name).splitlines() if ln.strip().startswith('container:'))
            self.assertIn('!contains(', line, name)
            self.assertTrue(line.rstrip().endswith("&& 'ubuntu:22.04' || '' }}"), name)

    def test_production_host_jobs_check_their_tools_first(self):
        for name in ('runner', 'stage', 'promote'):
            body = job(name)
            self.assertIn('vars.PRODUCTION_RUNNER', body, name)
            steps = re.findall(r'^      - (?:name: .*\n\s+run: (.*)|uses: (\S+))', body, re.M)
            first_real = next(r or u for r, u in steps if u != 'actions/checkout@v4')
            self.assertRegex(
                first_real,
                r'^bash (\.release-tools/)?infra/scripts/release_runner_tools\.sh check$',
                name,
            )

    def test_a_job_on_an_older_ref_runs_the_workflows_own_check(self):
        # stage checks out the uat build's tag, which can predate the script (1.0.16's did).
        for name in ('runner', 'stage', 'promote'):
            body = job(name)
            if 'ref: ${{ needs.guard.outputs.ref }}' in body:
                self.assertIn('path: .release-tools', body, name)
                self.assertIn('sparse-checkout: infra/scripts/release_runner_tools.sh', body, name)
                self.assertIn('bash .release-tools/' + CHECK.removeprefix('bash '), body, name)
            else:
                self.assertIn(CHECK, body, name)

    def test_production_uploads_on_a_macos_host_check_first(self):
        # 1.0.16's publish hit macOS's openrsync, which the box's rrsync refuses.
        cond = "inputs.lane == 'production' && contains(vars.PRODUCTION_RUNNER, 'macOS')"
        for name in ('deploy', 'publish-desktop'):
            body = job(name)
            check_at = body.index('bash .release-tools/' + CHECK.removeprefix('bash '))
            self.assertLess(check_at, body.index('uses: ./.github/actions/release-tools'), name)
            self.assertEqual(body.count(f'if: {cond}'), 2, name)

    def test_the_builds_wait_for_the_runner_check(self):
        build = job('build')
        self.assertIn('needs: [guard, runner]', build)
        self.assertIn("needs.runner.result == 'skipped'", build)
        self.assertIn("if: inputs.lane == 'production'", job('runner'))
        self.assertIn('R_RUNNER', job('finish'))


class Script(unittest.TestCase):
    def run_check(self, creds_store, stubs=STUBS):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            (tmp / 'bin').mkdir()
            (tmp / '.docker').mkdir()
            (tmp / '.docker/config.json').write_text(f'{{"credsStore": "{creds_store}"}}')
            for name in stubs:
                stub = tmp / 'bin' / name
                stub.write_text('#!/bin/sh\nexit 0\n')
                stub.chmod(0o755)
            (tmp / 'bin/python3').symlink_to(sys.executable)
            gh_path = tmp / 'github_path'
            gh_path.touch()
            env = {
                'HOME': str(tmp),
                'PATH': f'{tmp}/bin:/usr/bin:/bin',
                'GITHUB_PATH': str(gh_path),
            }
            r = subprocess.run(
                ['/bin/bash', str(SCRIPT), 'check'], env=env, capture_output=True, text=True
            )
            return r, gh_path.read_text().split()

    def test_all_found_passes(self):
        r, _ = self.run_check('')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('all found', r.stdout)

    def test_a_credential_helper_docker_cannot_run_fails_naming_it(self):
        r, _ = self.run_check('varic-test-missing')
        self.assertEqual(r.returncode, 1)
        self.assertIn('docker-credential-varic-test-missing is missing', r.stdout)
        self.assertIn('release_runner_tools.sh setup', r.stderr)

    def test_a_missing_tool_fails_naming_its_fix(self):
        r, _ = self.run_check('', stubs=tuple(t for t in STUBS if t != 'envsubst'))
        if r.returncode == 0:  # this machine has envsubst on a Homebrew path check adds
            self.skipTest('envsubst found outside the stub PATH')
        self.assertIn('envsubst is missing', r.stdout)
        self.assertIn('brew install gettext', r.stdout)

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS adds its Homebrew and Docker dirs')
    def test_macos_puts_the_homebrew_and_docker_dirs_on_the_job_path(self):
        _, added = self.run_check('')
        expected = [d for d in ('/opt/homebrew/bin', '/usr/local/bin') if os.path.isdir(d)]
        self.assertEqual(added, expected)

    def test_openrsync_fails_naming_brew_rsync(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            (tmp / 'bin').mkdir()
            for name, out in (
                ('envsubst', ''),
                ('docker', ''),
                ('rsync', 'openrsync: protocol version 29'),
            ):
                stub = tmp / 'bin' / name
                stub.write_text(f'#!/bin/sh\necho "{out}"\n')
                stub.chmod(0o755)
            (tmp / 'bin/python3').symlink_to(sys.executable)
            env = {'HOME': str(tmp), 'PATH': f'{tmp}/bin:/usr/bin:/bin'}
            r = subprocess.run(
                ['/bin/bash', str(SCRIPT), 'check'], env=env, capture_output=True, text=True
            )
        if 'rsync-3' not in r.stdout:  # a Homebrew rsync on this machine wins over the stub
            self.skipTest('a real rsync 3 is ahead of the stub here')
        self.assertEqual(r.returncode, 1)
        self.assertIn('brew install rsync', r.stdout)

    def test_usage(self):
        r = subprocess.run(['/bin/bash', str(SCRIPT)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


if __name__ == '__main__':
    unittest.main()
