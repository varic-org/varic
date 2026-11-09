"""A box on the server's own machine reaches the server only through nginx's 80/443 (R680).

Run: python3 -m unittest discover -s infra/scripts/tests -p test_box_isolation.py

infra/scripts/selfhost/box_isolation.sh runs for real against a fake `iptables` that keeps its
chains in a JSON file (so a re-run, a rename and a remove act on real state), plus fake
`docker`, `id` and `systemctl` on PATH. The rules read here are the rules a server would get.
"""

import json
import os
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SCRIPT = os.path.join(ROOT, 'infra', 'scripts', 'selfhost', 'box_isolation.sh')
SERVER = '172.18.0.0/16'
SERVER2 = '172.19.0.0/16'

# Just enough iptables: -N -X -F -E -A -I -D -C -S over {chain: [spec, ...]}. -X refuses a chain
# that is still jumped to or not empty, and -E carries the jumps with it, as the kernel does.
IPTABLES = r"""#!/usr/bin/env python3
import json, os, sys
path = os.environ['IPT_STATE']
st = json.load(open(path))
a = sys.argv[1:]
with open(os.environ['IPT_LOG'], 'a') as f:
    f.write(' '.join(a) + '\n')
op, chain, rest = a[0], a[1], a[2:]
BUILTIN = ('INPUT', 'OUTPUT', 'FORWARD')
def save():
    json.dump(st, open(path, 'w'))
def need():
    if chain not in st:
        sys.exit(1)
if op == '-N':
    if chain in st: sys.exit(1)
    st[chain] = []
elif op == '-X':
    need()
    if st[chain] or any(r.endswith('-j ' + chain) for c in st for r in st[c]): sys.exit(1)
    del st[chain]
elif op == '-F':
    need(); st[chain] = []
elif op == '-E':
    need()
    st[rest[0]] = st.pop(chain)
    for c in st:
        st[c] = [r[: -len(chain)] + rest[0] if r.endswith('-j ' + chain) else r for r in st[c]]
elif op == '-A':
    need(); st[chain].append(' '.join(rest))
elif op == '-I':
    need(); st[chain].insert(int(rest[0]) - 1, ' '.join(rest[1:]))
elif op in ('-D', '-C'):
    need()
    spec = ' '.join(rest)
    if spec not in st[chain]: sys.exit(1)
    if op == '-D': st[chain].remove(spec)
elif op == '-S':
    need()
    print(f'-P {chain} ACCEPT' if chain in BUILTIN else f'-N {chain}')
    for r in st[chain]: print(f'-A {chain} {r}')
if op not in ('-C', '-S'):
    save()
"""

DOCKER = r"""#!/bin/bash
case "$*" in
  "network ls"*) printf '%s\n' $NETS ;;
  "network inspect"*) eval "printf '%s ' \"\$SUBNET_${@: -1}\"" ;;
  "ps "*) printf '%b' "${PS_OUT:-}" ;;
esac
"""

# varic-host is uid 998, varic-runner 997 — unless BOX_GONE says the box was uninstalled.
ID = r"""#!/bin/bash
case "$*" in
  ''|-u) echo 0 ;;
  '-u varic-host') [ -z "${BOX_GONE:-}" ] && echo 998 || exit 1 ;;
  '-u varic-runner') [ -z "${BOX_GONE:-}" ] && echo 997 || exit 1 ;;
  *) exit 1 ;;
esac
"""


class BoxIsolationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        self.bin = os.path.join(self.d, 'bin')
        self.fs = os.path.join(self.d, 'fs')
        os.makedirs(self.bin)
        self.state = os.path.join(self.d, 'ipt.json')
        # What docker leaves behind: DOCKER-USER ending in RETURN.
        self.write_state({'INPUT': [], 'OUTPUT': [], 'FORWARD': [], 'DOCKER-USER': ['-j RETURN']})
        self.log = os.path.join(self.d, 'ipt.log')
        self.sysd = os.path.join(self.d, 'systemctl.log')
        for name, body in (
            ('iptables', IPTABLES),
            ('docker', DOCKER),
            ('id', ID),
            (
                'systemctl',
                f'#!/bin/bash\necho "$*" >>{self.sysd}\n'
                '[ "$1" != is-enabled ] || [ -e "$VARIC_ISOLATION_ROOT/etc/systemd/system/varic-box-isolation.service" ]\n',
            ),
        ):
            path = os.path.join(self.bin, name)
            with open(path, 'w') as f:
                f.write(body)
            os.chmod(path, 0o755)
        self.env = {'NETS': 'core1', 'SUBNET_core1': SERVER}

    def write_state(self, st):
        with open(self.state, 'w') as f:
            json.dump(st, f)

    def chains(self):
        with open(self.state) as f:
            return json.load(f)

    def run_verb(self, verb, **env):
        full = {
            'PATH': f'{self.bin}:/usr/bin:/bin',
            'IPT_STATE': self.state,
            'IPT_LOG': self.log,
            'VARIC_ISOLATION_ROOT': self.fs,
            **self.env,
            **env,
        }
        return subprocess.run(
            ['bash', SCRIPT, verb], env=full, capture_output=True, text=True, timeout=60
        )

    def ok(self, verb, **env):
        r = self.run_verb(verb, **env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def test_apply_walls_the_server_network_off_from_other_containers_and_box_users(self):
        self.ok('apply')
        st = self.chains()
        self.assertEqual(
            st['VARIC-SERVER'],
            [
                '-m conntrack --ctstate RELATED,ESTABLISHED -j RETURN',
                '-p tcp -m multiport --dports 80,443 -m conntrack --ctstate DNAT -j RETURN',
                '-j DROP',
            ],
        )
        # Containers on the server's own network never enter the chain; everyone else does.
        self.assertEqual(
            st['DOCKER-USER'], [f'! -s {SERVER} -d {SERVER} -j VARIC-SERVER', '-j RETURN']
        )
        self.assertCountEqual(
            st['OUTPUT'],
            [
                f'-d {SERVER} -m owner --uid-owner 998 -j VARIC-SERVER',
                f'-d {SERVER} -m owner --uid-owner 997 -j VARIC-SERVER',
            ],
        )
        self.assertNotIn('VARIC-SERVER-NEW', st)

    def test_apply_installs_itself_and_a_unit_that_rebuilds_the_rules_with_docker(self):
        self.ok('apply')
        with open(os.path.join(self.fs, 'etc/systemd/system/varic-box-isolation.service')) as f:
            unit = f.read()
        self.assertIn('PartOf=docker.service', unit)
        self.assertIn('ExecStart=/usr/local/sbin/varic-box-isolation rules', unit)
        self.assertTrue(
            os.access(os.path.join(self.fs, 'usr/local/sbin/varic-box-isolation'), os.X_OK)
        )
        with open(self.sysd) as f:
            self.assertIn('enable varic-box-isolation', f.read())

    def test_running_it_again_leaves_one_copy_of_every_rule(self):
        self.ok('apply')
        first = self.chains()
        self.ok('apply')
        self.ok('refresh')
        self.assertEqual(self.chains(), first)

    def test_a_re_run_never_leaves_a_moment_with_no_guard(self):
        self.ok('apply')
        open(self.log, 'w').close()
        self.ok('apply')
        with open(self.log) as f:
            log = [line.strip() for line in f]
        new = log.index(f'-I DOCKER-USER 1 ! -s {SERVER} -d {SERVER} -j VARIC-SERVER-NEW')
        old = log.index(f'-D DOCKER-USER ! -s {SERVER} -d {SERVER} -j VARIC-SERVER')
        built = log.index('-A VARIC-SERVER-NEW -j DROP')
        self.assertLess(built, new)
        self.assertLess(new, old)
        self.assertIn('-E VARIC-SERVER-NEW VARIC-SERVER', log)

    def test_a_new_subnet_replaces_the_old_one_and_every_server_network_is_covered(self):
        self.ok('apply')
        self.ok('apply', NETS='core1 core2', SUBNET_core1=SERVER2, SUBNET_core2='172.20.0.0/16')
        st = self.chains()
        self.assertNotIn(SERVER, json.dumps(st))
        self.assertIn(f'! -s {SERVER2} -d {SERVER2} -j VARIC-SERVER', st['DOCKER-USER'])
        self.assertIn('! -s 172.20.0.0/16 -d 172.20.0.0/16 -j VARIC-SERVER', st['DOCKER-USER'])
        self.assertEqual(len(st['OUTPUT']), 4)

    def test_a_box_uninstalled_later_leaves_the_server_guard_but_not_its_users(self):
        self.ok('apply')
        self.ok('refresh', BOX_GONE='1')
        st = self.chains()
        self.assertEqual(st['OUTPUT'], [])
        self.assertIn(f'! -s {SERVER} -d {SERVER} -j VARIC-SERVER', st['DOCKER-USER'])

    def test_remove_takes_every_rule_the_unit_and_the_installed_copy(self):
        self.ok('apply')
        self.ok('remove')
        self.assertEqual(
            self.chains(), {'INPUT': [], 'OUTPUT': [], 'FORWARD': [], 'DOCKER-USER': ['-j RETURN']}
        )
        self.assertFalse(
            os.path.exists(os.path.join(self.fs, 'etc/systemd/system/varic-box-isolation.service'))
        )
        self.assertFalse(
            os.path.exists(os.path.join(self.fs, 'usr/local/sbin/varic-box-isolation'))
        )
        self.ok('remove')  # twice is fine

    def test_refresh_does_nothing_where_it_was_never_applied(self):
        r = self.ok('refresh')
        self.assertIn('not applied', r.stdout)
        self.assertNotIn('VARIC-SERVER', self.chains())

    def test_no_server_network_means_no_guard_and_no_error(self):
        self.ok('apply')
        r = self.ok('apply', NETS='')
        self.assertIn('nothing to guard', r.stderr)
        self.assertNotIn('VARIC-SERVER', self.chains())
        self.assertEqual(self.chains()['DOCKER-USER'], ['-j RETURN'])

    def test_check_passes_only_when_every_rule_is_in(self):
        self.assertEqual(self.run_verb('check').returncode, 1)
        self.ok('apply')
        r = self.ok('check')
        self.assertIn('uid 998', r.stdout)
        # a compose network re-created outside varic: new subnet, old guard
        r = self.run_verb('check', SUBNET_core1=SERVER2)
        self.assertEqual(r.returncode, 1)
        self.assertIn(f'{SERVER2} NOT guarded', r.stdout)

    def test_check_fails_on_an_internal_port_published_to_the_host(self):
        self.ok('apply')
        front = 'varic-nginx-1 0.0.0.0:80->80/tcp, [::]:80->80/tcp, 0.0.0.0:443->443/tcp\\n'
        self.ok('check', PS_OUT=front + 'varic-backend-1 8000/tcp\\n')
        r = self.run_verb('check', PS_OUT=front + 'varic-db-1 127.0.0.1:5432->5432/tcp\\n')
        self.assertEqual(r.returncode, 1)
        self.assertIn('varic-db-1 publishes port 5432', r.stdout)

    def test_every_verb_refuses_without_root(self):
        self.write_state({'INPUT': [], 'OUTPUT': [], 'FORWARD': [], 'DOCKER-USER': []})
        with open(os.path.join(self.bin, 'id'), 'w') as f:
            f.write('#!/bin/bash\n[ "$*" = -u ] && echo 1000 || exit 1\n')
        for verb in ('apply', 'remove', 'rules', 'check'):
            r = self.run_verb(verb)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn('as root', r.stderr)


if __name__ == '__main__':
    unittest.main()
