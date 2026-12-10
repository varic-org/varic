"""Deploy evidence, read as data (R745).

python3 -m unittest setup_core.tests.test_runtimes_deploy -v
"""

import os
import tempfile
import unittest

from setup_core import runtimes_deploy as d


def tree(files: dict) -> str:
    root = tempfile.mkdtemp(prefix='deploy-')
    for rel, text in files.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as fh:
            fh.write(text)
    return root


def versions(ev) -> list:
    return [(s.lang, s.version, s.source, s.role) for s in ev.versions]


class ImageLangTest(unittest.TestCase):
    def test_base_images(self):
        cases = {
            'python:3.11-slim-trixie': ('python', '3.11', ''),
            'docker.io/library/python:3.9.5': ('python', '3.9.5', ''),
            'node:20-alpine': ('node', '20', ''),
            'node:20.19.6-bookworm-slim': ('node', '20.19.6', ''),
            'golang:1.21': ('go', '1.21', ''),
            'eclipse-temurin:17-jdk': ('java', '17', 'temurin'),
            'openjdk:17-jdk-slim': ('java', '17', 'temurin'),
            'amazoncorretto:21': ('java', '21', 'corretto'),
            'maven:3.9-eclipse-temurin-17': ('java', '17', 'temurin'),
            'ruby:3.1-slim': ('ruby', '3.1', ''),
            'rust:1.75': ('rust', '1.75', ''),
            'cimg/python:3.11': ('python', '3.11', ''),
            'python:3.13.0rc1-slim': ('', '', ''),
            'python:latest': ('', '', ''),
            'postgres:15': ('', '', ''),
            'python@sha256:abc': ('', '', ''),
        }
        for image, want in cases.items():
            self.assertEqual(d.image_lang(image), want, image)

    def test_roles(self):
        self.assertEqual(d.role('compose/production/django/Dockerfile'), 'production')
        self.assertEqual(d.role('.github/workflows/deploy-prod.yml'), 'production')
        self.assertEqual(d.role('Dockerfile.preprod'), 'staging')
        self.assertEqual(d.role('docker/Dockerfile.dev'), 'dev')
        self.assertEqual(d.role('test.yml'), 'ci')
        self.assertEqual(d.role('Dockerfile'), '')
        self.assertEqual(d.role('main.yml', 'Ship to production'), 'production')


