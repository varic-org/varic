"""`varic-box`: is this box working, restart it, take it off this machine.

The real script runs here against a scratch directory that stands in for the machine's root
(`VARIC_BOX_ROOT`) and stand-in system commands that only record how they were called. The
stand-in `rm` refuses any path outside that scratch directory, so a mistake in the script or
in this file cannot remove anything real.
"""

import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / 'services/host_agent/varic_box.sh'
INSTALLER = ROOT / 'infra/scripts/install_host_agent.sh'

RECORD = '#!/bin/sh\nprintf \'%s %s\\n\' "$(basename "$0")" "$*" >> "$STUB_LOG"\n'
SYSTEMCTL = (
    RECORD
    + 'case "$1" in\n'
    + '  is-active) echo "$STUB_ACTIVE"; [ "$STUB_ACTIVE" = active ] ;;\n'
    + '  is-enabled) echo enabled ;;\n'
    + '  list-units) printf \'%s\' "$STUB_RUNNERS" ;;\n'
    + 'esac\n'
)
DOCKER = (
    RECORD
    + '[ -z "$STUB_DOCKER_DOWN" ] || { echo "Cannot connect to the Docker daemon" >&2; exit 1; }\n'
    + 'case "$1" in\n'
    + '  ps) printf \'%s\' "$STUB_CONTAINERS" ;;\n'
    + '  network) [ "$2" = inspect ] && echo "172.30.213.0/24 " ;;\n'
    + 'esac\nexit 0\n'
)
# Only ever inside the scratch root: anything else is a bug, and is refused loudly.
RM = (
    '#!/bin/sh\n'
    'for a in "$@"; do\n'
    '  case "$a" in -*) ;; "$STUB_ROOT"/*) ;; *) echo "REFUSED rm $a" >> "$STUB_LOG"; exit 9 ;; esac\n'
    'done\n'
    'exec /bin/rm "$@"\n'
)
ID = '#!/bin/sh\ncase "$1" in -u) echo "$STUB_UID" ;; *) grep -qx "$1" "$STUB_USERS" ;; esac\n'
USERDEL = (
    RECORD + 'for a in "$@"; do u="$a"; done\n'
    'grep -vx "$u" "$STUB_USERS" > "$STUB_USERS.new"; mv "$STUB_USERS.new" "$STUB_USERS"\n'
)

HOST_ENV = (
    'VARIC_URL=https://varic.example\n'
    'VARIC_HOST_TOKEN=vbh_secret_token\n'
    'VARIC_HOST_NAME=web-03\n'
    'VARIC_WORKSPACE_ROOT={workspaces}\n'
    'VARIC_HOST_MIN_FREE_GB=10\n'
)
PROGRAM = (
    'etc/systemd/system/varic-host-agent.service',
    'etc/systemd/system/varic-box-runner@.service',
    'etc/systemd/system/varic-box.slice',
    'etc/systemd/system/varic-box-runner@.service.d/memory.conf',
    'etc/systemd/system/varic-box.slice.d/memory.conf',
    'etc/systemd/system/varic-cage-egress.service',
    'usr/local/sbin/varic-cage-egress',
    'etc/sudoers.d/varic-host',
    'opt/varic-host/venv/bin/varic-host',
    'opt/varic-box/runner/bin/varic-runner',
    'etc/varic-host/versions',
    'etc/varic-box-runner/12.env',
    'usr/local/bin/varic-box',
    'run/varic-host/last-contact',
)
DATA = (
    'var/log/varic-box/12.log',
    'var/lib/varic-host/workspaces/7/repo/README.md',
    'var/lib/varic-runner/repos/7/README.md',
)
# Things on the same machine that are not the box's, some with names that look close.
NOT_OURS = (
    'opt/varic/docker-compose.yml',
    'etc/varic-hosting/site.conf',
    'etc/systemd/system/varic-web.service',
    'etc/sudoers.d/varic',
    'var/lib/varic-data/db.sqlite3',
    'srv/data/keep.txt',
)
CONTAINERS = (
    'aaa varic-setup-12-1759000000\n'
    'bbb varic-agent-4-9\n'
    'ccc varic-relay-0123456789\n'
    'ddd varic-backend-1\n'
    'eee varic-db-1\n'
    'fff postgres\n'
)


class BoxCtlCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root = self.tmp / 'root'
        self.log = self.tmp / 'calls.log'
        self.users = self.tmp / 'users'
        self.users.write_text('varic-host\nvaric-runner\nubuntu\n')
        stubs = self.tmp / 'bin'
        stubs.mkdir()
        for name, body in (
            ('systemctl', SYSTEMCTL),
            ('docker', DOCKER),
            ('rm', RM),
            ('id', ID),
            ('userdel', USERDEL),
            ('pkill', RECORD),
            # A real curl fails with 6, 7, 28...: never a tidy 1.
            ('curl', '#!/bin/sh\n[ "$STUB_REACHABLE" = 1 ] || exit "$STUB_CURL_FAIL"\n'),
            ('iptables', RECORD),
            ('podman', RECORD),
            ('runuser', RECORD),
            ('uname', '#!/bin/sh\necho Linux\n'),
            ('sleep', '#!/bin/sh\n'),
        ):
            (stubs / name).write_text(body)
            (stubs / name).chmod(0o755)
        self.stubs = stubs
        for rel in PROGRAM + DATA + NOT_OURS:
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('x')
        self.write_env('/var/lib/varic-host/workspaces')
        (self.root / 'run/varic-host/last-contact').write_text(f'{int(time.time())} 204\n')

    def write_env(self, workspaces):
        (self.root / 'etc/varic-host/host.env').write_text(HOST_ENV.format(workspaces=workspaces))

    def run_box(
        self,
        *args,
        uid='0',
        active='active',
        runners='',
        docker_down=False,
        reachable=True,
        curl_fail='6',
    ):
        env = {
            'PATH': f'{self.stubs}:/usr/bin:/bin',
            'VARIC_BOX_ROOT': str(self.root),
            'STUB_ROOT': str(self.root),
            'STUB_LOG': str(self.log),
            'STUB_USERS': str(self.users),
            'STUB_UID': uid,
            'STUB_ACTIVE': active,
            'STUB_RUNNERS': runners,
            'STUB_REACHABLE': '1' if reachable else '0',
            'STUB_CURL_FAIL': curl_fail,
            'STUB_CONTAINERS': CONTAINERS,
            'STUB_DOCKER_DOWN': '1' if docker_down else '',
            'HOME': str(self.tmp),
        }
        return subprocess.run(
            ['/bin/bash', str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=60
        )

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def left(self, rels):
        return [rel for rel in rels if (self.root / rel).exists()]


class Uninstall(BoxCtlCase):
    def test_everything_the_installer_put_there_is_gone(self):
        done = self.run_box('uninstall')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.left(PROGRAM), [])
        self.assertEqual(self.left(DATA), [])
        self.assertEqual(self.users.read_text().split(), ['ubuntu'])
        self.assertIn('The varic worker is off this machine.', done.stdout)

    def test_nothing_else_on_the_machine_is_touched(self):
        self.run_box('uninstall')
        self.assertEqual(self.left(NOT_OURS), list(NOT_OURS))
        self.assertFalse([c for c in self.calls() if c.startswith('REFUSED')], self.calls())

    def test_only_the_boxs_own_containers_are_removed(self):
        self.run_box('uninstall')
        removed = [c.split()[-1] for c in self.calls() if c.startswith('docker rm')]
        self.assertEqual(sorted(removed), ['aaa', 'bbb', 'ccc'])

    def test_the_agent_is_stopped_before_anything_is_removed(self):
        self.run_box('uninstall')
        calls = self.calls()
        stop = calls.index('systemctl stop varic-host-agent')
        first_removal = next(
            i for i, c in enumerate(calls) if c.startswith(('docker rm', 'userdel'))
        )
        self.assertLess(stop, first_removal)
        self.assertIn('systemctl disable varic-host-agent', calls)
        self.assertIn('systemctl stop varic-box-runner@*', calls)

    def test_run_a_second_time_it_finishes_cleanly(self):
        self.run_box('uninstall')
        again = self.run_box('uninstall')
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn('The varic worker is off this machine.', again.stdout)
        self.assertEqual(self.left(NOT_OURS), list(NOT_OURS))

    def test_a_docker_daemon_that_is_down_does_not_stop_it(self):
        done = self.run_box('uninstall', docker_down=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.left(PROGRAM + DATA), [])
        self.assertEqual(self.users.read_text().split(), ['ubuntu'])

    def test_keep_data_keeps_clones_chats_and_logs(self):
        done = self.run_box('uninstall', '--keep-data')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.left(PROGRAM), [])
        self.assertEqual(self.left(DATA), list(DATA))
        self.assertFalse([c for c in self.calls() if c.startswith('userdel -r')])

    def test_workspaces_moved_elsewhere_are_named_and_left(self):
        elsewhere = self.root / 'srv/data'
        self.write_env('/srv/data')
        done = self.run_box('uninstall')
        self.assertTrue((elsewhere / 'keep.txt').exists())
        self.assertIn('left /srv/data', done.stdout)

    def test_it_says_the_server_is_still_listed_in_varic(self):
        done = self.run_box('uninstall')
        self.assertIn('https://varic.example (web-03)', done.stdout)
        self.assertIn('now as offline', done.stdout)
        self.assertIn('Worker → Change → Remove', done.stdout)

    def test_without_root_nothing_happens(self):
        done = self.run_box('uninstall', uid='1000')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('sudo', done.stderr)
        self.assertEqual(self.left(PROGRAM + DATA), list(PROGRAM + DATA))
        self.assertEqual(self.calls(), [])

    def test_an_unknown_option_is_refused_before_anything_happens(self):
        done = self.run_box('uninstall', '--purge-everything')
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(self.left(PROGRAM + DATA), list(PROGRAM + DATA))
        self.assertEqual(self.calls(), [])


