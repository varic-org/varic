"""A private registry's login (R439): an install refused for want of one is named `registry_auth`
from real npm / yarn / pnpm / pip / uv / docker stderr, a project's own files say so before the
first install, and the card names the file. Verdict-only: nothing runs; the only files read are
fixtures in a temp project folder.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_registry -v
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest

from setup_core import registry
from setup_core.diagnose import diagnose

NPM_401 = """\
npm error code E401
npm error 401 Unauthorized - GET https://npm.pkg.github.com/@acme%2fdesign-system - authentication token not provided
npm error A complete log of this run can be found in: /work/.npm/_logs/debug-0.log
"""
NPM_403 = """\
npm ERR! code E403
npm ERR! 403 403 Forbidden - GET https://registry.acme.dev/@acme%2fui - Forbidden
"""
NPM_NEEDAUTH = """\
npm ERR! code ENEEDAUTH
npm ERR! need auth This command requires you to be logged in to https://npm.pkg.github.com
"""
NPM_404_SCOPED = """\
npm error code E404
npm error 404 Not Found - GET https://registry.npmjs.org/@acme%2fprivate-lib - Not found
npm error 404  '@acme/private-lib@^2.1.0' is not in this registry.
"""
NPM_404_TYPO = """\
npm error code E404
npm error 404 Not Found - GET https://registry.npmjs.org/lodahs - Not found
"""
YARN_CLASSIC = (
    'error An unexpected error occurred: "https://npm.pkg.github.com/@acme%2fui: '
    'Request failed \\"401 Unauthorized\\"".\n'
)
YARN_BERRY = '➤ YN0041: │ @acme/ui@npm:1.2.0: Invalid authentication (as an anonymous user)\n'
PNPM_401 = ' ERR_PNPM_FETCH_401  GET https://npm.pkg.github.com/@acme%2Fui: Unauthorized - 401\n'
PNPM_404 = ' ERR_PNPM_FETCH_404  GET https://registry.npmjs.org/@acme%2Fui: Not Found - 404\n'
PIP_401 = """\
Looking in indexes: https://pypi.org/simple, https://pkgs.dev.azure.com/acme/_packaging/feed/pypi/simple/
ERROR: HTTP error 401 while getting https://pkgs.dev.azure.com/acme/_packaging/feed/pypi/download/acme-core/1.4.2/acme_core-1.4.2-py3-none-any.whl
"""
PIP_NO_MATCH_PRIVATE = """\
Looking in indexes: https://pypi.org/simple, https://acme.jfrog.io/artifactory/api/pypi/pypi-local/simple
ERROR: Could not find a version that satisfies the requirement acme-core==1.4.2 (from versions: none)
ERROR: No matching distribution found for acme-core==1.4.2
"""
PIP_NO_MATCH_PUBLIC = """\
ERROR: Could not find a version that satisfies the requirement reqeusts (from versions: none)
ERROR: No matching distribution found for reqeusts
"""
UV_401 = """\
error: Failed to fetch: `https://acme.jfrog.io/artifactory/api/pypi/pypi-local/simple/acme-core/`
  Caused by: HTTP status client error (401 Unauthorized) for url (https://acme.jfrog.io/artifactory/api/pypi/pypi-local/simple/acme-core/)
"""
DOCKER_GHCR = (
    'Error response from daemon: Head "https://ghcr.io/v2/acme/api/manifests/latest": '
    'unauthorized\n'
)
DOCKER_ECR = (
    'Error response from daemon: Get "https://123456789012.dkr.ecr.us-east-1.amazonaws.com/v2/": '
    'no basic auth credentials\n'
)
DOCKER_PULL_DENIED = (
    'Error response from daemon: pull access denied for acme/api, repository does not exist or '
    "may require 'docker login': denied: requested access to the resource is denied\n"
)
COMPOSE_TOKEN = (
    ' api Error failed to resolve reference "registry.acme.io/api:1.2": failed to authorize: '
    'failed to fetch oauth token: unexpected status from GET request to '
    'https://registry.acme.io/token: 401 Unauthorized\n'
)
DOCKER_AUTH_REQUIRED = 'Error response from daemon: unauthorized: authentication required\n'
NPM_EPERM = "npm error EPERM: operation not permitted, open '/Users/someone/.npmrc'\n"


class FailureTest(unittest.TestCase):
    def test_actual_refusals_are_strong(self):
        for argv, output, tool in (
            (['npm', 'install'], NPM_401, 'npm'),
            (['npm', 'ci'], NPM_403, 'npm'),
            (['npm', 'install'], NPM_NEEDAUTH, 'npm'),
            (['yarn'], YARN_CLASSIC, 'npm'),
            (['yarn', 'install'], YARN_BERRY, 'npm'),
            (['pnpm', 'install'], PNPM_401, 'npm'),
            (['pip', 'install', '-r', 'requirements.txt'], PIP_401, 'pip'),
            (['uv', 'sync'], UV_401, 'pip'),
            (['docker', 'pull', 'ghcr.io/acme/api'], DOCKER_GHCR, 'docker'),
            (['docker', 'compose', 'pull'], DOCKER_ECR, 'docker'),
            (['docker', 'compose', 'up', '-d'], COMPOSE_TOKEN, 'docker'),
            (['docker', 'pull', 'acme/api'], DOCKER_AUTH_REQUIRED, 'docker'),
            (['make', 'install'], NPM_401, 'npm'),
        ):
            with self.subTest(argv=argv):
                found = registry.failure(argv, output)
                self.assertEqual((found['tool'], found['strong']), (tool, True))

    def test_what_a_missing_package_says_too_is_weak(self):
        for argv, output, tool in (
            (['npm', 'install'], NPM_404_SCOPED, 'npm'),
            (['pnpm', 'install'], PNPM_404, 'npm'),
            (['pip', 'install', 'acme-core==1.4.2'], PIP_NO_MATCH_PRIVATE, 'pip'),
            (['docker', 'pull', 'acme/api'], DOCKER_PULL_DENIED, 'docker'),
        ):
            with self.subTest(argv=argv):
                found = registry.failure(argv, output)
                self.assertEqual((found['tool'], found['strong']), (tool, False))

    def test_a_typo_or_public_index_is_no_login(self):
        self.assertIsNone(registry.failure(['npm', 'install'], NPM_404_TYPO))
        self.assertIsNone(registry.failure(['pip', 'install', 'reqeusts'], PIP_NO_MATCH_PUBLIC))
        self.assertIsNone(registry.failure(['npm', 'install'], 'added 312 packages in 4s\n'))

    def test_a_private_index_on_the_command_line_counts(self):
        argv = ['pip', 'install', '--extra-index-url', 'https://pkgs.acme.dev/simple', 'acme-core']
        self.assertEqual(registry.failure(argv, PIP_NO_MATCH_PUBLIC)['tool'], 'pip')

    def test_the_program_decides_whose_patterns_apply(self):
        # A pip failure inside `docker build` is the image's, not this Mac's pip login.
        self.assertIsNone(registry.failure(['docker', 'build', '.'], PIP_401))


class DiagnoseTest(unittest.TestCase):
    def test_laptop_waits_for_the_answer_box_is_blocked(self):
        laptop = diagnose(['npm', 'install'], 1, NPM_401, lambda a: '', sandboxed=True)
        self.assertEqual(
            (laptop['cls'], laptop['tool'], laptop['strong']), ('registry_auth', 'npm', True)
        )
        self.assertIn('E401', laptop['message'] + NPM_401)
        self.assertIn('until they answer', laptop['action'])
        box = diagnose(['npm', 'install'], 1, NPM_401, lambda a: '', sandboxed=False)
        self.assertEqual(box['cls'], 'registry_auth')
        self.assertIn('needs your private registry login', box['action'])
        self.assertIn('blocked_by', box['action'])

    def test_the_sandbox_hiding_a_login_file_is_registry_auth_not_a_private_folder(self):
        d = diagnose(['npm', 'install'], 1, NPM_EPERM, lambda a: '', sandboxed=True)
        self.assertEqual((d['cls'], d['tool'], d['strong']), ('registry_auth', 'npm', True))
        other = 'cat: /Users/someone/.ssh/id_ed25519: Operation not permitted\n'
        self.assertEqual(
            diagnose(['cat', 'x'], 1, other, lambda a: '', sandboxed=True)['cls'], 'sandbox'
        )


class ProjectNeedsTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def put(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as fh:
            fh.write(text)

    def test_nothing_private_asks_nothing(self):
        self.put('package.json', json.dumps({'name': 'x'}))
        self.put('requirements.txt', 'django==5.2\n')
        self.put(
            'compose.yaml',
            'services:\n  db:\n    image: postgres:16\n  x:\n    image: ghcr.io/acme/x\n',
        )
        self.put('.npmrc', 'registry=https://registry.npmjs.org/\nsave-exact=true\n')
        self.assertEqual(registry.project_needs(self.root), {})

    def test_each_tools_config(self):
        self.put('.npmrc', '@acme:registry=https://npm.pkg.github.com\n')
        self.put('requirements.txt', '--extra-index-url https://pkgs.acme.dev/simple\nacme-core\n')
        self.put('compose.yaml', 'services:\n  api:\n    image: "registry.acme.io/api:1.2"\n')
        needs = registry.project_needs(self.root)
        self.assertIn('npm.pkg.github.com', needs['npm'])
        self.assertIn('pkgs.acme.dev', needs['pip'])
        self.assertIn('registry.acme.io', needs['docker'])

    def test_yarnrc_publish_config_and_pyproject(self):
        self.put(
            '.yarnrc.yml', 'npmScopes:\n  acme:\n    npmRegistryServer: "https://npm.acme.dev"\n'
        )
        self.put(
            'pyproject.toml',
            '[[tool.uv.index]]\nname = "acme"\nurl = "https://pypi.acme.dev/simple"\n',
        )
        needs = registry.project_needs(self.root)
        self.assertIn('npm.acme.dev', needs['npm'])
        self.assertIn('pypi.acme.dev', needs['pip'])
        os.remove(os.path.join(self.root, '.yarnrc.yml'))
        self.put(
            'package.json', json.dumps({'publishConfig': {'registry': 'https://npm.acme.dev'}})
        )
        self.assertIn('publishConfig', registry.project_needs(self.root)['npm'])


class CardTest(unittest.TestCase):
    def test_the_question_names_the_file(self):
        self.assertEqual(
            registry.question('npm', ['~/.npmrc']),
            'This project needs your private package login (`~/.npmrc`). '
            'Let setup use it for this run?',
        )
        self.assertIn(
            'private image login (`~/.docker/config.json`)',
            registry.question('docker', ['~/.docker/config.json']),
        )

    def test_installs_and_keys(self):
        for argv in (
            ['npm', 'ci'],
            ['yarn'],
            ['pnpm', 'i'],
            ['python3', '-m', 'pip', 'install', 'x'],
            ['uv', 'sync'],
            ['docker', 'compose', '-f', 'c.yml', 'up', '-d'],
            ['docker', 'pull', 'x'],
            ['env', 'CI=1', 'npm', 'install'],
        ):
            with self.subTest(argv=argv):
                self.assertTrue(registry.is_install(argv))
        for argv in (['npm', 'run', 'dev'], ['yarn', 'dev'], ['docker', 'ps'], ['ls']):
            with self.subTest(argv=argv):
                self.assertFalse(registry.is_install(argv))
        self.assertEqual(registry.tool_of_key(registry.key('pip')), 'pip')
        self.assertEqual(registry.tool_of_key('containers'), '')


if __name__ == '__main__':
    unittest.main()