class DockerfileTest(unittest.TestCase):
    def test_from_arg_platform_packages_downloads(self):
        root = tree({'Dockerfile': (
            'ARG PY=3.11\n'
            'FROM --platform=linux/amd64 python:${PY}-slim-trixie AS base\n'
            '# a comment\n'
            'RUN apt-get update && apt-get install -y --no-install-recommends \\\n'
            '    build-essential libpq-dev libsndfile1=1.2.0-1 $EXTRA \\\n'
            '    && rm -rf /var/lib/apt/lists/*\n'
            'RUN wget -q https://x.example/ffmpeg-release-amd64-static.tar.xz && tar xf f\n'
            'RUN git clone https://github.com/acme/libfoo.git && cd libfoo && cmake . && make\n'
            'FROM node:20-alpine AS fe\n'
            'RUN apk add --no-cache --virtual .deps git python3\n'
            'FROM base\n'
            'ADD https://example.com/tool-linux-x86_64.tgz /opt/\n'
        )})  # fmt: skip
        ev = d.gather(root)
        self.assertEqual(versions(ev), [('python', '3.11', 'Dockerfile', 'default'),
                                        ('node', '20', 'Dockerfile', 'default')])  # fmt: skip
        self.assertEqual(ev.versions[0].raw, 'python:3.11-slim-trixie')
        pkgs = [p for p, _, _ in ev.packages]
        self.assertEqual(pkgs, ['build-essential', 'libpq-dev', 'libsndfile1', 'git', 'python3'])
        fetched = [f for f, _, _ in ev.fetched]
        self.assertIn('ffmpeg-release-amd64-static.tar.xz', fetched)
        self.assertIn('libfoo (git clone)', fetched)
        self.assertIn('a cmake build', fetched)
        self.assertIn('tool-linux-x86_64.tgz', fetched)
        self.assertEqual({a for a, _, _ in ev.arch}, {'amd64'})
        self.assertEqual(ev.arch[0][2], '--platform=linux/amd64')

    def test_dockerfiles_in_known_folders_and_roles(self):
        root = tree({
            'compose/production/django/Dockerfile': 'FROM python:3.11-slim\n',
            'compose/local/django/Dockerfile': 'FROM python:3.12\n',
            'dockerfiles/api/Dockerfile.staging': 'FROM python:3.10\n',
            'backend/Dockerfile': 'FROM python:3.11\n',
            'node_modules/x/Dockerfile': 'FROM node:8\n',
        })  # fmt: skip
        got = {(s.source, s.role, s.version) for s in d.gather(root).versions}
        self.assertEqual(got, {
            ('compose/production/django/Dockerfile', 'production', '3.11'),
            ('compose/local/django/Dockerfile', 'dev', '3.12'),
            ('dockerfiles/api/Dockerfile.staging', 'staging', '3.10'),
            ('backend/Dockerfile', 'default', '3.11'),
        })  # fmt: skip

    def test_stage_names_and_scratch_are_not_images(self):
        root = tree({'Dockerfile': 'FROM golang:1.21 AS build\nFROM build\nFROM scratch\n'})
        self.assertEqual(versions(d.gather(root)), [('go', '1.21', 'Dockerfile', 'default')])

    def test_installs_stops_at_separators(self):
        self.assertEqual(d.installs('apt-get install -y curl && echo libnope'), ['curl'])
        self.assertEqual(d.installs('apt install -y a; b'), ['a'])
        self.assertEqual(d.installs('yum install -y gcc'), ['gcc'])
        self.assertEqual(d.installs('pip install pandas'), [])


class WorkflowTest(unittest.TestCase):
    def test_setup_actions_container_arch(self):
        root = tree({'.github/workflows/deploy-prod.yml': (
            'name: Deploy\n'
            'jobs:\n'
            '  ship:\n'
            '    runs-on: [self-hosted, linux, x64]\n'
            '    container: python:3.11-slim\n'
            '    services:\n'
            '      db:\n'
            '        image: postgres:15\n'
            '    steps:\n'
            '      - uses: actions/setup-python@v5\n'
            '        with:\n'
            "          python-version: '3.11'\n"
            '      - uses: actions/setup-node@v4\n'
            '        with: {node-version-file: .nvmrc}\n'
            '      - uses: actions/setup-node@v4\n'
            '        with:\n'
            '          node-version: 20  # lts\n'
            '      - uses: actions/setup-go@v5\n'
            '        with:\n'
            '          go-version: ${{ matrix.go }}\n'
            '      - uses: actions/setup-java@v4\n'
            '        with:\n'
            "          java-version: '17'\n"
            '      - uses: ruby/setup-ruby@v1\n'
            '        with:\n'
            '          ruby-version: 3.1\n'
            '      - uses: dtolnay/rust-toolchain@1.75\n'
            '      - run: sudo apt-get install -y libsndfile1\n'
        ), '.github/workflows/test.yml': 'jobs:\n  t:\n    steps:\n      - with:\n'
                                         "          python-version: ['3.10', '3.11']\n"})  # fmt: skip
        ev = d.gather(root)
        got = [(s.lang, s.version, s.role) for s in ev.versions]
        self.assertEqual(got, [
            ('python', '3.11', 'production'), ('python', '3.11', 'production'),
            ('node', '20', 'production'), ('java', '17', 'production'),
            ('ruby', '3.1', 'production'), ('rust', '1.75', 'production'),
        ])  # fmt: skip
        self.assertEqual(ev.services[0][0], 'postgres:15')
        self.assertEqual(ev.arch[0][0], 'amd64')
        self.assertEqual([p for p, _, _ in ev.packages], ['libsndfile1'])

    def test_ubuntu_latest_pins_no_arch(self):
        root = tree({'.github/workflows/ci.yml': 'jobs:\n  t:\n    runs-on: ubuntu-latest\n'})
        self.assertEqual(d.gather(root).arch, [])

    def test_arm_runner(self):
        root = tree({'.github/workflows/ci.yml': 'jobs:\n  t:\n    runs-on: ubuntu-24.04-arm64\n'})
        self.assertEqual(d.gather(root).arch[0][0], 'arm64')