class Status(BoxCtlCase):
    def test_a_working_box_says_so_and_never_prints_its_token(self):
        done = self.run_box('status', runners='varic-box-runner@12.service loaded active running\n')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('agent running', done.stdout)
        self.assertIn('linked to https://varic.example', done.stdout)
        self.assertIn('web-03', done.stdout)
        self.assertIn('1 ticket or scan run(s) in progress', done.stdout)
        self.assertNotIn('vbh_secret_token', done.stdout + done.stderr)

    def test_it_names_the_release_and_the_runner_commit_the_installer_recorded(self):
        (self.root / 'etc/varic-host/versions').write_text(
            'runner=0123456789abcdef\nrelease=1.5.2\n'
        )
        done = self.run_box('status')
        self.assertIn('varic v1.5.2', done.stdout)
        self.assertIn('runner version 0123456789ab', done.stdout)

    def contact(self, seconds_ago, code):
        path = self.root / 'run/varic-host/last-contact'
        path.write_text(f'{int(time.time()) - seconds_ago} {code}\n')

    def test_a_box_the_server_just_answered_says_so(self):
        self.contact(7, 204)
        done = self.run_box('status')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertRegex(done.stdout, r'the server answered \d+ seconds ago')

    def test_a_machine_that_cannot_reach_its_server_fails_at_once(self):
        (self.root / 'run/varic-host/last-contact').unlink()
        done = self.run_box('status', reachable=False)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('this machine cannot reach https://varic.example', done.stdout)

    def test_however_curl_fails_it_is_the_same_answer(self):
        (self.root / 'run/varic-host/last-contact').unlink()
        for code in ('1', '6', '7', '28', '35', '60'):
            with self.subTest(curl_exit=code):
                done = self.run_box('status', reachable=False, curl_fail=code)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn('this machine cannot reach https://varic.example', done.stdout)

    def test_a_reachable_server_the_agent_stopped_hearing_from_fails(self):
        self.contact(900, 200)
        done = self.run_box('status')
        self.assertEqual(done.returncode, 1)
        self.assertIn('no answer from https://varic.example for 15 minutes', done.stdout)
        self.assertIn('sudo varic-box restart', done.stdout)

    def test_an_old_record_and_an_unreachable_server_names_the_network(self):
        self.contact(900, 200)
        done = self.run_box('status', reachable=False)
        self.assertEqual(done.returncode, 1)
        self.assertIn('this machine cannot reach https://varic.example', done.stdout)

    def test_a_box_whose_token_the_server_refused_fails_and_says_what_to_do(self):
        self.contact(20, 401)
        done = self.run_box('status')
        self.assertEqual(done.returncode, 1)
        self.assertIn("refused this worker's token", done.stdout)
        self.assertIn('Settings → Worker → Reinstall', done.stdout)

    def test_a_box_with_no_answer_recorded_yet_is_not_called_broken(self):
        (self.root / 'run/varic-host/last-contact').unlink()
        done = self.run_box('status')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('no answer from the server recorded yet', done.stdout)

    def test_a_stopped_agent_fails_and_says_how_to_start_it(self):
        done = self.run_box('status', active='inactive')
        self.assertEqual(done.returncode, 1)
        self.assertIn('sudo varic-box restart', done.stdout)
        self.assertIn('journalctl -u varic-host-agent', done.stdout)

    def test_a_machine_with_no_box_says_so(self):
        for rel in ('etc/varic-host/host.env', 'etc/systemd/system/varic-host-agent.service'):
            (self.root / rel).unlink()
        done = self.run_box('status')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('No varic worker is installed', done.stderr)


