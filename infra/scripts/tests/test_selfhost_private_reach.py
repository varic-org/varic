"""R797 on the app server: the host CLI hands the backend its HOST's own addresses, and judges
VARIC_PRIVATE_ALLOW before it replaces anything running.

Both from a live test server: inside its container the backend saw only its own networks,
so a broad list let it dial the host's docker bridges and tailnet address; and a bad entry
was a raw traceback from `sudo varic start`. Stubbed host (selfhost_release_base): docker
and ip only record and answer from canned output.

    python3 -m unittest discover -s infra/scripts/tests -p test_selfhost_private_reach.py
"""

import os
import re
import unittest

import selfhost_release_base as base
from selfhost_harness import ROOT

# `ip -o addr show` on a server with docker, a worker's cage bridge, Tailscale, ZeroTier and
# WireGuard.
IP_ADDR = r"""1: lo    inet 127.0.0.1/8 scope host lo\       valid_lft forever preferred_lft forever
1: lo    inet6 ::1/128 scope host noprefixroute \       valid_lft forever preferred_lft forever
2: eth0    inet 203.0.113.7/24 brd 203.0.113.255 scope global eth0\       valid_lft forever preferred_lft forever
3: docker0    inet 172.17.0.1/16 brd 172.17.255.255 scope global docker0\       valid_lft forever preferred_lft forever
4: tailscale0    inet 100.64.12.47/32 scope global tailscale0\       valid_lft forever preferred_lft forever
4: tailscale0    inet6 fd7a:115c:a1e0::4f01:8d2f/128 scope global \       valid_lft forever preferred_lft forever
5: ztabcdef12    inet 10.147.17.4/24 brd 10.147.17.255 scope global ztabcdef12\       valid_lft forever preferred_lft forever
6: wg0    inet 10.8.0.1/24 scope global wg0\       valid_lft forever preferred_lft forever
"""

NETWORKS = r"""case "$*" in
  "network ls -q") printf 'n1\nn2\nn3\n' ;;
  *"network inspect"*n1) echo '172.17.0.0/16 172.17.0.1 ' ;;
  *"network inspect"*n2) echo '172.30.213.0/24 172.30.213.1 ' ;;
  *"network inspect"*n3) echo '172.18.0.0/16 172.18.0.1 fd00:18::/64  ' ;;
  *mint_box_token*) echo vbx_canary ;;
  *credentials_core.private_reach*)
    [ -z "${BAD_ALLOW:-}" ] || { echo "VARIC_PRIVATE_ALLOW: '10.0.0.0/8;x' is not an IP address or CIDR." >&2; exit 1; } ;;
esac
"""


class HostAddresses(base.Release):
    def setUp(self):
        super().setUp()
        with open(os.path.join(self.bin, 'docker')) as fh:
            docker = fh.read()
        head, rest = docker.split('\n', 1)
        for name, body in (
            ('docker', f'{head}\n{NETWORKS}{rest}'),
            ('ip', f'#!/bin/bash\n[ "$*" = "-o addr show" ] && cat <<\'EOF\'\n{IP_ADDR}EOF\n'),
        ):
            path = os.path.join(self.bin, name)
            with open(path, 'w') as fh:
                fh.write(body)
            os.chmod(path, 0o755)
        self.installed()

    def test_every_interface_address_and_docker_network_is_listed(self):
        r = self.run_in(self.old, 'host_addresses')
        self.assertEqual(r.returncode, 0, r.stderr)
        got = set(r.stdout.strip().split(','))
        for want in (
            '203.0.113.7/32', '172.17.0.1/32', '100.64.12.47/32', '10.147.17.4/32',
            '10.8.0.1/32', 'fd7a:115c:a1e0::4f01:8d2f/128', '172.17.0.0/16', '172.30.213.0/24',
            '172.30.213.1', '172.18.0.0/16', 'fd00:18::/64',
        ):  # fmt: skip
            self.assertIn(want, got)
        self.assertNotIn('', got)
        self.assertNotIn('10.147.17.0/24', got, 'the LAN an interface sits on is not its own')

    def test_start_writes_them_for_the_backend_image_beside_the_release(self):
        r = self.run_in(self.old, 'ensure_release')
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.old, '.env.host')) as fh:
            line = fh.read().strip()
        self.assertRegex(line, r'^VARIC_HOST_NEVER=\S+$')
        self.assertIn('100.64.12.47/32', line)
        self.assertIn('172.30.213.0/24', line)
        with open(self.env) as fh:
            self.assertNotIn('VARIC_HOST_NEVER', fh.read(), "the operator's file is not edited")

    def test_a_bad_list_stops_start_with_one_line_and_leaves_the_stack_running(self):
        r = self.run_in(self.old, 'ensure_release', BAD_ALLOW='1')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("'10.0.0.0/8;x' is not an IP address or CIDR", r.stderr)
        self.assertIn('keeps running with its previous settings', r.stderr)
        self.assertNotIn('Traceback', r.stderr)
        log = '\n'.join(self.lines())
        for step in ('manage.py migrate', 'up -d', 'stop', 'restart'):
            self.assertNotIn(step, log)

    def test_a_bad_list_stops_an_update_before_anything_is_stopped(self):
        r = self.run_in(self.new, 'apply_release', BAD_ALLOW='1')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("'10.0.0.0/8;x'", r.stderr)
        log = '\n'.join(self.lines())
        self.assertNotIn('stop backend', log)
        self.assertNotIn('manage.py migrate', log)
        self.assertEqual(self.link('current'), self.old)

    def test_a_worker_added_here_makes_the_app_learn_its_new_network(self):
        with open(self.env, 'a') as fh:
            fh.write(
                'VARIC_PRIVATE_ALLOW=172.16.0.0/12\nPUBLIC_APP_URL=https://varic.example.com\n'
            )
        path = os.path.join(self.bin, 'curl')
        with open(path, 'w') as fh:
            fh.write('#!/bin/bash\necho "echo worker-installed"\n')
        r = self.run_in(self.old, 'box_add')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('worker-installed', r.stdout)
        self.assertTrue(os.path.exists(os.path.join(self.old, '.env.host')))
        self.assertTrue(self.lines()[-1].endswith('restart nginx'), self.lines())
        self.assertTrue(any(ln.endswith('prod.yml up -d') for ln in self.lines()))


class EveryBackendImageServiceGetsThem(unittest.TestCase):
    def test_each_service_with_the_env_file_also_reads_the_host_file(self):
        with open(os.path.join(ROOT, 'docker-compose.prod.yml'), encoding='utf-8') as fh:
            text = fh.read()
        blocks = re.findall(r'(?m)^    env_file:\n((?:      .*\n)+)', text)
        self.assertGreaterEqual(len(blocks), 6)
        for block in blocks:
            with self.subTest(block=block):
                self.assertIn('- path: .env.host\n        required: false', block)


if __name__ == '__main__':
    unittest.main()
