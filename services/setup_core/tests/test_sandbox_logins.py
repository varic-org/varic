"""A granted registry login in the laptop sandbox's profile (R439): READ of exactly that tool's
login files, their writes denied again, nothing else handed back; the Keychain only to a docker
credential helper by its own path. Verdict-only: this reads the profile text and never runs it.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_sandbox_logins -v
"""

import json
import os
import re
import shutil
import tempfile
import unittest

from setup_core import sandbox

ROOT = '/work/app'
HOME = '/home/tester'
REAL = os.path.realpath(HOME)
HELPER = '/Applications/Docker.app/Contents/Resources/bin/docker-credential-osxkeychain'


def _allowed_reads(text: str) -> list:
    """Every path the profile's login rules hand back for reading."""
    out = []
    for block in text.split('\n('):
        if block.startswith('allow file-read* file-read-data'):
            out += re.findall(r'\((?:literal|subpath) "([^"]+)"\)', block)
    return out


class LoginProfileTest(unittest.TestCase):
    def test_no_grant_hands_nothing_back(self):
        text = sandbox.profile(ROOT, HOME, '/tmp/run')
        self.assertEqual(_allowed_reads(text), [])
        self.assertNotIn('process-path', text)

    def test_npm_grant_reads_exactly_its_three_files_and_never_writes_them(self):
        text = sandbox.profile(ROOT, HOME, '/tmp/run', logins={'npm'})
        want = [f'{REAL}/.npmrc', f'{REAL}/.yarnrc', f'{REAL}/.yarnrc.yml']
        self.assertEqual(_allowed_reads(text), want)
        tail = text[text.index('(allow file-read* file-read-data') :]
        # The credential rule stands before it; after it, their writes are denied again.
        self.assertIn('(deny file-read* file-read-data file-write*', text[: text.index(tail)])
        self.assertIn(
            '(deny file-write*\n    ' + '\n    '.join(f'(literal "{f}")' for f in want), tail
        )
        for other in ('.pypirc', 'pip.conf', '.docker/config.json', '.ssh', 'Keychains'):
            self.assertNotIn(other, tail)

    def test_pip_and_docker_each_their_own(self):
        pip = _allowed_reads(sandbox.profile(ROOT, HOME, logins={'pip'}))
        self.assertEqual(
            pip,
            [
                f'{REAL}/.pypirc',
                f'{REAL}/.config/pip/pip.conf',
                f'{REAL}/Library/Application Support/pip/pip.conf',
            ],
        )
        docker = sandbox.profile(ROOT, HOME, logins={'docker'})
        self.assertEqual(_allowed_reads(docker), [f'{REAL}/.docker/config.json'])
        self.assertNotIn('Keychains"', docker[docker.index('(allow file-read* file-read-data') :])

    def test_the_keychain_only_to_the_credential_helper(self):
        text = sandbox.profile(ROOT, HOME, logins={'docker'}, helpers=[HELPER])
        self.assertIn(
            f'(require-all (subpath "{REAL}/Library/Keychains") '
            f'(require-any (process-path "{HELPER}")))',
            text,
        )
        # A helper never goes to npm's grant.
        self.assertNotIn(
            'process-path', sandbox.profile(ROOT, HOME, logins={'npm'}, helpers=[HELPER])
        )

    def test_a_helper_the_run_could_have_written_is_not_one(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        fake = os.path.join(tmp, 'docker-credential-osxkeychain')
        with open(fake, 'w') as fh:
            fh.write('#!/bin/sh\n')
        os.chmod(fake, 0o755)
        self.assertEqual(sandbox.cred_helpers(tmp, ROOT, tmp), [])
        self.assertEqual(sandbox.cred_helpers(tmp, tmp, ''), [])

    def test_the_helper_beside_docker_is_one_though_it_is_not_on_path(self):
        # Docker.app keeps both helpers in its own folder; only `docker` is linked onto PATH.
        tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        app, path = os.path.join(tmp, 'Docker.app', 'bin'), os.path.join(tmp, 'bin')
        os.makedirs(app)
        os.makedirs(path)
        for name in ('docker', *sandbox.CRED_HELPERS):
            with open(os.path.join(app, name), 'w') as fh:
                fh.write('#!/bin/sh\n')
            os.chmod(os.path.join(app, name), 0o755)
        os.symlink(os.path.join(app, 'docker'), os.path.join(path, 'docker'))
        self.assertEqual(
            sandbox.cred_helpers(path, ROOT, ''),
            [os.path.join(app, n) for n in sandbox.CRED_HELPERS],
        )


class LoginFreeDockerConfigTest(unittest.TestCase):
    """A run not given the docker login pulls with a config that calls no Keychain helper."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, 'home')
        os.makedirs(os.path.join(self.home, '.docker', 'cli-plugins'))
        with open(os.path.join(self.home, '.docker', 'config.json'), 'w') as fh:
            fh.write('{"credsStore": "desktop", "auths": {"zz-canary.example": {}}}')

    def test_it_names_no_helper_and_none_of_their_logins(self):
        folder = sandbox.docker_config(self.tmp, self.home)
        with open(os.path.join(folder, 'config.json')) as fh:
            config = json.load(fh)
        self.assertNotIn('credsStore', config)
        self.assertNotIn('credHelpers', config)
        # An entry is what stops the CLI choosing the Keychain helper by default.
        self.assertTrue(config['auths'])
        self.assertNotIn('zz-canary', json.dumps(config))

    def test_compose_and_buildx_are_still_found_through_it(self):
        folder = sandbox.docker_config(self.tmp, self.home)
        self.assertEqual(
            os.path.realpath(os.path.join(folder, 'cli-plugins')),
            os.path.realpath(os.path.join(self.home, '.docker', 'cli-plugins')),
        )
        # A folder they do not have is not invented, and a second call changes nothing.
        self.assertFalse(os.path.lexists(os.path.join(folder, 'buildx')))
        self.assertEqual(sandbox.docker_config(self.tmp, self.home), folder)


if __name__ == '__main__':
    unittest.main()
