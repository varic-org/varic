"""Building the repository's own image, reading what it carries, and keeping one per project.

The engine here is a fake `docker`: a shell script that logs its argv and answers each
subcommand the way the test sets, so the real subprocess path (timeout, Stop, the tail) runs.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_image_build -v
"""

from __future__ import annotations

import os
import shutil
import stat
import tempfile
import threading
import unittest

from setup_core.repo_image import Source
from setup_engine import image_build
from setup_engine.home_harness import isolate_home

FAKE = """#!/bin/sh
printf '%s ' "$@" | tr '\\n' ' ' >> "$LOG"; echo >> "$LOG"
case "$1" in
  build) i=1; while [ $i -le 30 ]; do echo "step $i"; i=$((i+1)); done
         [ -n "$BUILD_SLEEP" ] && sleep "$BUILD_SLEEP"
         [ -n "$BUILD_SAY" ] && echo "$BUILD_SAY"; exit "${BUILD_EXIT:-0}" ;;
  image) printf '%s\\n' "${WORKDIR_OUT}"; exit 0 ;;
  run) printf '%b' "$PROBE_OUT"; exit "${PROBE_EXIT:-0}" ;;
  images) printf '%b' "$IMAGES_OUT"; exit 0 ;;
  rmi) exit 0 ;;
esac
"""

SRC = Source('compose', 'compose.yml', '.', 'Dockerfile', 'dev', mount='/app')


class _Fake(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.bin = os.path.join(self.dir, 'docker')
        with open(self.bin, 'w') as fh:
            fh.write(FAKE)
        os.chmod(self.bin, stat.S_IRWXU)
        self.log = os.path.join(self.dir, 'log')
        self.env = {'LOG': self.log}
        self._old = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self._old)))

    def set(self, **kw):
        os.environ.update({'LOG': self.log, **kw})

    def calls(self):
        with open(self.log) as fh:
            return [c.strip() for c in fh.read().splitlines()]


class BuildTest(_Fake):
    def test_a_build_runs_from_the_root_and_says_its_step(self):
        self.set()
        events = []
        why = image_build.build(self.bin, self.dir, SRC, 'varic-repo/p1:abc', emit=events.append)
        self.assertEqual(why, '')
        self.assertTrue(self.calls()[0].startswith('build --tag varic-repo/p1:abc'))
        self.assertEqual([e['event'] for e in events], ['step_started', 'step_finished'])
        self.assertIn('`Dockerfile`', events[0]['id'])
        self.assertEqual(events[1]['state'], 'ok')

    def test_a_failed_build_says_why_with_its_last_lines(self):
        self.set(BUILD_EXIT='1', BUILD_SAY='ERROR: pip could not find six==99')
        events = []
        why = image_build.build(self.bin, self.dir, SRC, 't:1', emit=events.append)
        self.assertIn('Building `Dockerfile` failed', why)
        self.assertIn('pip could not find six==99', why)
        self.assertNotIn('step 1\n', why)
        self.assertEqual(events[-1]['state'], 'failed')

    def test_a_build_past_its_time_is_ended_and_said(self):
        self.set(BUILD_SLEEP='30')
        why = image_build.build(self.bin, self.dir, SRC, 't:1', timeout_s=1)
        self.assertIn('longer than', why)

    def test_stop_ends_the_build_now(self):
        self.set(BUILD_SLEEP='30')
        cancel = threading.Event()
        threading.Timer(0.5, cancel.set).start()
        why = image_build.build(self.bin, self.dir, SRC, 't:1', cancel=cancel)
        self.assertIn('stopped', why)

    def test_a_foreign_platform_failure_says_architecture(self):
        self.set(
            BUILD_EXIT='1', BUILD_SAY='no matching manifest for linux/arm64 in the manifest list'
        )
        why = image_build.build(self.bin, self.dir, SRC, 't:1')
        self.assertIn('architecture', why)


class ProbeTest(_Fake):
    OUT = 'missing=\\ndep=node_modules\\nglibc=1\\nfetch=1\\nlang=python Python 3.11.9\\n'

    def test_what_the_image_carries_and_where_the_code_goes(self):
        self.set(WORKDIR_OUT='/srv', PROBE_OUT=self.OUT)
        got = image_build.probe(self.bin, 't:1', mount='/app', langs=[('python', 'python3', '-V')])
        self.assertEqual(got.root, '/app')
        self.assertEqual(got.deps, ['node_modules'])
        self.assertTrue(got.glibc and got.fetch)
        self.assertEqual(got.provided, {'python': 'Python 3.11.9'})
        run = next(c for c in self.calls() if c.startswith('run '))
        self.assertIn('--network none', run)
        self.assertIn('--entrypoint sh', run)
        self.assertIn('/app python python3 -V', run)

    def test_a_plain_dockerfile_uses_its_workdir_and_a_system_one_falls_to_work_app(self):
        self.set(WORKDIR_OUT='/code', PROBE_OUT='missing=\\n')
        self.assertEqual(image_build.probe(self.bin, 't:1', mount='', langs=[]).root, '/code')
        for wd in ('', '/', '/usr/local/lib', '/root'):
            self.set(WORKDIR_OUT=wd, PROBE_OUT='missing=\\n')
            self.assertEqual(
                image_build.probe(self.bin, 't:1', mount='', langs=[]).root, '/work/app'
            )

    def test_a_missing_tool_is_named(self):
        self.set(PROBE_OUT='missing= sleep curl|node|python3\\n')
        why = image_build.probe(self.bin, 't:1', mount='/app', langs=[])
        self.assertIsInstance(why, str)
        self.assertIn('sleep', why)
        self.assertIn('curl, node or python3', why)

    def test_an_image_that_cannot_run_sh_is_said_not_raised(self):
        self.set(PROBE_EXIT='127', PROBE_OUT='exec: "sh": executable file not found\\n')
        why = image_build.probe(self.bin, 't:1', mount='/app', langs=[])
        self.assertIn('could not be started', why)


class PruneTest(_Fake):
    def test_older_images_of_the_project_go_the_kept_one_stays(self):
        self.set(
            IMAGES_OUT='varic-repo/p1:new\\nlocalhost/varic-repo/p1:old\\nvaric-repo/p1:<none>\\n'
        )
        image_build.prune(self.bin, 1, 'varic-repo/p1:new')
        calls = self.calls()
        self.assertIn('label=varic.project=1', calls[0])
        self.assertEqual(
            [c for c in calls if c.startswith('rmi')], ['rmi localhost/varic-repo/p1:old']
        )


if __name__ == '__main__':
    unittest.main()
