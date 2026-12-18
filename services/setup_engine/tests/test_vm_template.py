"""`vm_template.Lima` against a fake `limactl` that records its argv and keeps instances in a
JSON file. The live proof (a copy running in ~6 s on an M5 Pro Mac) is docs/SETUP_VM_PLAN.md.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_vm_template -v
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import textwrap
import unittest

from setup_engine.vm_template import COPY_PREFIX, NO_PORTS, Lima, Size, VmError

FAKE = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys
    db, log = os.environ['FAKE_DB'], os.environ['FAKE_LOG']
    args = [a for a in sys.argv[1:] if a != '--tty=false']
    open(log, 'a').write(json.dumps(args) + '\\n')
    vms = json.load(open(db)) if os.path.exists(db) else {}
    cmd, rest = args[0], args[1:]
    def save(): json.dump(vms, open(db, 'w'))
    home = os.environ.get('FAKE_HOME') or '/home/w/.lima'
    if cmd == 'list' and rest[:1] != ['--json']:
        print(home + '/' + rest[0])
    elif cmd == 'list':
        for n, s in vms.items(): print(json.dumps({'name': n, 'status': s}))
    elif cmd == 'create':
        vms[[a for a in rest if a.startswith('--name=')][0][7:]] = 'Stopped'; save()
    elif cmd == 'clone':
        src, dst = rest
        if dst in vms: sys.exit('instance already exists')
        if vms.get(src) != 'Stopped': sys.exit('source must be stopped')
        vms[dst] = 'Stopped'; save()
        if os.environ.get('FAKE_HOME'): os.makedirs(home + '/' + dst, exist_ok=True)
    elif cmd == 'shell':
        if 'memory.peak' in rest[-1]: print(os.environ.get('FAKE_PEAK', ''))
    elif cmd == 'start':
        if os.environ.get('FAKE_BOOT_FAILS') and rest[0].startswith('varic-copy-'): sys.exit('boot failed')
        vms[rest[0]] = 'Running'; save()
    elif cmd == 'stop':
        vms[rest[0]] = 'Stopped'; save()
    elif cmd == 'delete':
        vms.pop(rest[-1], None); save()
    """
)


class LimaTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix='fake-lima-')
        self.addCleanup(shutil.rmtree, self.d, True)
        self.bin = os.path.join(self.d, 'limactl')
        with open(self.bin, 'w') as fh:
            fh.write(FAKE)
        os.chmod(self.bin, 0o755)
        self.log = os.path.join(self.d, 'log')
        os.environ.update(FAKE_DB=os.path.join(self.d, 'db'), FAKE_LOG=self.log)
        for flag in ('FAKE_BOOT_FAILS', 'FAKE_HOME', 'FAKE_PEAK'):
            os.environ.pop(flag, None)
            self.addCleanup(os.environ.pop, flag, None)
        self.lima = Lima(limactl=self.bin)

    def calls(self):
        with open(self.log) as fh:
            return [json.loads(line) for line in fh]

    def test_create_is_lts_with_nothing_shared_and_no_ports(self):
        self.lima.create('varic-setup-1')
        argv = self.calls()[0]
        self.assertIn('--mount-none', argv)
        spec = argv[argv.index('--set') + 1]
        self.assertIn(NO_PORTS, spec)
        self.assertIn('ubuntu-24.04', spec)
        self.assertIn('aarch64', spec)  # both builds: Lima boots the host's
        self.assertIn('x86_64', spec)
        self.assertNotIn('.provision', spec)  # never at boot: it stalled Lima's probe
        self.assertEqual(self.calls()[1], ['start', 'varic-setup-1'])
        guard = self.calls()[2]
        self.assertEqual(guard[:6], ['shell', '--workdir', '/', 'varic-setup-1', 'sudo', 'sh'])
        self.assertIn('table inet varic_egress', guard[-1])

    def test_save_then_two_copies_then_slots(self):
        self.lima.create('varic-setup-1')
        self.lima.save('varic-setup-1', 'varic-tpl-9')
        self.lima.copy('varic-tpl-9', f'{COPY_PREFIX}a')
        self.lima.copy('varic-tpl-9', f'{COPY_PREFIX}b')
        self.assertEqual(sorted(self.lima.running_copies()), [f'{COPY_PREFIX}a', f'{COPY_PREFIX}b'])
        self.assertEqual(self.lima.free_slots(2), 0)
        self.lima.delete(f'{COPY_PREFIX}a')
        self.assertEqual(self.lima.free_slots(2), 1)

    def test_a_copy_that_does_not_boot_is_deleted_not_left_behind(self):
        self.lima.create('varic-setup-1')
        self.lima.save('varic-setup-1', 'varic-tpl-9')
        os.environ['FAKE_BOOT_FAILS'] = '1'
        with self.assertRaises(VmError):
            self.lima.copy('varic-tpl-9', f'{COPY_PREFIX}x')
        names = [i['name'] for i in self.lima.list()]
        self.assertNotIn(f'{COPY_PREFIX}x', names)

    def test_a_copy_must_carry_the_copy_prefix(self):
        with self.assertRaises(ValueError):
            self.lima.copy('varic-tpl-9', 'someone-elses-vm')

    def test_ssh_uses_the_instance_folder_lima_reports(self):
        self.assertEqual(
            self.lima.ssh('varic-setup-1'),
            ['ssh', '-F', '/home/w/.lima/varic-setup-1/ssh.config', 'lima-varic-setup-1'],
        )

    def test_a_saved_template_keeps_the_setups_peak_beside_it(self):
        os.environ.update(FAKE_HOME=self.d, FAKE_PEAK=str(6 << 30))
        self.lima.create('varic-setup-p1-w1')
        self.lima.save('varic-setup-p1-w1', 'varic-tpl-p1-w1')
        self.assertEqual(self.lima.peak_mb('varic-tpl-p1-w'), 6144)
        self.assertEqual(self.lima.peak_mb('varic-tpl-p2-w'), 0)
        self.lima.forget_peak('varic-tpl-p1-w1')
        self.assertEqual(self.lima.peak_mb('varic-tpl-p1-w'), 0)

    def test_no_peak_from_the_kernel_records_none(self):
        os.environ['FAKE_HOME'] = self.d
        self.lima.create('varic-setup-p1-w1')
        self.lima.save('varic-setup-p1-w1', 'varic-tpl-p1-w1')
        self.assertEqual(os.listdir(os.path.join(self.d, 'varic-tpl-p1-w1')), [])

    def test_create_takes_its_size(self):
        Lima(limactl=self.bin, size=Size(cpus=7, memory_gb=24)).create('varic-setup-1')
        self.assertIn('--cpus=7', self.calls()[0])
        self.assertIn('--memory=24', self.calls()[0])

    def test_prefix_runs_limactl_elsewhere_as_one_quoted_line(self):
        lima = Lima(limactl='limactl', prefix=['sh', '-c'])
        with self.assertRaises(VmError):  # no real limactl here: the line still went to sh -c
            lima.stop('a b')


if __name__ == '__main__':
    unittest.main()