class Restart(BoxCtlCase):
    def test_it_restarts_the_agent_and_reports(self):
        done = self.run_box('restart')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('systemctl restart varic-host-agent', self.calls())
        self.assertIn('agent running', done.stdout)
        self.assertFalse([c for c in self.calls() if 'varic-box-runner' in c and 'stop' in c])

    def test_it_re_applies_the_setup_container_firewall_so_a_host_env_edit_lands(self):
        self.assertTrue((self.root / 'etc/systemd/system/varic-cage-egress.service').exists())
        self.run_box('restart')
        self.assertIn('systemctl restart varic-cage-egress', self.calls())

    def test_an_agent_that_does_not_stay_up_names_why_and_fails(self):
        """Live (test server): a bad VARIC_PRIVATE_ALLOW looped "agent activating", exit 0."""
        journal = self.stubs / 'journalctl'
        journal.write_text(
            '#!/bin/sh\n'
            'echo "Started varic-host-agent.service - varic worker agent."\n'
            "echo \"ERROR VARIC_PRIVATE_ALLOW: '10.0.0.0/8;x' is not an IP address or CIDR. "
            'Fix it in /etc/varic-host/host.env and restart."\n'
            'echo "varic-host-agent.service: Main process exited, code=exited, status=2/INVALIDARGUMENT"\n'
            'echo "varic-host-agent.service: Failed with result \'exit-code\'."\n'
        )
        journal.chmod(0o755)
        done = self.run_box('restart', active='activating')
        out = done.stdout + done.stderr
        self.assertEqual(done.returncode, 1, out)
        self.assertIn("'10.0.0.0/8;x' is not an IP address or CIDR", out)
        self.assertIn('/etc/varic-host/host.env', out)
        self.assertNotIn('Main process exited', out)

    def test_without_root_it_does_not_restart(self):
        done = self.run_box('restart', uid='1000')
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn('systemctl restart varic-host-agent', self.calls())


class InStepWithTheInstaller(unittest.TestCase):
    """Uninstall removes by constant, so every constant has to be one the installer uses."""

    def test_every_path_uninstall_removes_is_one_the_installer_names(self):
        installer = INSTALLER.read_text()
        named = {
            '/etc/systemd/system/varic-box-runner@.service',
            '/etc/systemd/system/varic-box.slice',
            'SLICE_DROPIN="/etc/systemd/system/varic-box.slice.d"',
            'RUNNER_DROPIN="/etc/systemd/system/varic-box-runner@.service.d"',
            '/usr/local/sbin/varic-cage-egress',
            '/usr/local/bin/varic-box',
            'UNIT="/etc/systemd/system/varic-host-agent.service"',
            'EGRESS_UNIT="/etc/systemd/system/varic-cage-egress.service"',
            'SUDOERS="/etc/sudoers.d/varic-host"',
            'VENV="/opt/varic-host/venv"',
            'RUNNER_ROOT="/opt/varic-box/runner"',
            'ETC_DIR="/etc/varic-host"',
            'BOX_ENV_DIR="/etc/varic-box-runner"',
            'BOX_LOG_DIR="/var/log/varic-box"',
            'RUNNER_HOME="/var/lib/varic-runner"',
            'WORKSPACE_ROOT_DEFAULT="/var/lib/varic-host/workspaces"',
            'AGENT_USER="varic-host"',
            'RUNNER_USER="varic-runner"',
            'CAGE_NET="varic-setup-cage"',
            'RuntimeDirectory=varic-host',
        }
        self.assertEqual([n for n in sorted(named) if n not in installer], [])

    def test_the_container_rule_is_the_agents_own(self):
        work = (ROOT / 'services/host_agent/work.py').read_text()
        self.assertIn(
            r"r'^varic-(setup-\d+-\d+|setup-p[a-z0-9-]+-w\d+|agent-.+|relay(-net)?(-[0-9a-f]{10})?)$'",
            work,
        )
        self.assertIn(
            "BOX_CONTAINER='^varic-(setup-[0-9]+-[0-9]+|setup-p[a-z0-9-]+-w[0-9]+|agent-.+|relay(-net)?(-[0-9a-f]{10})?)$'",
            SCRIPT.read_text(),
        )


if __name__ == '__main__':
    unittest.main()