class OtherFilesTest(unittest.TestCase):
    def test_heroku_buildspec_gitlab_circleci_compose(self):
        root = tree({
            'Procfile': 'web: gunicorn app.wsgi --bind 0.0.0.0:$PORT\nrelease: python manage.py migrate\n',
            'Aptfile': '# system\nlibsndfile1\nffmpeg\nhttps://x.example/pkg.deb\n',
            'app.json': '{"buildpacks": [{"url": "heroku/python"}]}',
            'buildspec.yml': ('version: 0.2\nphases:\n  install:\n    runtime-versions:\n'
                              '      python: 3.11\n      java: corretto17\n    commands:\n'
                              '      - yum install -y libxml2-devel\n'),
            '.gitlab-ci.yml': 'image: ruby:3.2\n',
            '.circleci/config.yml': 'jobs:\n  b:\n    docker:\n      - image: cimg/node:18.20\n',
            'docker-compose.yml': 'services:\n  web:\n    platform: linux/amd64\n    image: redis:7\n',
        })  # fmt: skip
        ev = d.gather(root)
        got = {(s.lang, s.version, s.source, s.role) for s in ev.versions}
        self.assertEqual(got, {
            ('python', '3.11', 'buildspec.yml', 'default'),
            ('java', '17', 'buildspec.yml', 'default'),
            ('ruby', '3.2', '.gitlab-ci.yml', 'ci'),
            ('node', '18.20', '.circleci/config.yml', 'ci'),
        })  # fmt: skip
        self.assertEqual([p for p, _, _ in ev.packages], ['libxml2-devel', 'libsndfile1', 'ffmpeg'])
        self.assertIn(('pkg.deb', 'Aptfile', 'default'), ev.fetched)
        self.assertIn(('buildpack heroku/python', 'app.json', 'default'), ev.fetched)
        self.assertEqual(len(ev.processes), 2)
        self.assertEqual(ev.compose, ['docker-compose.yml'])
        self.assertEqual(ev.services, [('redis:7', 'docker-compose.yml', 'dev')])
        self.assertEqual(ev.arch[0][:2], ('amd64', 'docker-compose.yml'))


class SafetyTest(unittest.TestCase):
    def test_symlinks_are_not_followed(self):
        outside = tree({'Dockerfile': 'FROM python:2.7\n'})
        root = tree({})
        os.symlink(os.path.join(outside, 'Dockerfile'), os.path.join(root, 'Dockerfile'))
        os.symlink(outside, os.path.join(root, 'docker'))
        self.assertFalse(d.gather(root))

    def test_big_files_are_skipped(self):
        root = tree({'Dockerfile': 'FROM python:3.11\n' + '#' * (300 * 1024)})
        self.assertEqual(d.gather(root).versions, [])

    def test_file_cap(self):
        root = tree({f'.github/workflows/w{i:03}.yml': 'x: 1\n' for i in range(d.MAX_FILES + 20)})
        self.assertLessEqual(len(d.gather(root).files), d.MAX_FILES)

    def test_repo_text_is_shown_safely(self):
        self.assertEqual(d.shown('a`b\x00c'), "a'b?c")
        self.assertTrue(d.shown('x' * 200).endswith('...'))

    def test_nothing_declared(self):
        ev = d.gather(tree({'README.md': 'hi'}))
        self.assertFalse(ev)
        self.assertEqual(ev.files, [])


if __name__ == '__main__':
    unittest.main()
