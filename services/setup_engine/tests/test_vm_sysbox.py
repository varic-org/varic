"""`vm_sysbox.Sysbox` against a fake `docker` that records its argv and keeps boxes and images in
a JSON file. The live proof (Ubuntu 24.04, no KVM) is in the module docstring.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_vm_sysbox -v
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import textwrap
import unittest

from setup_engine import vm_run
from setup_engine.cage import BoxFault
from setup_engine.vm_sysbox import DOCKERFILE, IMAGE, RUNTIME, Sysbox
from setup_engine.vm_template import VmError

FAKE = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys
    db, log = os.environ['FAKE_DB'], os.environ['FAKE_LOG']
    args = sys.argv[1:]
    stdin = '' if sys.stdin.isatty() else sys.stdin.read()
    open(log, 'a').write(json.dumps({'args': args, 'stdin': stdin[:4000]}) + '\\n')
    st = json.load(open(db)) if os.path.exists(db) else {'boxes': {}, 'images': []}
    def save(): json.dump(st, open(db, 'w'))
    cmd, rest = args[0], args[1:]
    if cmd == 'ps':
        fmt = rest[rest.index('--format') + 1]
        print('\\n'.join(f'{n} {s}' if 'State' in fmt else n for n, s in st['boxes'].items()))
    elif cmd == 'images':
        if '-q' in rest: print('abc' if rest[-1] in st['images'] else '')
        elif rest and not rest[0].startswith('-'):
            print('\\n'.join(i.split(':')[1] for i in st['images'] if i.split(':')[0] == rest[0]))
        else: print('\\n'.join(i.split(':')[0] for i in st['images']))
    elif cmd == 'build':
        st['images'].append(rest[rest.index('-t') + 1]); save()
    elif cmd == 'run':
        name = rest[rest.index('--name') + 1]
        if rest[-1] not in st['images']: sys.exit('no such image')
        if os.environ.get('FAKE_RUN_FAILS'):
            st['boxes'][name] = 'created'; save(); sys.exit('failed to pre-register with sysbox-fs')
        st['boxes'][name] = 'running'; save()
    elif cmd == 'exec':
        if os.environ.get('FAKE_NO_DOCKERD') and 'info' in rest: sys.exit('no dockerd')
    elif cmd == 'stop':
        st['boxes'][rest[0]] = 'exited'; save()
    elif cmd == 'commit':
        st['images'].append(rest[1]); save()
    elif cmd == 'rm':
        st['boxes'].pop(rest[-1], None); save()
    elif cmd == 'rmi':
        if rest[0] not in st['images']: sys.exit(1)
        st['images'].remove(rest[0]); save()
    """
)


class SysboxTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix='fake-docker-')
        self.addCleanup(shutil.rmtree, self.d, True)
        self.bin = os.path.join(self.d, 'docker')
        with open(self.bin, 'w') as fh:
            fh.write(FAKE)
        os.chmod(self.bin, 0o755)
        self.log = os.path.join(self.d, 'log')
        os.environ.update(FAKE_DB=os.path.join(self.d, 'db'), FAKE_LOG=self.log)
        for flag in ('FAKE_NO_DOCKERD', 'FAKE_RUN_FAILS'):
            os.environ.pop(flag, None)
            self.addCleanup(os.environ.pop, flag, None)
        self.box = Sysbox(docker=self.bin)

    def ours(self):
        """Boxes and templates, not Varic's base image."""
        return [n for n in self.box.names('varic-') if n != IMAGE.split(':')[0]]

    def calls(self):
        with open(self.log) as fh:
            return [json.loads(line) for line in fh]

    def test_create_builds_the_image_once_runs_under_sysbox_and_closes_egress(self):
        self.box.create('varic-setup-p1-w1')
        self.box.create('varic-setup-p1-w2')
        argvs = [c['args'] for c in self.calls()]
        self.assertEqual(sum(a[0] == 'build' for a in argvs), 1)
        run = next(a for a in argvs if a[0] == 'run')
        self.assertIn(f'--runtime={RUNTIME}', run)
        self.assertEqual(run[-1], IMAGE)
        guard = next(c for c in self.calls() if c['args'][-2:] == ['sh', '-s'])
        self.assertIn('varic_egress', guard['stdin'])

    def test_a_new_base_image_replaces_the_old_one(self):
        repo = IMAGE.split(':')[0]
        json.dump({'boxes': {}, 'images': [f'{repo}:0']}, open(os.environ['FAKE_DB'], 'w'))
        self.box.create('varic-setup-p1-w1')
        images = json.load(open(os.environ['FAKE_DB']))['images']
        self.assertIn(IMAGE, images)
        self.assertNotIn(f'{repo}:0', images)

    def test_save_commits_a_template_and_a_copy_starts_from_it(self):
        self.box.create('varic-setup-p1-w1')
        self.box.save('varic-setup-p1-w1', 'varic-tpl-p1-w1')
        self.box.copy('varic-tpl-p1-w1', 'varic-copy-a')
        run = [c['args'] for c in self.calls() if c['args'][0] == 'run'][-1]
        self.assertEqual(run[-1], 'varic-tpl-p1-w1:latest')
        self.assertEqual(self.ours(), ['varic-copy-a', 'varic-setup-p1-w1', 'varic-tpl-p1-w1'])

    def test_delete_removes_a_box_or_a_template(self):
        self.box.create('varic-setup-p1-w1')
        self.box.save('varic-setup-p1-w1', 'varic-tpl-p1-w1')
        self.box.delete('varic-setup-p1-w1')
        self.box.delete('varic-tpl-p1-w1')
        self.assertEqual(self.ours(), [])

    def test_a_box_whose_docker_never_starts_is_deleted(self):
        os.environ['FAKE_NO_DOCKERD'] = '1'
        self.box._ready = lambda name, wait_s=0: Sysbox._ready(self.box, name, wait_s=0)
        with self.assertRaises(VmError):
            self.box.create('varic-setup-p1-w1')
        self.assertEqual(self.ours(), [])

    def test_the_image_carries_what_setup_and_its_end_check_run(self):
        for pkg in ('docker.io', 'docker-compose-v2', 'nftables', 'sudo', 'git', 'python3'):
            self.assertIn(pkg, DOCKERFILE)  # python3: the sign-in check runs inside the box

    def test_commands_reach_the_box_through_docker_exec(self):
        self.assertEqual(self.box.ssh('b'), [self.bin, 'exec', '-i', 'b', 'sh', '-c'])

    def test_a_verified_setup_in_a_box_becomes_the_projects_one_template(self):
        repo = os.path.join(self.d, 'repo')
        os.mkdir(repo)
        for work, verified in ((1, True), (2, False), (3, True)):
            s = vm_run.SetupVm(self.box, project_id=5, work_id=work)
            s.machine(repo)
            s.finish(verified=verified)
        self.assertEqual(self.ours(), ['varic-tpl-p5-w3'])

    def test_a_box_docker_made_but_could_not_start_is_deleted_before_the_fault(self):
        os.environ['FAKE_RUN_FAILS'] = '1'  # Ubuntu 26.04, sysbox-fs denied by AppArmor
        repo = os.path.join(self.d, 'repo')
        os.mkdir(repo)
        with self.assertRaises(BoxFault):
            vm_run.SetupVm(self.box, project_id=4, work_id=78).machine(repo)
        self.assertEqual(self.ours(), [])

    def test_a_new_setup_clears_its_projects_boxes_that_are_not_running(self):
        self.box.create('varic-setup-p4-w77')
        boxes = {'varic-setup-p4-w76': 'exited', 'varic-setup-p4-w78': 'created',
                 'varic-setup-p41-w1': 'exited'}  # fmt: skip
        db = json.load(open(os.environ['FAKE_DB']))
        db['boxes'].update(boxes)
        json.dump(db, open(os.environ['FAKE_DB'], 'w'))
        repo = os.path.join(self.d, 'repo')
        os.mkdir(repo)
        s = vm_run.SetupVm(self.box, project_id=4, work_id=79)
        s.machine(repo)
        s.finish(verified=False)
        self.assertEqual(self.ours(), ['varic-setup-p4-w77', 'varic-setup-p41-w1'])


if __name__ == '__main__':
    unittest.main()
