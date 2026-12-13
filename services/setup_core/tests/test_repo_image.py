"""Which image the repository declares for its own code, and the build Varic would run for it.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_repo_image -v
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

from setup_core import repo_image
from setup_core.tests.test_compose_layout import BUILT

DOCKERFILE = 'FROM python:3.11-slim\nWORKDIR /app\nRUN pip install six\n'


class _Repo(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def put(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as fh:
            fh.write(text)


class FindTest(_Repo):
    def test_no_docker_files_is_no_image(self):
        self.put('package.json', '{}')
        self.assertIsNone(repo_image.find(self.root))

    def test_a_root_dockerfile_is_the_image_and_its_workdir_decides_the_path(self):
        self.put('Dockerfile', DOCKERFILE)
        src = repo_image.find(self.root)
        self.assertEqual(
            (src.kind, src.file, src.dockerfile, src.context),
            ('dockerfile', 'Dockerfile', 'Dockerfile', '.'),
        )
        self.assertEqual((src.target, src.args, src.mount, src.volumes), ('', {}, '', []))

    def test_the_compose_app_wins_with_its_file_stage_args_and_path(self):
        self.put('Dockerfile', DOCKERFILE)
        self.put('docker/Dockerfile.dev', DOCKERFILE)
        self.put('docker-compose.yml', BUILT)
        src = repo_image.find(self.root)
        self.assertEqual(
            (src.kind, src.file, src.service), ('compose', 'docker-compose.yml', 'web')
        )
        self.assertEqual(
            (src.dockerfile, src.target, src.mount), ('docker/Dockerfile.dev', 'dev', '/srv/app')
        )
        self.assertEqual(src.args, {'NODE_ENV': 'development'})
        self.assertEqual(src.volumes, ['/srv/app/node_modules'])

    def test_a_compose_app_whose_dockerfile_is_missing_falls_to_the_root_one(self):
        self.put('docker-compose.yml', BUILT)
        self.put('Dockerfile', DOCKERFILE)
        self.assertEqual(repo_image.find(self.root).kind, 'dockerfile')

    def test_a_compose_app_mounted_on_a_system_path_is_not_used(self):
        self.put(
            'compose.yml', 'services:\n  a:\n    build: .\n    volumes:\n      - .:/usr/local/app\n'
        )
        self.put('Dockerfile', DOCKERFILE)
        self.assertEqual(repo_image.find(self.root).mount, '')

    def test_a_subfolder_build_is_not_the_repositorys_image(self):
        self.put(
            'compose.yml', 'services:\n  a:\n    build: ./api\n    volumes:\n      - ./api:/app\n'
        )
        self.put('api/Dockerfile', DOCKERFILE)
        self.assertIsNone(repo_image.find(self.root))

    def test_a_nested_dockerfile_alone_is_never_guessed(self):
        self.put('docker/Dockerfile', DOCKERFILE)
        self.assertIsNone(repo_image.find(self.root))


class TagTest(_Repo):
    def test_same_inputs_same_tag_and_any_change_moves_it(self):
        self.put('Dockerfile', DOCKERFILE)
        src = repo_image.find(self.root)
        tag = repo_image.tag(7, src, self.root)
        self.assertRegex(tag, r'^varic-repo/p7:[0-9a-f]{12}$')
        self.assertEqual(tag, repo_image.tag(7, src, self.root))
        self.put('Dockerfile', DOCKERFILE + 'RUN true\n')
        self.assertNotEqual(tag, repo_image.tag(7, src, self.root))
        src.target = 'dev'
        self.assertNotEqual(
            repo_image.tag(7, src, self.root),
            repo_image.tag(7, repo_image.find(self.root), self.root),
        )


class BuildArgvTest(_Repo):
    def test_the_argv_names_file_stage_literal_args_labels_and_context(self):
        src = repo_image.Source(
            'compose', 'compose.yml', '.', 'docker/Dockerfile.dev', 'dev',
            {'A': '1', 'B': '${B}'}, '/app', [], 'web',
        )  # fmt: skip
        argv = repo_image.build_argv('docker', src, 'varic-repo/p7:abc')
        self.assertEqual(
            argv,
            [
                'docker', 'build', '--tag', 'varic-repo/p7:abc',
                '--label', 'varic.repo-image=1', '--label', 'varic.project=7',
                '--file', 'docker/Dockerfile.dev', '--target', 'dev',
                '--build-arg', 'A=1', '.',
            ],
        )  # fmt: skip

    def test_proxy_and_network_ride_the_build(self):
        src = repo_image.Source('dockerfile', 'Dockerfile', '.', 'Dockerfile')
        argv = repo_image.build_argv(
            'podman', src, 'varic-repo/p1:x', proxy='http://10.0.0.1:8118', network='walled'
        )
        self.assertIn('HTTP_PROXY=http://10.0.0.1:8118', argv)
        self.assertIn('HTTPS_PROXY=http://10.0.0.1:8118', argv)
        self.assertEqual(argv[argv.index('--network') + 1], 'walled')
        self.assertNotIn('--target', argv)
        self.assertEqual(argv[-1], '.')


class ForeignArchTest(_Repo):
    def test_a_pinned_foreign_platform_is_named(self):
        self.put('Dockerfile', 'FROM --platform=linux/amd64 python:3.11\n')
        src = repo_image.find(self.root)
        why = repo_image.foreign_arch(self.root, src, 'arm64')
        self.assertIn('linux/amd64', why)
        self.assertIn('arm64', why)
        self.assertEqual(repo_image.foreign_arch(self.root, src, 'amd64'), '')

    def test_a_variable_platform_or_none_is_native(self):
        self.put('Dockerfile', 'FROM --platform=$BUILDPLATFORM golang AS b\nFROM debian\n')
        self.assertEqual(
            repo_image.foreign_arch(self.root, repo_image.find(self.root), 'arm64'), ''
        )


class QuestionTest(_Repo):
    def test_the_card_says_what_is_built_that_it_runs_here_and_once(self):
        src = repo_image.Source(
            'compose', 'compose.yml', '.', 'docker/Dockerfile.dev', 'dev', service='web'
        )
        text = repo_image.question(src)
        self.assertIn('`docker/Dockerfile.dev`', text)
        self.assertIn('stage `dev`', text)
        self.assertIn('service `web`', text)
        self.assertIn('on this machine', text)
        self.assertIn('once for this project', text)


if __name__ == '__main__':
    unittest.main()
