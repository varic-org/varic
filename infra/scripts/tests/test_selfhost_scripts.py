"""The installed server's sourced helpers (infra/scripts/selfhost/*.sh) under stubbed host tools.

R447/R448/R449: setup must not die silently, update must not swap in a config that dropped a
site or leave the operator without a way back, a backup must not fill the disk.

Hermetic: every external command (docker, getent, curl, df, git, id) is a stub on PATH in a
temp dir, HOME points into it, and the scripts run from a copy of themselves. Nothing here can
reach apt, certbot, docker, systemctl, the network or the real $HOME.

    python3 -m unittest discover -s infra/scripts/tests -p test_selfhost_scripts.py
"""

import os
import pathlib
import re
import tarfile
import unittest

from selfhost_harness import Harness

# A docker that answers the render smoke's three questions the way a healthy sidecar would;
# each answer can be replaced through the environment to break one thing at a time.
RENDER_DOCKER = r"""#!/bin/bash
printf '%s\n' "$*" >>"$STUB_LOG"
case "$*" in
  *"exec -T backend"*) echo "${SEAM-RENDER True renderer b'%PDF'}" ;;
  *"exec -T renderer"*) printf '%b\n' "${PROBE-uid 10001\nrootfs read-only\ntcp blocked\ndns blocked}" ;;
  *"ps -q renderer"*) echo c0ffee ;;
  inspect*) echo "${INSPECT-[ALL] true none}" ;;
esac
"""


