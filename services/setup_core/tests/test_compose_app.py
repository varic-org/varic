"""A compose service that builds this repository and mounts it is how the project runs its code.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_compose_app -v
"""

from __future__ import annotations

import os
import tempfile
import unittest

from setup_core import compose_app

DJANGO = """version: '2.4'
volumes:
  pg: {}
services:
  postgres:
    build: ./compose/postgres
    volumes:
      - pg:/var/lib/postgresql/data
    ports:
      - '5432:5432'
  django:
    build:
      context: .
      dockerfile: ./compose/django/Dockerfile
    command: /start-dev.sh
    volumes:
      - .:/app
      - .env:/app/.env
      - ../shared:/app/shared
      - /var/run/docker.sock:/var/run/docker.sock
    ports:
      - '8000:8000'
      - 127.0.0.1:8001:8001
  web:
    image: nginx
    volumes:
      - ./site:/usr/share/nginx/html
"""

MONOREPO = """services:
  api:
    build: ./backend
    volumes:
      - ./backend:/srv/api
  db:
    image: postgres:16
"""


def _repo(text: str, name: str = 'docker-compose.yml') -> str:
    root = tempfile.mkdtemp()
    with open(os.path.join(root, name), 'w') as fh:
        fh.write(text)
    return root


class DetectTest(unittest.TestCase):
    def test_the_service_that_builds_and_mounts_the_repo_is_the_app(self):
        (app,) = compose_app.detect(_repo(DJANGO))
        self.assertEqual((app.service, app.folder, app.target), ('django', '.', '/app'))
        self.assertEqual(app.ports, [8000, 8001])
        self.assertEqual(app.command, '/start-dev.sh')
        self.assertEqual(app.outside, ['../shared', '/var/run/docker.sock'])

    def test_a_built_image_with_no_mount_of_its_folder_is_not_one(self):
        # postgres builds from a repo folder but mounts only a named volume; nginx builds nothing.
        names = [a.service for a in compose_app.detect(_repo(DJANGO))]
        self.assertNotIn('postgres', names)
        self.assertNotIn('web', names)

    def test_a_subfolder_built_and_mounted_counts(self):
        (app,) = compose_app.detect(_repo(MONOREPO, 'compose.yaml'))
        self.assertEqual((app.service, app.folder, app.target), ('api', 'backend', '/srv/api'))
        self.assertEqual(app.outside, [])

    def test_no_compose_file_is_nothing(self):
        self.assertEqual(compose_app.detect(tempfile.mkdtemp()), [])


class FactsTest(unittest.TestCase):
    def test_a_laptop_runs_it_with_compose_and_never_directly(self):
        text = compose_app.facts_block(compose_app.detect(_repo(DJANGO)), contained=False)
        self.assertIn('service `django` builds from this repository, mounts it at `/app`', text)
        self.assertIn('`docker compose up -d django`', text)
        self.assertIn('Never run the same code directly on this machine', text)
        self.assertIn('`../shared`, `/var/run/docker.sock`', text)

    def test_the_cage_has_no_docker_and_says_what_to_do_about_container_paths(self):
        text = compose_app.facts_block(compose_app.detect(_repo(DJANGO)), contained=True)
        self.assertIn('no Docker in this container', text)
        self.assertIn('`blocked_by` naming the file and the setting', text)
        self.assertNotIn('docker compose up', text)

    def test_nothing_to_say_without_one(self):
        self.assertEqual(compose_app.facts_block([], contained=False), '')


if __name__ == '__main__':
    unittest.main()
