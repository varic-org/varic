"""The installed layout's `varic _setup` / `_apply` / `rollback` (infra/scripts/selfhost/release.sh)
under stubbed host tools. R679 + R448: an update from release to release runs nginx -t → stop →
backup → migrate → up → health, moves `current`/`previous` only once healthy, and a failure
rolls back in the OLD release directory with this update's own backup.

Hermetic: VARIC_ROOT points /opt/varic, /etc/varic and /var/lib/varic into a temp dir; docker,
curl, df, id are stubs (selfhost_harness.py) and every docker call logs the release it ran from.

    python3 -m unittest discover -s infra/scripts/tests -p test_selfhost_release.py
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from selfhost_harness import CURL, DF, DOCKER, ROOT

RELEASE_DOCKER = DOCKER.replace(
    """printf '%s\\n' "$*" >>"$STUB_LOG"\n""",
    """printf '%s| %s\\n' "$(basename "$PWD")" "$*" >>"$STUB_LOG"\ncase "$*" in *"nginx -t"*) [ "${NGINX_RC:-0}" = 0 ] || exit 1 ;; esac\n""",
    1,
)
assert RELEASE_DOCKER != DOCKER

SOURCED = (
    'set -euo pipefail; REPO_DIR="$PWD"; export VARIC_BACKUP_DIR="$VARIC_ROOT/var/lib/varic/backups"\n'
    'for f in lib env preflight tls backup trial release; do . infra/scripts/selfhost/$f.sh; done\n'
    'SELF=varic\n'
    'renderer_check() { echo "renderer_check" >>"$STUB_LOG"; }\n'
)

SETUP_FAKES = (
    ''.join(
        f'{f}() {{ echo "{f}${{*:+ $*}}" >>"$STUB_LOG"; }}\n'
        for f in (
            'install_deps require_compose ensure_memory require_ports_free check_dns migrate ensure_cert'
            ' install_varic_backup_timer box_script_check box_add mkdir'
        ).split()
    )
    + 'install_renew_hook() { echo "install_renew_hook $VARIC_HOOK_DIR" >>"$STUB_LOG"; }\nhealth() { echo "health $1" >>"$STUB_LOG"; }\n'
)


class Release(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.realpath(tmp.name)
        self.root = os.path.join(self.dir, 'root')
        self.opt = os.path.join(self.root, 'opt', 'varic')
        self.env = os.path.join(self.root, 'etc', 'varic', 'varic.env')
        os.makedirs(os.path.dirname(self.env))
        self.old = self.release('0.3.0')
        self.new = self.release('0.3.1')
        os.symlink(self.old, os.path.join(self.opt, 'current'))
        self.bin = os.path.join(self.dir, 'bin')
        os.mkdir(self.bin)
        self.log = os.path.join(self.dir, 'calls.log')
        open(self.log, 'w').close()
        for name, body in {
            'docker': RELEASE_DOCKER,
            'curl': CURL,
            'df': DF,
            'id': '#!/bin/sh\necho 0\n',
            'git': '#!/bin/sh\nexit 128\n',
        }.items():
            path = os.path.join(self.bin, name)
            with open(path, 'w') as fh:
                fh.write(body)
            os.chmod(path, 0o755)

    def release(self, version):
        d = os.path.join(self.opt, 'releases', version)
        shutil.copytree(
            os.path.join(ROOT, 'infra', 'scripts', 'selfhost'),
            os.path.join(d, 'infra', 'scripts', 'selfhost'),
        )
        for f in ('renderer_smoke.sh',):
            shutil.copy(
                os.path.join(ROOT, 'infra', 'scripts', f), os.path.join(d, 'infra', 'scripts')
            )
        shutil.copy(os.path.join(ROOT, '.env.prod.example'), d)
        with open(os.path.join(d, 'VERSION'), 'w') as fh:
            fh.write(version + '\n')
        os.symlink(self.env, os.path.join(d, '.env.prod'))
        return d

    def run_in(self, cwd, script, **env):
        full = {
            'PATH': f'{self.bin}:/usr/bin:/bin',
            'HOME': self.dir,
            'COPYFILE_DISABLE': '1',
            'STUB_LOG': self.log,
            'FREE_KB': str(100 * 1024 * 1024),
            'VARIC_ROOT': self.root,
            'VARIC_HEALTH_TRIES': '1',
            **env,
        }
        return subprocess.run(
            ['bash', '-c', SOURCED + script],
            cwd=cwd,
            env=full,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def lines(self):
        with open(self.log) as fh:
            return fh.read().splitlines()

    def link(self, name):
        return os.readlink(os.path.join(self.opt, name))

    def installed(self):
        with open(self.env, 'w') as fh:
            fh.write('VARIC_DOMAIN=varic.example.com\nPOSTGRES_USER=u\n')

    # ── update ──
    def test_r679_update_runs_the_safe_order_then_moves_current(self):
        self.installed()
        r = self.run_in(self.new, 'apply_release')
        self.assertEqual(r.returncode, 0, r.stderr)
        log = [ln for ln in self.lines() if ln.startswith('0.3.1| ')]
        want = [
            'nginx nginx -t',
            'stop backend',
            'pg_dump',
            'manage.py migrate',
            'prod.yml up -d',
            'restart nginx',
        ]
        at = [
            next(
                i for i, ln in enumerate(log) if ln.endswith(w) or w in ln and w != 'prod.yml up -d'
            )
            for w in want
        ]
        self.assertEqual(at, sorted(at), log)
        self.assertFalse(
            any(ln.startswith('0.3.0| ') for ln in self.lines()), 'nothing ran in the old release'
        )
        self.assertEqual(self.link('current'), self.new)
        self.assertEqual(self.link('previous'), self.old)
        with open(os.path.join(self.new, '.update-backup')) as fh:
            came_from, backup = fh.read().split()
        self.assertEqual(came_from, '0.3.0')
        self.assertTrue(
            backup.startswith(os.path.join(self.root, 'var', 'lib', 'varic', 'backups'))
        )
        self.assertTrue(os.path.isfile(backup), 'the backup is outside every release directory')

    def test_r679_bad_nginx_config_changes_nothing(self):
        self.installed()
        r = self.run_in(self.new, 'apply_release', NGINX_RC='1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('nothing was migrated or restarted', r.stderr)
        log = '\n'.join(self.lines())
        self.assertNotIn('stop backend', log)
        self.assertEqual(self.link('current'), self.old)

    def test_r679_unhealthy_update_rolls_back_in_the_old_release_with_its_backup(self):
        self.installed()
        r = self.run_in(self.new, 'apply_release', CURL_FAIL='2')
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn('failed at: health', r.stderr)
        self.assertIn('database: restored from', r.stderr)
        old = [ln for ln in self.lines() if ln.startswith('0.3.0| ')]
        self.assertTrue(any('ON_ERROR_STOP' in ln for ln in old), old)
        self.assertTrue(
            any(
                ln == '0.3.0| compose --env-file .env.prod -f docker-compose.prod.yml up -d'
                for ln in old
            ),
            old,
        )
        self.assertEqual(self.link('current'), self.old, '`current` never moved')
        self.assertFalse(os.path.lexists(os.path.join(self.opt, 'previous')))

    def test_r679_manual_rollback_goes_back_to_previous_with_the_update_backup(self):
        self.installed()
        self.assertEqual(self.run_in(self.new, 'apply_release').returncode, 0)
        r = self.run_in(self.new, 'rollback_release --yes')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('everything written since is LOST', r.stderr)
        self.assertEqual(self.link('current'), self.old)
        self.assertEqual(self.link('previous'), self.new)
        old = [ln for ln in self.lines() if ln.startswith('0.3.0| ')]
        self.assertTrue(any('ON_ERROR_STOP' in ln for ln in old), old)

    def test_r679_rollback_without_a_terminal_needs_yes(self):
        self.installed()
        self.assertEqual(self.run_in(self.new, 'apply_release').returncode, 0)
        r = self.run_in(self.new, 'rollback_release </dev/null')
        self.assertEqual(r.returncode, 1)
        self.assertIn('--yes', r.stderr)
        self.assertEqual(self.link('current'), self.new)

    def test_r679_a_second_rollback_goes_forward_as_an_update_never_restoring(self):
        self.installed()
        self.assertEqual(self.run_in(self.new, 'apply_release').returncode, 0)
        self.assertEqual(self.run_in(self.new, 'rollback_release --yes').returncode, 0)
        open(self.log, 'w').close()
        r = self.run_in(self.old, 'rollback_release --yes')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('as an update', r.stdout)
        log = '\n'.join(self.lines())
        self.assertNotIn('ON_ERROR_STOP', log, 'the pre-0.3.1 backup never lands under 0.3.1')
        self.assertIn(
            '0.3.1| compose --env-file .env.prod -f docker-compose.prod.yml run --rm -T backend python manage.py migrate',
            log,
        )
        self.assertEqual(self.link('current'), self.new)
        self.assertEqual(self.link('previous'), self.old)

    def test_r679_start_migrates_before_up(self):
        self.installed()
        r = self.run_in(self.old, 'ensure_release')
        self.assertEqual(r.returncode, 0, r.stderr)
        log = '\n'.join(self.lines())
        self.assertLess(log.index('manage.py migrate'), log.rindex('prod.yml up -d'))

    def test_r679_box_isolation_is_applied_after_the_new_stack_is_up(self):
        self.installed()
        with open(
            os.path.join(self.new, 'infra', 'scripts', 'selfhost', 'box_isolation.sh'), 'w'
        ) as fh:
            fh.write('echo "box_isolation $1" >>"$STUB_LOG"\n')
        r = self.run_in(self.new, 'apply_release')
        self.assertEqual(r.returncode, 0, r.stderr)
        log = self.lines()
        up = max(i for i, ln in enumerate(log) if ln.endswith('prod.yml up -d'))
        self.assertGreater(log.index('box_isolation apply'), up)

    # ── celery (1.0.0: three containers crash-looped 18 days behind a green health) ──
    def test_workers_check_pings_each_worker_by_its_own_node_and_only_watches_beat(self):
        self.installed()
        r = self.run_in(self.new, 'workers_check', VARIC_WORKERS_WAIT='10')
        self.assertEqual(r.returncode, 0, r.stderr)
        for svc in (
            'celery: running, answers ping',
            'celery-checks: running, answers ping',
            'celery-beat: running, no restart',
        ):
            self.assertIn(f'  ok   {svc}', r.stdout)
        pings = [ln for ln in self.lines() if 'inspect ping' in ln]
        self.assertEqual(len(pings), 2, pings)
        self.assertEqual(
            {ln.split('exec -T ')[1].split(' ')[0] for ln in pings}, {'celery', 'celery-checks'}
        )
        for ln in pings:
            self.assertIn('celery -A config inspect ping -d "celery@$HOSTNAME" --timeout 10', ln)
        self.assertNotIn(
            'exec -T celery-beat', '\n'.join(self.lines()), 'beat is a scheduler: nothing to ping'
        )

    def test_workers_check_dies_at_once_on_a_restarting_container_with_its_log(self):
        self.installed()
        r = self.run_in(
            self.new, 'workers_check', RESTARTING='celery-checks', VARIC_WORKERS_WAIT='60'
        )
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn('  xx   celery-checks: restarting 3', r.stderr)
        self.assertIn('kombu.exceptions.VersionMismatch', r.stderr)
        self.assertIn('celery celery-checks is not up', r.stderr)
        self.assertIn('prod.yml logs --tail 20 celery-checks', '\n'.join(self.lines()))

    def test_workers_check_dies_when_a_worker_never_answers_its_ping(self):
        self.installed()
        r = self.run_in(self.new, 'workers_check', PING_FAIL='celery', VARIC_WORKERS_WAIT='0')
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn('  ok   celery-checks: running, answers ping', r.stdout)
        self.assertIn('  xx   celery: running, no answer to ping after 0s', r.stderr)
        self.assertIn('kombu.exceptions.VersionMismatch', r.stderr)

    def test_r679_an_update_whose_worker_crash_loops_rolls_back(self):
        self.installed()
        r = self.run_in(self.new, 'apply_release', RESTARTING='celery', WORKERS_BAD_IN='0.3.1')
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn('failed at: workers', r.stderr)
        self.assertIn('kombu.exceptions.VersionMismatch', r.stderr)
        self.assertIn('database: restored from', r.stderr)
        self.assertEqual(self.link('current'), self.old, '`current` never moved')
        old = [ln for ln in self.lines() if ln.startswith('0.3.0| ')]
        self.assertTrue(
            any('inspect ping' in ln for ln in old), 'the rolled-back workers are checked too'
        )

    # ── first install ──
    def test_r679_setup_writes_etc_varic_and_runs_from_images(self):
        os.makedirs(os.path.join(self.root, 'etc', 'systemd', 'system'))
        r = self.run_in(
            self.new,
            SETUP_FAKES
            + 'setup_release --domain varic.example.com --email ops@example.com --box 1',
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.env) as fh:
            env = fh.read()
        self.assertIn('VARIC_DOMAIN=varic.example.com', env)
        self.assertIn(f'VARIC_DATA_DIR={self.root}/var/lib/varic', env)
        self.assertEqual(os.stat(self.env).st_mode & 0o777, 0o600)
        log = self.lines()
        self.assertFalse(any(' build' in ln for ln in log), 'nothing is built on the server')
        self.assertIn(
            f'install_renew_hook {self.opt}/current', log, 'the renew hook follows `current`'
        )
        self.assertIn('box_add', log)
        self.assertLess(log.index('box_script_check varic.example.com'), log.index('box_add'))
        self.assertTrue(os.path.exists(os.path.join(self.opt, '.installed')))

    def test_r679_a_failed_box_never_loses_the_admin_password(self):
        os.makedirs(os.path.join(self.root, 'etc', 'systemd', 'system'))
        fail = 'box_add() { echo box_add >>"$STUB_LOG"; die "box broke"; }\n'
        r = self.run_in(
            self.new, SETUP_FAKES + fail + 'setup_release --trial --ip 203.0.113.7 --box 1'
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Sign in as: admin@203-0-113-7.invalid', r.stdout)
        self.assertIn('Password:', r.stdout)
        self.assertIn('sudo varic worker add', r.stderr)
        self.assertTrue(
            os.path.exists(os.path.join(self.opt, '.installed')), 'the server is installed'
        )

    def test_r679_setup_without_box_adds_none_and_says_how(self):
        r = self.run_in(self.new, SETUP_FAKES + 'setup_release --trial --ip 203.0.113.7 --box 0')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn('box_add', self.lines())
        self.assertIn('sudo varic worker add', r.stdout)
        self.assertIn('sudo varic set-domain', r.stderr)

    def test_a_first_install_over_an_earlier_installs_database_volume_stops_before_touching_it(
        self,
    ):
        r = self.run_in(
            self.new, SETUP_FAKES + 'setup_release --trial --ip 203.0.113.7 --box 0', OLD_VOLUME='1'
        )
        self.assertEqual(r.returncode, 1)
        self.assertIn('docker volume varic_postgres_data', r.stderr)
        self.assertIn('docker volume rm varic_postgres_data', r.stderr)
        self.assertIn('Restore onto a fresh server', r.stderr)
        self.assertFalse(
            os.path.exists(self.env), 'no env was written for a database it cannot open'
        )
        log = self.lines()
        self.assertNotIn('migrate', log)
        self.assertFalse(any(' up -d' in ln for ln in log), 'nothing started')

    def test_a_restore_or_a_rerun_with_its_env_in_place_is_not_a_first_install(self):
        self.installed()
        r = self.run_in(
            self.new,
            SETUP_FAKES
            + 'setup_release --domain varic.example.com --email ops@example.com --box 0',
            OLD_VOLUME='1',
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('migrate', self.lines())

    def test_r679_setup_never_rewrites_the_env_for_another_domain(self):
        self.installed()
        r = self.run_in(
            self.new,
            SETUP_FAKES + 'setup_release --domain other.example.com --email a@b.co --box 0',
        )
        self.assertEqual(r.returncode, 1)
        self.assertIn('never rewritten', r.stderr)


class VaricWorkerCommand(unittest.TestCase):
    """`varic worker add` runs a worker on this machine; `varic box add` stays as its alias."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        lib = os.path.join(self.tmp, 'infra', 'scripts', 'selfhost')
        os.makedirs(lib)
        os.makedirs(os.path.join(self.tmp, 'infra', 'selfhost'))
        os.makedirs(os.path.join(self.tmp, 'bin'))
        shutil.copy(
            os.path.join(ROOT, 'infra', 'selfhost', 'varic'),
            os.path.join(self.tmp, 'infra', 'selfhost'),
        )
        for f in ('lib', 'env', 'preflight', 'tls', 'backup', 'trial'):
            open(os.path.join(lib, f + '.sh'), 'w').close()
        with open(os.path.join(lib, 'release.sh'), 'w') as fh:
            fh.write(
                'OPT="$VARIC_ROOT/opt"\ndie() { echo "$*" >&2; exit 1; }\nbox_add() { echo BOX_ADD; }\n'
            )
        flock = os.path.join(self.tmp, 'bin', 'flock')
        with open(flock, 'w') as fh:
            fh.write('#!/bin/sh\nexit 0\n')
        os.chmod(flock, 0o755)

    def varic(self, *args):
        env = {
            **os.environ,
            'VARIC_ROOT': self.tmp,
            'PATH': os.path.join(self.tmp, 'bin') + ':' + os.environ['PATH'],
        }
        cli = os.path.join(self.tmp, 'infra', 'selfhost', 'varic')
        return subprocess.run(['bash', cli, *args], capture_output=True, text=True, env=env)

    def test_worker_add_and_its_box_alias_both_add_one(self):
        for word in ('worker', 'box'):
            r = self.varic(word, 'add')
            self.assertEqual((r.returncode, r.stdout.strip()), (0, 'BOX_ADD'), r.stderr)

    def test_help_names_worker_add_never_box(self):
        r = self.varic('nope')
        self.assertIn('varic worker add', r.stdout)
        self.assertNotIn('box', r.stdout)

    def test_a_bare_worker_says_the_worker_usage(self):
        r = self.varic('worker')
        self.assertEqual(r.returncode, 1)
        self.assertIn('usage: varic worker add', r.stderr)


if __name__ == '__main__':
    unittest.main()
