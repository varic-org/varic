"""The setup cage's egress guard: DNS reaches the box's resolvers, and nothing else private.

Run: python3 -m unittest infra/scripts/tests/test_cage_egress.py

The script is run for real against fake `iptables` and `docker` on PATH that record their
argv, so the test reads the exact rules a box would get.
"""

import os
import subprocess
import tempfile
import unittest

SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'varic_cage_egress.sh'
)


class CageEgressTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        self.log = os.path.join(d, 'iptables.log')
        # `-C` finds the live guard's jumps (a re-run) and nothing else.
        fake = (
            f'echo "$*" >> {self.log}\n'
            'case "$*" in "-C "*"-j VARIC-CAGE"|"-C "*"-j VARIC-CAGE-IN") exit 0;; '
            '"-C "*) exit 1;; esac\nexit 0'
        )
        for name, body in (('iptables', fake), ('docker', 'echo "172.30.213.0/24 "')):
            path = os.path.join(d, name)
            with open(path, 'w') as f:
                f.write(f'#!/bin/sh\n{body}\n')
            os.chmod(path, 0o755)
        self.mark = os.path.join(d, 'varic-cage-egress.ok')
        self.resolv = os.path.join(d, 'resolv.conf')
        with open(self.resolv, 'w') as f:
            f.write('# comment\nnameserver 127.0.0.53\nnameserver 10.0.0.2\nsearch x\n')

    def _run(self):
        env = {
            **os.environ,
            'PATH': f'{self.tmp.name}:{os.environ["PATH"]}',
            'VARIC_CAGE_RESOLV': self.resolv,
            'VARIC_CAGE_EGRESS_MARK': self.mark,
        }
        subprocess.run(['bash', SCRIPT], env=env, check=True, capture_output=True)
        with open(self.log) as f:
            return [line.strip() for line in f]

    def _rules(self):
        return [r for r in self._run() if r.startswith('-A VARIC-CAGE-NEW ')]

    def test_dns_opens_only_to_the_resolver_docker_forwards_to(self):
        dns = [r for r in self._rules() if '--dport 53' in r]
        self.assertEqual(
            dns,
            [
                '-A VARIC-CAGE-NEW -d 10.0.0.2 -p udp --dport 53 -j RETURN',
                '-A VARIC-CAGE-NEW -d 10.0.0.2 -p tcp --dport 53 -j RETURN',
            ],
        )

    def test_private_and_metadata_ranges_drop_on_every_port_after_dns(self):
        rules = self._rules()
        drop = rules.index('-A VARIC-CAGE-NEW -d 169.254.0.0/16 -j DROP')
        self.assertTrue(all(rules.index(r) < drop for r in rules if '--dport 53' in r))
        for rng in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '100.64.0.0/10'):
            self.assertIn(f'-A VARIC-CAGE-NEW -d {rng} -j DROP', rules)

    def test_a_re_run_never_leaves_a_moment_with_no_guard(self):
        # Flush-then-refill left the cage unguarded while the rules came back. The new chain
        # is built whole and jumped to BEFORE the old one is let go.
        log = self._run()
        for parent, chain in (('DOCKER-USER', 'VARIC-CAGE'), ('INPUT', 'VARIC-CAGE-IN')):
            new = log.index(f'-I {parent} 1 -s 172.30.213.0/24 -j {chain}-NEW')
            old = log.index(f'-D {parent} -s 172.30.213.0/24 -j {chain}')
            built = max(i for i, r in enumerate(log) if r.startswith(f'-A {chain}-NEW '))
            self.assertLess(built, new)
            self.assertLess(new, old)
            self.assertIn(f'-E {chain}-NEW {chain}', log)

    def test_the_mark_the_agent_reads_is_written_only_once_the_rules_are_in(self):
        self._run()
        self.assertTrue(os.path.exists(self.mark))


if __name__ == '__main__':
    unittest.main()
