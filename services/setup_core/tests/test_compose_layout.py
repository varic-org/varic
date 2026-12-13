"""The cage mounts the project where its own compose file does (2026-12-13, uat).

A Django project's settings hard-code `STATIC_ROOT = "/app/staticfiles/"` because compose
mounts the repository at `/app`. Varic mounted it only at `/work/app`, the root is read-only,
so `collectstatic` failed and every page shell was a 404 -- one more hard-coded container
path in a run that had passed four others. Now the cage mounts the same folder at `/app`
too, so every path under it works with no change to the project.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_compose_layout -v
"""

from __future__ import annotations

import unittest

from setup_core import compose_app
from setup_core.tests.test_compose_app import DJANGO, _repo


def _app(folder, target, service='s'):
    return compose_app.App('compose.yml', service, folder, target, [], '', [])


class MountableTest(unittest.TestCase):
    def test_the_repository_goes_where_its_compose_file_puts_it(self):
        self.assertEqual(compose_app.mountable(compose_app.detect(_repo(DJANGO))), [('.', '/app')])

    def test_parents_come_first_and_a_target_is_claimed_once(self):
        apps = [_app('frontend', '/app/frontend'), _app('.', '/app'), _app('api', '/app')]
        self.assertEqual(
            compose_app.mountable(apps), [('.', '/app'), ('frontend', '/app/frontend')]
        )

    def test_varic_and_system_paths_are_never_taken(self):
        apps = [
            _app('.', '/work/app'),
            _app('.', '/tmp/x'),
            _app('.', '/usr/local/app'),
            _app('.', '/etc/app'),
            _app('.', '/'),
            _app('..', '/srv'),
            _app('.', 'relative'),
        ]
        self.assertEqual(compose_app.mountable(apps), [])

    def test_common_app_homes_are_allowed(self):
        apps = [_app('.', '/usr/src/app'), _app('web', '/code'), _app('www', '/var/www/html')]
        self.assertEqual(len(compose_app.mountable(apps)), 3)


class FactsTest(unittest.TestCase):
    def test_the_agent_is_told_the_container_paths_work_here(self):
        text = ' '.join(
            compose_app.facts_block(compose_app.detect(_repo(DJANGO)), contained=True).split()
        )
        self.assertIn('Varic mounts it here at the same place too (`/app`)', text)
        self.assertIn('NOT under `/app` may not exist', text)
        self.assertIn('ask the person, and only after a no', text)


#: A service whose build names its file, stage and args, and keeps `node_modules` in a volume.
BUILT = """services:
  web:
    build:
      context: .
      dockerfile: docker/Dockerfile.dev
      target: dev
      args:
        NODE_ENV: development
        TOKEN: ${TOKEN}
    volumes:
      - .:/srv/app
      - /srv/app/node_modules
"""
LISTED = """services:
  api:
    build:
      context: .
      args:
        - PY=3.11
        - FROM_ENV=${X}
        - BARE
    volumes:
      - ./:/code
"""


class BuildDetailTest(unittest.TestCase):
    def test_file_stage_args_and_anonymous_volumes_are_read(self):
        (app,) = compose_app.detect(_repo(BUILT))
        self.assertEqual((app.dockerfile, app.stage), ('docker/Dockerfile.dev', 'dev'))
        self.assertEqual(app.args, {'NODE_ENV': 'development', 'TOKEN': '${TOKEN}'})
        self.assertEqual(app.volumes, ['/srv/app/node_modules'])
        self.assertEqual(app.target, '/srv/app')

    def test_list_form_args_and_a_bare_name(self):
        (app,) = compose_app.detect(_repo(LISTED))
        self.assertEqual(app.args, {'PY': '3.11', 'FROM_ENV': '${X}', 'BARE': ''})
        self.assertEqual((app.dockerfile, app.stage, app.volumes), ('', '', []))

    def test_a_short_build_has_no_detail(self):
        (app,) = compose_app.detect(_repo(DJANGO))
        self.assertEqual(app.dockerfile, './compose/django/Dockerfile')
        self.assertEqual((app.stage, app.args, app.volumes), ('', {}, []))

    def test_reserved_is_the_rule_mountable_uses(self):
        self.assertTrue(compose_app.reserved('/usr/local/app'))
        self.assertTrue(compose_app.reserved('/'))
        self.assertFalse(compose_app.reserved('/app'))


if __name__ == '__main__':
    unittest.main()
