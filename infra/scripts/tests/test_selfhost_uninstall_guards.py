"""`sudo varic uninstall` refusing, failing part-way and finishing on a re-run: every refusal
changes nothing, and a step that fails never takes the settings away from data still on the
machine. The machine and its stand-ins: selfhost_uninstall_harness.py.

    python3 -m unittest discover -s infra/scripts/tests -p test_selfhost_uninstall_guards.py
"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from selfhost_uninstall_harness import DATA, PROGRAM, Case


class Refusals(Case):
    def test_refusals_change_nothing(self):
        outside = self.tmp / 'elsewhere'
        shutil.copytree(self.rel, outside, symlinks=True)
        for args, env, cli, says in (
            (('--yes',), {'STUB_UID': '1000'}, None, 'run as root'),
            (('--yes', '--force'), {}, None, 'unknown option: --force'),
            (('--yes',), {}, outside / 'infra/selfhost/varic', 'run the installed one'),
        ):
            r = self.varic(*args, cli=cli, **env)
            self.assertEqual(r.returncode, 1, args)
            self.assertIn(says, r.stderr)
            self.untouched()
            self.assertEqual(self.backups(), [])

    def test_a_docker_daemon_that_is_down_removes_nothing(self):
        r = self.varic('--yes', DOCKER_DOWN='1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('docker is not answering', r.stderr)
        self.assertIn('nothing removed', r.stderr)
        self.untouched()
        self.assertEqual(self.backups(), [])
        self.assertFalse([c for c in self.calls() if c.startswith(('rm ', 'systemctl', 'certbot'))])

    def test_another_compose_project_named_varic_stops_it_before_anything(self):
        with open(self.state / 'containers', 'a') as fh:
            fh.write('c9 /home/someone/varic varic\n')
        r = self.varic('--yes')
        self.assertEqual(r.returncode, 1)
        self.assertIn('c9 (/home/someone/varic)', r.stderr)
        self.assertIn('Nothing removed', r.stderr)
        self.assertEqual(len(self.state_of('containers')), 4)
        self.untouched_but_containers()
        self.assertFalse([c for c in self.calls() if 'pg_dump' in c])

    def test_a_data_dir_inside_opt_varic_is_refused(self):
        self.write_env(data=self.opt / 'data')
        r = self.varic('--yes')
        self.assertEqual(r.returncode, 1)
        self.assertIn('is inside /opt/varic', r.stderr)
        self.untouched()
        self.assertEqual(self.backups(), [])

    def untouched_but_containers(self):
        self.assertEqual(self.left(PROGRAM + DATA), list(PROGRAM + DATA))
        self.assertFalse(
            [c for c in self.calls() if c.startswith(('rm ', 'docker rm', 'docker volume rm'))]
        )


class PartWay(Case):
    def test_a_failed_docker_step_keeps_the_settings_and_data_and_a_rerun_finishes(self):
        r = self.varic('--yes', VOLUME_RM_FAIL='1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('kept /etc/varic and /var/lib/varic', r.stderr)
        self.assertIn('re-run sudo varic uninstall', r.stderr)
        self.assertEqual(
            self.left(DATA + ('opt/varic', 'usr/local/bin/varic')),
            list(DATA) + ['opt/varic', 'usr/local/bin/varic'],
        )
        self.assertIn('varic_postgres_data varic', self.state_of('volumes'))
        r = self.varic('--yes')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.left(PROGRAM + DATA), [])
        self.assertTrue(self.backups())
        self.assertEqual(len([c for c in self.calls() if 'pg_dump' in c]), 2, 'backed up again')
        self.foreign_survived()

    def test_a_failed_container_removal_keeps_the_command_to_finish_with(self):
        r = self.varic('--yes', DOWN_FAIL='1', RM_FAIL='1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('re-run sudo varic uninstall', r.stderr)
        self.assertEqual(self.left(DATA), list(DATA))
        r = self.varic('--yes')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.left(PROGRAM + DATA), [])

    def test_a_rerun_after_the_settings_went_skips_the_backup_and_says_why(self):
        r = self.varic('--yes', RELOAD_FAIL='1')
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.left(DATA), [])
        with open(self.state / 'volumes', 'a') as fh:
            fh.write('varic_postgres_data varic\n')
        r = self.varic('--yes')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('settings', r.stdout)
        self.assertIn('already gone', r.stdout)
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual(self.left(PROGRAM + DATA), [])


class LinkedOpt(Case):
    """/opt/varic a symlink to the real directory: the CLI and docker see the real path."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.root = self.tmp / 'root'
        self.opt = self.root / 'opt/varic'
        real = self.root / 'data/varic'
        real.mkdir(parents=True)
        self.opt.parent.mkdir(parents=True)
        self.opt.symlink_to(real)
        self.build(real)

    def test_it_is_recognised_and_the_real_directory_is_named(self):
        r = self.varic('--yes')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.left(PROGRAM + DATA), [])
        self.assertEqual(self.state_of('containers'), ['f1 /srv/other other'])
        self.assertIn(f'sudo rm -r {self.root}/data/varic', r.stdout)
        self.assertTrue((self.root / 'data/varic').exists(), 'only the link goes')


if __name__ == '__main__':
    unittest.main()
