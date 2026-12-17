"""R736: Varic UAT installs beside Varic, so each lane's install.sh and uninstall.sh touch only
their own app — its bundle, data folders, bundle-id files, keychain item and runner scratch.

Hermetic: render-distribution.sh renders both lanes in a temp tree; uninstall.sh then runs on a
fake HOME and TMPDIR with every macOS tool stubbed, and `rm` stubbed to LOG what it would remove
(nothing is deleted, not even under the real /tmp the script also globs).

    python3 -m unittest test_desktop_uninstall -v   (from infra/scripts/tests)
"""

import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
COPY = (
    'infra/scripts/render-distribution.sh',
    'infra/scripts/env_claude.sh',
    'apps/desktop/lib/environments.js',
    'apps/desktop/distribution/install.sh',
    'apps/desktop/distribution/uninstall.sh',
    'apps/desktop/distribution/index.html',
    'apps/desktop/distribution/versions.html',
)
LOGGING = '#!/bin/bash\nprintf "%s %s\\n" "$(basename "$0")" "$*" >>"$STUB_LOG"\n'
STUBS = {
    'uname': '#!/bin/bash\necho Darwin\n',
    'rm': LOGGING,
    'security': LOGGING,
    'defaults': LOGGING,
    'osascript': LOGGING,
    'killall': LOGGING,
    'pkill': LOGGING,
    'sleep': '#!/bin/bash\n',
}
LIB = 'Library'
BOTH = (
    'Applications-not-used',
    f'{LIB}/Application Support/varic-desktop',
    f'{LIB}/Application Support/varic-desktop-backend-s-0123456789ab',
    f'{LIB}/Application Support/Varic UAT',
    f'{LIB}/Application Support/Varic UAT-backend-s-0123456789ab',
    f'{LIB}/Preferences/ai.varic.desktop.plist',
    f'{LIB}/Preferences/ai.varic.desktop.uat.plist',
    f'{LIB}/Caches/ai.varic.desktop',
    f'{LIB}/Caches/ai.varic.desktop.uat',
    '.varic/stream-worktrees',
    '.varic/stream-worktrees-uat',
    'tmp/varic-worktree-1',
    'tmp/varic-worktree-uat-1',
    'tmp/varic-worktrees-1a2b3c4d',
    'tmp/varic-worktrees-uat-1a2b3c4d',
)


@unittest.skipUnless(shutil.which('node') and shutil.which('bash'), 'needs node and bash')
class UninstallOneLane(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='uninstall-test-')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = os.path.join(self.tmp, 'repo')
        for rel in COPY:
            os.makedirs(os.path.dirname(os.path.join(self.root, rel)), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, rel), os.path.join(self.root, rel))
        self.bin = os.path.join(self.tmp, 'bin')
        os.makedirs(self.bin)
        for name, body in STUBS.items():
            with open(os.path.join(self.bin, name), 'w') as fh:
                fh.write(body)
            os.chmod(os.path.join(self.bin, name), 0o755)
        self.home = os.path.join(self.tmp, 'home')
        for rel in BOTH:
            os.makedirs(os.path.join(self.home, rel), exist_ok=True)
        self.log = os.path.join(self.tmp, 'stub.log')

    def render(self, lane):
        out = os.path.join(self.root, 'dist-releases', 'distribution')
        shutil.rmtree(out, ignore_errors=True)
        r = subprocess.run(
            ['bash', 'infra/scripts/render-distribution.sh'],
            cwd=self.root, capture_output=True, text=True, timeout=60,
            env={'PATH': os.environ['PATH'], 'HOME': self.tmp, 'VARIC_ENV': lane,
                 'VARIC_RELEASE_BASE_URL': 'https://feed.test/desktop'},
        )  # fmt: skip
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return out

    def uninstall(self, lane):
        open(self.log, 'w').close()
        script = os.path.join(self.render(lane), 'uninstall.sh')
        r = subprocess.run(
            ['bash', script, '--yes'],
            capture_output=True, text=True, timeout=60,
            env={'PATH': f'{self.bin}:{os.environ["PATH"]}', 'HOME': self.home,
                 'TMPDIR': os.path.join(self.home, 'tmp'), 'STUB_LOG': self.log},
        )  # fmt: skip
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = open(self.log).read().splitlines()
        removed = {
            os.path.relpath(c[len('rm -rf ') :], self.home)
            for c in calls
            if c.startswith('rm -rf ') and c[len('rm -rf ') :].startswith(self.home)
        }
        return removed, calls

    def test_uninstalling_varic_leaves_varic_uat(self):
        removed, calls = self.uninstall('production')
        mine = {r for r in BOTH if 'uat' not in r.lower() and not r.startswith('Applications')}
        self.assertTrue(mine <= removed, mine - removed)
        self.assertFalse([r for r in removed if 'uat' in r.lower()], removed)
        self.assertIn('security delete-generic-password -s varic-desktop Safe Storage', calls)
        self.assertIn('rm -rf /Applications/varic.app', calls)

    def test_uninstalling_varic_uat_leaves_varic(self):
        removed, calls = self.uninstall('uat')
        mine = {r for r in BOTH if 'uat' in r.lower()}
        self.assertTrue(mine <= removed, mine - removed)
        self.assertFalse([r for r in removed if 'uat' not in r.lower()], removed)
        self.assertIn('security delete-generic-password -s Varic UAT Safe Storage', calls)
        self.assertIn('rm -rf /Applications/Varic UAT.app', calls)
        self.assertFalse(
            [c for c in calls if 'varic-desktop' in c or c.endswith('/varic.app')], calls
        )

    def test_install_installs_the_lanes_own_app(self):
        for lane, app in (('production', 'varic.app'), ('uat', 'Varic UAT.app')):
            with open(os.path.join(self.render(lane), 'install.sh'), encoding='utf-8') as fh:
                body = fh.read()
            self.assertNotIn('__VARIC_', body)
            self.assertIn('APP="$NAME.app"', body)
            self.assertIn(f'NAME="{app[: -len(".app")]}"', body)


if __name__ == '__main__':
    unittest.main()
