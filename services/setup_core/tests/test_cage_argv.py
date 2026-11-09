"""The hardening fragments both cages build their `podman run` from.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_cage_argv -v
"""

from __future__ import annotations

import unittest

from setup_core import cage_argv


class HardeningTest(unittest.TestCase):
    def test_every_flag_the_cage_design_names_is_emitted(self):
        argv = cage_argv.hardening_args(pids=512, mem_mb=2048, cpus=2.0, tmp_mb=256)
        self.assertEqual(
            argv,
            [
                '--cap-drop=ALL',
                '--security-opt=no-new-privileges',
                '--read-only',
                '--tmpfs',
                '/tmp:rw,size=256m,mode=1777',
                '--pids-limit',
                '512',
                '--memory',
                '2048m',
                '--memory-swap',
                '2048m',
                '--cpus',
                '2.0',
            ],
        )

    def test_swap_is_off_by_making_it_equal_to_memory(self):
        argv = cage_argv.hardening_args(pids=1, mem_mb=1024, cpus=1, tmp_mb=1)
        self.assertEqual(argv[argv.index('--memory') + 1], argv[argv.index('--memory-swap') + 1])


class OciRuntimeTest(unittest.TestCase):
    def test_gvisor_is_selected_by_name(self):
        self.assertEqual(cage_argv.oci_runtime_args('runsc'), ['--runtime', 'runsc'])

    def test_the_defaults_emit_nothing(self):
        for name in ('', 'default', 'crun', 'runc', None):
            self.assertEqual(cage_argv.oci_runtime_args(name), [], repr(name))


class EgressTest(unittest.TestCase):
    def test_a_network_brings_no_dns_with_it(self):
        self.assertEqual(
            cage_argv.egress_args('varic-cage-egress'),
            ['--network', 'varic-cage-egress', '--dns=none'],
        )

    def test_no_network_means_the_default_network(self):
        self.assertEqual(cage_argv.egress_args(''), [])

    def test_the_proxy_hint_covers_every_reader_and_spares_loopback(self):
        env = cage_argv.proxy_env('http://10.89.0.10:8118')
        self.assertEqual(env['HTTP_PROXY'], 'http://10.89.0.10:8118')
        self.assertEqual(env['HTTPS_PROXY'], 'http://10.89.0.10:8118')
        self.assertEqual(env['NPM_CONFIG_HTTPS_PROXY'], 'http://10.89.0.10:8118')
        self.assertEqual(env['NO_PROXY'], 'localhost,127.0.0.1,::1')
        self.assertEqual(cage_argv.proxy_env(''), {})


if __name__ == '__main__':
    unittest.main()
