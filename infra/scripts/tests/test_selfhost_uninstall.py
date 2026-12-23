"""`sudo varic uninstall` (infra/scripts/selfhost/uninstall.sh): takes the server off this machine
after a backup that survives it, and nothing that is not varic's. The machine and its stand-ins:
selfhost_uninstall_harness.py; the refusals and failures: test_selfhost_uninstall_guards.py.

    python3 -m unittest discover -s infra/scripts/tests -p test_selfhost_uninstall.py
"""

import re
import shutil
import unittest
from pathlib import Path

from selfhost_harness import ROOT
from selfhost_uninstall_harness import DATA, PROGRAM, WORKER, Case


class Uninstall(Case):
    def test_full_uninstall_removes_only_varics_paths_after_a_backup(self):
        r = self.varic('--yes')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.left(PROGRAM + DATA), [])
        self.foreign_survived()
        self.assertTrue(any(' down --remove-orphans -v' in c for c in self.calls()))
        self.assertEqual(self.state_of('containers'), ['f1 /srv/other other'])
        self.assertEqual(self.state_of('volumes'), ['other_data other'])
        self.assertEqual(self.state_of('networks'), ['other_net other'])
        [backup] = self.backups()
        self.assertRegex(backup.name, r'^varic-final-\d{8}T\d{6}Z\.tar\.gz$')
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        self.assertIn('certbot delete --cert-name varic.example.com -n', self.calls())
        self.assertIn('systemctl disable --now varic-backup.timer', self.calls())
        self.assertIn(str(backup), r.stdout)
        self.assertIn('copy it off this machine', r.stdout)

    def test_containers_compose_already_removed_are_not_removed_again(self):
        r = self.varic('--yes')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse([c for c in self.calls() if c.startswith('docker rm ')])
        self.setUp()
        r = self.varic('--yes', DOWN_FAIL='1')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        removed = sorted(c.split()[-1] for c in self.calls() if c.startswith('docker rm '))
        self.assertEqual(removed, ['c1', 'c2'])
        self.foreign_survived()

    def test_a_trial_keeping_its_data_never_speaks_of_a_certificate(self):
        self.write_env('VARIC_TRIAL=1\n')
        env = self.root / 'etc/varic/varic.env'
        env.write_text(env.read_text().replace('varic.example.com', '203.0.113.7'))
        r = self.varic('--yes', '--keep-data')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        kept = [ln for ln in r.stdout.splitlines() if 'keeps:' in ln or 'Kept:' in ln]
        self.assertEqual(len(kept), 2, r.stdout)
        self.assertFalse([ln for ln in kept if 'certificate' in ln])
        self.assertNotIn('certbot delete', r.stdout)
        self.assertIn('--trial --ip 203.0.113.7', r.stdout)

    def test_the_backup_is_taken_before_anything_is_removed(self):
        self.varic('--yes')
        dump = next(i for i, c in enumerate(self.calls()) if 'pg_dump' in c)
        self.assertLess(dump, self.first_removal())

    def test_no_backup_skips_it(self):
        r = self.varic('--yes', '--no-backup')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.backups(), [])
        self.assertFalse([c for c in self.calls() if 'pg_dump' in c])

    def test_a_failed_backup_removes_nothing(self):
        r = self.varic('--yes', BACKUP_FAIL='1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('nothing was removed', r.stderr)
        self.assertIn('--no-backup', r.stderr)
        self.untouched()

    def test_keep_data_keeps_the_database_config_data_and_certificate(self):
        r = self.varic('--yes', '--keep-data')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.left(PROGRAM), [])
        self.assertEqual(self.left(DATA), list(DATA))
        self.assertTrue((self.root / 'etc/varic/varic.env').exists())
        self.assertEqual(len(self.state_of('volumes')), 4)
        self.foreign_survived()
        self.assertFalse([c for c in self.calls() if ' -v' in c and ' down ' in c])
        self.assertFalse([c for c in self.calls() if c.startswith('docker volume rm')])
        calls = self.calls()
        rm_anon = next(i for i, c in enumerate(calls) if c.endswith(' rm -s -f -v'))
        down = next(i for i, c in enumerate(calls) if ' down ' in c or c.endswith(' down'))
        self.assertLess(rm_anon, down, 'anonymous volumes go with the containers, before down')
        self.assertFalse([c for c in self.calls() if c.startswith('certbot')])
        marker = self.root / 'etc/varic/kept-data'
        self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
        text = marker.read_text()
        for line in ('version=0.3.1', 'domain=varic.example.com', 'trial=0', 'at=', 'backup=/'):
            self.assertIn(line, text)
        self.assertIn('--domain varic.example.com --email', r.stdout)
        drop = r.stdout.partition('To drop the kept data')[2]
        for cmd in (
            'sudo docker volume rm varic_postgres_data varic_static_volume varic_chat_attachments\n',
            'sudo rm -r /etc/varic /var/lib/varic',
            'sudo certbot delete --cert-name varic.example.com',
        ):
            self.assertIn(cmd, drop)

    def test_a_trial_or_an_odd_domain_never_reaches_certbot(self):
        for extra, domain in (('VARIC_TRIAL=1\n', '203.0.113.7'), ('', 'bad_name;rm -rf /')):
            with self.subTest(domain=domain):
                self.setUp()
                self.write_env(extra)
                env = self.root / 'etc/varic/varic.env'
                env.write_text(env.read_text().replace('varic.example.com', domain))
                r = self.varic('--yes')
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertFalse([c for c in self.calls() if c.startswith('certbot')])
                self.assertEqual(self.left(PROGRAM + DATA), [])
                if not extra:
                    self.assertIn('not a valid domain', r.stderr)

    def test_a_domain_with_a_carriage_return_is_still_its_domain(self):
        env = self.root / 'etc/varic/varic.env'
        env.write_text(env.read_text().replace('varic.example.com', 'varic.example.com \r'))
        r = self.varic('--yes')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('certbot delete --cert-name varic.example.com -n', self.calls())

    def test_the_backup_comes_first_then_the_worker_with_its_data_kept_too(self):
        self.stub(self.root / 'usr/local/bin/varic-box', WORKER)
        (self.root / 'etc/varic-host').mkdir(parents=True)
        (self.root / 'etc/varic-host/host.env').write_text('x')
        r = self.varic('--yes', '--keep-data')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = self.calls()
        worker = calls.index('varic-box uninstall --keep-data')
        self.assertEqual(self.first_removal(), worker)
        self.assertLess(next(i for i, c in enumerate(calls) if 'pg_dump' in c), worker)
        plan = r.stdout.partition('first:')[2]
        self.assertLess(plan.index('backup'), plan.index('the worker'))

    def test_a_failed_worker_uninstall_leaves_the_server_untouched(self):
        self.stub(self.root / 'usr/local/bin/varic-box', WORKER)
        (self.root / 'etc/varic-host').mkdir(parents=True)
        (self.root / 'etc/varic-host/host.env').write_text('x')
        r = self.varic('--yes', WORKER_FAIL='1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('server untouched', r.stderr)
        self.assertIn('varic-final-', r.stderr)
        self.untouched()

    def test_without_a_terminal_or_yes_it_refuses(self):
        r = self.varic()
        self.assertEqual(r.returncode, 1)
        self.assertIn('re-run with --yes', r.stderr)
        self.untouched()
        self.assertFalse([c for c in self.calls() if 'pg_dump' in c])

    def test_at_a_terminal_the_domain_must_be_typed(self):
        r = self.typed('yes')
        self.assertEqual(r.returncode, 1)
        self.assertIn('not confirmed', r.stderr)
        self.untouched()
        r = self.typed('varic.example.com')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('Type varic.example.com', r.stderr)
        self.assertIn('older backups', r.stdout)
        self.assertEqual(self.left(PROGRAM + DATA), [])

    def test_run_twice_the_second_finds_nothing(self):
        outside = self.tmp / 'elsewhere'
        shutil.copytree(self.rel, outside, symlinks=True)
        self.assertEqual(self.varic('--yes').returncode, 0)
        r = self.varic('--yes', cli=outside / 'infra/selfhost/varic')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('nothing to remove', r.stdout)

    def test_images_go_by_exact_repo_and_shared_ones_never_by_force(self):
        r = self.varic('--yes', IMAGE_BUSY='redis')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(
            self.state_of('images'),
            [
                'ghcr.io/varic-org/varic-backendx 1 <none>',
                'ghcr.io/other/app 1 <none>',
                'redis 7-alpine <none>',
            ],
        )
        self.assertFalse(
            [c for c in self.calls() if c.startswith('docker image rm') and ' -f' in c]
        )
        self.assertIn('docker image rm redis:7-alpine', r.stdout)

    def test_what_is_left_is_listed_with_how_to_remove_it(self):
        self.write_env(data='/srv/varic-data')
        (self.root / 'etc/apt/apt.conf.d').mkdir(parents=True)
        (self.root / 'etc/apt/apt.conf.d/90varic-lock-wait').write_text('x')
        r = self.varic('--yes')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        left = r.stdout.partition('Left on this machine')[2]
        for item in (
            'cosign',
            'swapoff',
            '/swapfile',
            'sudo rm -r /srv/varic-data',
            '90varic-lock-wait',
            '/var/www/certbot',
        ):
            self.assertIn(item, left)
        self.foreign_survived()

    def test_a_shared_or_migrated_data_dir_gets_no_remove_command(self):
        for data, migrated in (('/opt', ''), ('/srv/', ''), ('/opt/maestro', 'OLD=maestro\n')):
            with self.subTest(data=data):
                self.setUp()
                self.write_env(data=data)
                (self.root / 'etc/varic/migrated-from').write_text(migrated)
                r = self.varic('--yes')
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                left = r.stdout.partition('Left on this machine')[2]
                self.assertIn(f'{data}, this server', left)
                self.assertIn('kept, not ours to remove', left)
                self.assertNotIn(f'rm -r {data.rstrip("/")}', left)

    def test_a_partial_install_still_comes_off(self):
        (self.root / 'etc/varic/varic.env').unlink()
        (self.opt / '.installed').unlink()
        self.docker_state(self.rel, volumes='other_data other\n', containers='')
        r = self.varic('--yes', DOWN_FAIL='1')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('no database to back up', r.stdout)
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.left(PROGRAM + DATA), [])


class Help(unittest.TestCase):
    def test_the_help_names_uninstall_and_its_options(self):
        text = Path(ROOT, 'infra/selfhost/varic').read_text()
        self.assertRegex(
            text, re.escape('varic uninstall [--keep-data] [--no-backup] [--yes]') + r'\s{2,}\S'
        )


if __name__ == '__main__':
    unittest.main()