class SelfHostScripts(Harness, unittest.TestCase):
    # ── check_dns: an unresolvable name is a message, never a silent exit ──
    def test_r447_unresolved_dns_with_skip_continues_and_says_so(self):
        r = self.run_sh('check_dns varic.example.com 1; echo REACHED')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('REACHED', r.stdout)
        self.assertIn('does not resolve', r.stderr)

    def test_r447_unresolved_dns_without_skip_dies_with_the_way_out(self):
        r = self.run_sh('check_dns varic.example.com 0')
        self.assertEqual(r.returncode, 1)
        self.assertIn('does not resolve', r.stderr)
        self.assertIn('--skip-dns-check', r.stderr)

    # ── migrate waits for postgres's initdb instead of racing it ──
    def test_r447_migrate_starts_the_db_and_waits_for_it_first(self):
        r = self.run_sh('migrate')
        self.assertEqual(r.returncode, 0, r.stderr)
        log = self.calls()
        up, ready, mig = (
            log.find('up -d db redis'),
            log.find('pg_isready'),
            log.find('manage.py migrate'),
        )
        self.assertTrue(0 <= up < ready < mig, log)
        self.assertIn('-h 127.0.0.1', log, 'the initdb server listens on the socket only')

    def test_r447_a_db_that_never_comes_up_is_a_clear_error(self):
        r = self.run_sh('migrate', PG_READY_RC='1', VARIC_DB_WAIT='2')
        self.assertEqual(r.returncode, 1)
        self.assertIn('postgres did not become ready', r.stderr)
        self.assertNotIn('manage.py migrate', self.calls())

    # ── nginx -t validates config only, and a skipped extra is fatal by default ──
    def test_r448_nginx_check_pins_upstreams_to_loopback(self):
        r = self.run_sh('nginx_check')
        self.assertEqual(r.returncode, 0, r.stderr)
        log = self.calls()
        self.assertIn('extra_hosts', log)
        for host in ('backend:127.0.0.1', 'boxlink:127.0.0.1'):
            self.assertIn(host, log)

    def test_r448_a_skipped_extra_stops_the_update(self):
        out = '40-varic-site: WARNING skipped control-ssl.conf: missing /etc/x.pem\\nnginx: test is successful\\n'
        r = self.run_sh('nginx_check', NGINX_OUT=out)
        self.assertEqual(r.returncode, 1)
        self.assertIn('VARIC_ALLOW_SKIPPED_EXTRAS=1', r.stderr)

    def test_r448_a_skipped_extra_passes_when_allowed(self):
        out = '40-varic-site: WARNING skipped control-ssl.conf: missing /etc/x.pem\\n'
        r = self.run_sh('nginx_check', NGINX_OUT=out, VARIC_ALLOW_SKIPPED_EXTRAS='1')
        self.assertEqual(r.returncode, 0, r.stderr)

    # ── backup: refuse before filling the disk; no uncompressed volume copy ──
    def test_r449_backup_refuses_when_the_disk_is_too_small(self):
        r = self.run_sh('backup_now', FREE_KB='2000000', VOL_KB='1000000', DB_BYTES='0')
        self.assertEqual(r.returncode, 1)
        self.assertIn('not enough disk', r.stderr)
        self.assertNotIn('pg_dump', self.calls())
        self.assertEqual(os.listdir(os.path.join(self.repo, 'backups')), [])

    def test_r449_backup_streams_volumes_compressed(self):
        r = self.run_sh('backup_now')
        self.assertEqual(r.returncode, 0, r.stderr)
        (name,) = os.listdir(os.path.join(self.repo, 'backups'))
        with tarfile.open(os.path.join(self.repo, 'backups', name)) as t:
            members = sorted(m.name.lstrip('./') for m in t.getmembers() if m.isfile())
        self.assertEqual(members, ['COMMIT', 'db.sql', 'env.prod', 'volumes.tar.gz'])

    def test_r449_backup_holds_every_data_volume_the_backend_mounts(self):
        root = pathlib.Path(__file__).resolve().parents[3]
        backend = (root / 'docker-compose.prod.yml').read_text().split('\n  backend:\n')[1]
        backend = re.split(r'\n  \w[\w-]*:\n', backend)[0]
        data = set(re.findall(r'- (\w+):/app/\1$', backend, re.M))
        self.assertIn('project_rules', data)
        self.assertEqual(self.run_sh('backup_now').returncode, 0)
        (tar,) = [c for c in self.calls().splitlines() if '--entrypoint tar' in c]
        self.assertEqual(set(tar.split(' -cf - ')[1].split()), data)

    # ── the render sidecar is optional: its check warns, and never stops a deploy ──
    def test_a_healthy_sidecar_passes_the_render_check_quietly(self):
        self.stub('docker', RENDER_DOCKER)
        r = self.run_sh('renderer_check; echo REACHED')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('REACHED', r.stdout)
        self.assertNotIn('!!', r.stderr)
        self.assertIn(
            '--env-file .env.prod -f docker-compose.prod.yml exec -T backend', self.calls()
        )

    def test_a_docker_that_answers_nothing_is_not_a_pass(self):
        # The default stub prints nothing for these commands: silence must never read as sealed.
        r = self.run_sh('bash infra/scripts/renderer_smoke.sh')
        self.assertEqual(r.returncode, 1)
        for what in ('a PDF through the seam', 'not root', 'read-only', 'no outbound', 'no DNS'):
            self.assertIn(what, r.stderr)

    def test_each_broken_guarantee_fails_the_smoke_by_name(self):
        healthy = 'uid 10001\\nrootfs read-only\\ntcp blocked\\ndns blocked'
        for env, said in (
            (
                {'SEAM': "RENDER False  b'' no browser here could render_pdf"},
                'a PDF through the seam',
            ),
            ({'SEAM': "RENDER True playwright b'%PDF'"}, 'a PDF through the seam'),
            ({'PROBE': healthy.replace('10001', '0')}, 'not root'),
            ({'PROBE': healthy.replace('read-only', 'writable')}, 'read-only'),
            ({'PROBE': healthy.replace('tcp blocked', 'tcp open')}, 'no outbound'),
            ({'PROBE': healthy.replace('dns blocked', 'dns resolves')}, 'no DNS'),
            ({'INSPECT': '[] true none'}, 'cap_drop'),
            ({'INSPECT': '[ALL] false none'}, 'read_only'),
            ({'INSPECT': '[ALL] true bridge'}, 'network_mode'),
        ):
            self.stub('docker', RENDER_DOCKER)
            r = self.run_sh('bash infra/scripts/renderer_smoke.sh', **env)
            self.assertEqual(r.returncode, 1, (env, r.stdout))
            self.assertIn(f'FAIL {said}', r.stderr, env)

    def test_a_failed_render_check_warns_and_the_deploy_goes_on(self):
        r = self.run_sh('renderer_check; echo REACHED')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('REACHED', r.stdout)
        self.assertIn('!! ', r.stderr)
        self.assertIn('logs renderer', r.stderr)

    # ── restore-backup puts back exactly the archive it is given ──
    def decoy_backup(self):
        """A newer-named archive than the one update takes: restoring it would be a guess."""
        src = os.path.join(self.dir, 'decoy')
        os.makedirs(src)
        for name, body in (('db.sql', '-- decoy'), ('volumes.tar.gz', 'decoy')):
            with open(os.path.join(src, name), 'w') as fh:
                fh.write(body)
        os.makedirs(os.path.join(self.repo, 'backups'), mode=0o700)
        with tarfile.open(
            os.path.join(self.repo, 'backups', '99991231T235959Z.tar.gz'), 'w:gz'
        ) as t:
            t.add(src, arcname='.')

    def restored(self, what):
        with open(f'{self.log}.{what}', 'rb') as fh:
            return fh.read()

    def test_r449_restore_backup_puts_back_db_and_volumes_with_the_app_stopped(self):
        self.decoy_backup()
        r = self.run_sh('restore_backup backups/99991231T235959Z.tar.gz')
        self.assertEqual(r.returncode, 0, r.stderr)
        log = self.calls()
        self.assertTrue(
            0 <= log.find(' stop backend') < log.find('dropdb') < log.find('ON_ERROR_STOP'), log
        )
        self.assertEqual(self.restored('psql'), b'-- decoy')
        self.assertEqual(self.restored('volumes'), b'decoy')

    def test_r449_restore_backup_refuses_a_file_that_is_not_a_backup(self):
        r = self.run_sh('restore_backup .env.prod')
        self.assertEqual(r.returncode, 1)
        self.assertIn('not a varic backup', r.stderr)
        self.assertNotIn(' stop ', self.calls())


if __name__ == '__main__':
    unittest.main()
