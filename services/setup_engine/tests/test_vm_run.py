"""`vm_run.SetupVm`: a setup's own VM, saved as the project's one template once verified.

Against the fake `limactl` of test_vm_template. Live proof: docs/SETUP_VM_PLAN.md.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_vm_run -v
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

from setup_engine import vm_run
from setup_engine.cage import BoxFault
from setup_engine.tests.test_vm_template import FAKE
from setup_engine.vm_template import Lima, VmError


class SetupVmTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix='fake-lima-')
        self.addCleanup(shutil.rmtree, self.d, True)
        self.bin = os.path.join(self.d, 'limactl')
        with open(self.bin, 'w') as fh:
            fh.write(FAKE)
        os.chmod(self.bin, 0o755)
        os.environ.update(FAKE_DB=os.path.join(self.d, 'db'), FAKE_LOG=os.path.join(self.d, 'log'))
        os.environ.pop('FAKE_BOOT_FAILS', None)
        self.lima = Lima(limactl=self.bin)
        self.repo = os.path.join(self.d, 'repo')
        os.mkdir(self.repo)

    def names(self):
        return sorted(i['name'] for i in self.lima.list())

    def run_setup(self, project, work, *, verified):
        s = vm_run.SetupVm(self.lima, project_id=project, work_id=work)
        m = s.machine(self.repo, env={'K': 'v'})
        self.assertEqual(m.ssh[-1], f'lima-varic-setup-p{project}-w{work}')
        return s.finish(verified=verified)

    def test_verified_is_saved_as_the_template_and_the_setup_vm_is_gone(self):
        self.assertEqual(self.run_setup(1, 7, verified=True), 'varic-tpl-p1-w7')
        self.assertEqual(self.names(), ['varic-tpl-p1-w7'])

    def test_not_verified_saves_nothing_and_still_deletes_the_vm(self):
        self.assertEqual(self.run_setup(1, 7, verified=False), '')
        self.assertEqual(self.names(), [])

    def test_a_new_verified_setup_replaces_only_its_own_projects_template(self):
        self.run_setup(1, 7, verified=True)
        self.run_setup(12, 3, verified=True)
        self.run_setup(1, 8, verified=True)
        self.assertEqual(self.names(), ['varic-tpl-p1-w8', 'varic-tpl-p12-w3'])

    def disk(self, need, free, old=0):
        self._disk = (lambda vm: (need, free)), (lambda template: old)

    def save_log(self):
        self.run_setup(1, 7, verified=True)
        if getattr(self, '_disk', None):  # the disk as the SECOND save finds it
            self.lima.room, self.lima.size_mb = self._disk
        open(os.environ['FAKE_LOG'], 'w').close()
        saved = self.run_setup(1, 8, verified=True)
        with open(os.environ['FAKE_LOG']) as fh:
            return saved, fh.read()

    def test_with_room_for_both_the_new_is_saved_before_the_old_goes(self):
        self.disk(need=10, free=100, old=20)
        saved, log = self.save_log()
        self.assertEqual(saved, 'varic-tpl-p1-w8')
        self.assertLess(log.index('varic-tpl-p1-w8'), log.rindex('varic-tpl-p1-w7'), log)
        self.assertEqual(self.names(), ['varic-tpl-p1-w8'])

    def test_with_room_only_without_the_old_the_old_goes_first(self):
        """Both on one disk at once filled a 77 GB worker live (2026-12-18)."""
        self.disk(need=50, free=40, old=20)
        saved, log = self.save_log()
        self.assertEqual(saved, 'varic-tpl-p1-w8')
        self.assertLess(log.index('varic-tpl-p1-w7'), log.index('varic-tpl-p1-w8'), log)
        self.assertEqual(self.names(), ['varic-tpl-p1-w8'])

    def test_with_no_room_even_then_the_last_template_stays(self):
        """Live 2026-12-18: the old one deleted, then the save hit a full disk: none left."""
        self.disk(need=100, free=40, old=20)
        saved, _ = self.save_log()
        self.assertEqual(saved, '')
        self.assertEqual(self.names(), ['varic-tpl-p1-w7'])

    def test_a_disk_that_cannot_be_read_clears_the_old_first(self):
        def unreadable(vm):
            raise VmError('df failed')

        self._disk = unreadable, (lambda template: 0)
        saved, log = self.save_log()
        self.assertEqual(saved, 'varic-tpl-p1-w8')
        self.assertLess(log.index('varic-tpl-p1-w7'), log.index('varic-tpl-p1-w8'), log)

    def test_a_failed_setup_keeps_the_last_good_template(self):
        self.run_setup(1, 7, verified=True)
        self.run_setup(1, 8, verified=False)
        self.assertEqual(self.names(), ['varic-tpl-p1-w7'])

    def test_a_vm_left_by_a_dead_worker_is_replaced(self):
        self.lima.create('varic-setup-p1-w7')
        self.assertEqual(self.run_setup(1, 7, verified=True), 'varic-tpl-p1-w7')

    def test_nothing_made_means_nothing_to_finish(self):
        s = vm_run.SetupVm(self.lima, project_id=1, work_id=7)
        self.assertEqual(s.finish(verified=True), '')

    def test_a_vm_that_cannot_start_is_a_worker_fault(self):
        s = vm_run.SetupVm(Lima(limactl=os.path.join(self.d, 'none')), project_id=1, work_id=7)
        with self.assertRaises(BoxFault):
            s.machine(self.repo)

    def test_a_vm_that_fails_to_boot_is_deleted_before_the_fault(self):
        def fails(name):
            raise VmError('boot failed')

        self.lima.start = fails
        with self.assertRaises(BoxFault):
            vm_run.SetupVm(self.lima, project_id=1, work_id=7).machine(self.repo)
        self.assertEqual(self.names(), [])

    def test_a_new_setup_clears_its_projects_stopped_vms_and_nothing_else(self):
        for name in ('varic-setup-p4-w77', 'varic-setup-p4-w78', 'varic-setup-p41-w1'):
            self.lima.create(name)
        self.lima.stop('varic-setup-p4-w78')
        self.lima.stop('varic-setup-p41-w1')
        self.run_setup(4, 5, verified=True)
        self.assertEqual(self.run_setup(4, 79, verified=False), '')
        self.assertEqual(
            self.names(), ['varic-setup-p4-w77', 'varic-setup-p41-w1', 'varic-tpl-p4-w5']
        )

    def test_names_are_plain_and_short(self):
        s = vm_run.SetupVm(self.lima, project_id='P/1', work_id='9f1c2e3d-aaaa-bbbb-cccc')
        self.assertEqual(s.name, 'varic-setup-pp-1-w9f1c2e3d-aaa')


GB = 1 << 30


class ChooseTest(unittest.TestCase):
    """What runs setup, from what the machine is: nothing to switch on."""

    def kind(self, **facts):
        return type(vm_run.choose(facts)).__name__

    def test_a_mac_with_lima_runs_a_vm(self):
        self.assertEqual(self.kind(os='Darwin', lima='/l', mem=str(32 * GB)), 'Lima')

    def test_linux_runs_a_vm_only_with_kvm(self):
        self.assertEqual(self.kind(os='Linux', lima='/l', kvm='1', mem=str(32 * GB)), 'Lima')
        self.assertEqual(self.kind(os='Linux', lima='/l', mem=str(32 * GB)), 'NoneType')

    def test_linux_without_kvm_runs_sysbox_when_docker_has_it(self):
        facts = {'os': 'Linux', 'runtimes': 'io.containerd.runc.v2,runc,sysbox-runc,'}
        self.assertEqual(self.kind(**facts, mem=str(32 * GB)), 'Sysbox')
        self.assertEqual(self.kind(os='Linux', runtimes='runc,', mem=str(32 * GB)), 'NoneType')

    def test_a_small_machine_keeps_the_cage(self):
        self.assertEqual(self.kind(os='Darwin', lima='/l', mem=str(14 * GB)), 'NoneType')
        self.assertEqual(self.kind(os='Darwin', lima='/l'), 'NoneType')

    def size(self, gib, cores, **facts):
        box = vm_run.choose({'mem': str(int(gib * GB)), 'cores': str(cores), **facts})
        return box and (box.size.memory_gb, box.size.cpus)

    def test_worked_sizes_from_the_worker(self):
        """`vm_size`'s rule on the workers people run: GiB as each reports its memory."""
        sysbox = {'os': 'Linux', 'runtimes': 'runc,sysbox-runc,'}
        vm = {'os': 'Darwin', 'lima': '/l'}
        self.assertEqual(self.size(15.3, 4, **sysbox), (12, 3))  # m7i.xlarge: was 8
        self.assertEqual(self.size(31.3, 8, **sysbox), (28, 7))
        self.assertEqual(self.size(62.8, 16, **sysbox), (59, 15))
        self.assertEqual(self.size(16, 4, **vm), (12, 3))
        self.assertEqual(self.size(32, 8, **vm), (24, 7))  # a VM holds its memory: at most 24
        self.assertEqual(self.size(64, 16, **vm), (24, 15))

    def test_never_fewer_than_two_cpus(self):
        self.assertEqual(self.size(32, 2, os='Darwin', lima='/l')[1], 2)
        self.assertEqual(self.size(32, 0, os='Darwin', lima='/l')[1], 2)

    def test_memory_in_use_now_is_left_alone(self):
        self.assertEqual(self.size(31.3, 8, os='Darwin', lima='/l', avail=str(10 * GB))[0], 9)

    def test_other_live_boxes_ceilings_come_off_first(self):
        sysbox = {'os': 'Linux', 'runtimes': 'sysbox-runc,'}
        self.assertEqual(self.size(31.3, 8, **sysbox, held_docker=str(12 * GB))[0], 16)
        self.assertEqual(self.size(31.3, 8, **sysbox, held_lima=str(12 * GB))[0], 16)

    def test_a_busy_worker_with_no_room_for_a_box_keeps_the_cage(self):
        sysbox = {'os': 'Linux', 'runtimes': 'sysbox-runc,'}
        self.assertIsNone(self.size(15.3, 4, **sysbox, held_docker=str(12 * GB)))
        self.assertIsNone(self.size(15.3, 4, **sysbox, avail=str(4 * GB)))

    def test_two_setups_sized_at_once_never_promise_more_than_the_worker(self):
        from unittest import mock

        from setup_engine.vm_sysbox import Sysbox

        facts = {'os': 'Linux', 'runtimes': 'sysbox-runc,', 'mem': str(int(31.3 * GB)),
                 'cores': '8'}  # fmt: skip
        with mock.patch.object(vm_run, 'probe', return_value=facts), \
                mock.patch.object(Sysbox, 'peak_mb', return_value=0):  # fmt: skip
            first = vm_run.from_env(project_id=1, work_id=1)
            self.assertEqual(first.box.size.memory_gb, 28)
            self.assertIsNone(vm_run.from_env(project_id=2, work_id=1))  # 31 - 28 - 3 < 4
            first.finish(verified=False)
            self.assertEqual(vm_run.from_env(project_id=2, work_id=2).box.size.memory_gb, 28)
        vm_run._PENDING.clear()

    def test_the_probe_reads_this_machine(self):
        facts = vm_run.probe()
        self.assertIn(facts.get('os'), ('Darwin', 'Linux'))
        self.assertGreater(int(facts.get('mem') or 0), GB)
        self.assertGreaterEqual(int(facts.get('cores') or 0), 1)


if __name__ == '__main__':
    unittest.main()
