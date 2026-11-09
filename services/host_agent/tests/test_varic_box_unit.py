import os
import shutil
import subprocess
import tempfile
import unittest

from host_agent import runner_child


class TestUnitHelper(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.out = os.path.join(self.tmp, 'argv')
        fake = os.path.join(self.tmp, 'systemctl')
        with open(fake, 'w') as fh:
            fh.write(f'#!/bin/sh\nprintf "%s\\n" "$@" > {self.out}\n')
        os.chmod(fake, 0o755)
        with open(runner_child.UNIT_SCRIPT) as fh:
            src = fh.read()
        self.assertIn('/usr/bin/systemctl', src)
        self.helper = os.path.join(self.tmp, 'varic-box-unit')
        with open(self.helper, 'w') as fh:
            fh.write(src.replace('/usr/bin/systemctl', fake))

    def run_helper(self, *args):
        return subprocess.run(['/bin/sh', self.helper, *args], capture_output=True, text=True)

    def test_refuses_anything_but_a_verb_and_a_positive_id(self):
        for args in (
            (),
            ('start',),
            ('start', '1', 'ssh.service'),
            ('start', '1 ssh.service'),
            ('restart', '1'),
            ('kill', '1'),
            ('', '1'),
            ('start', '0'),
            ('start', '01'),
            ('start', '-1'),
            ('start', ''),
            ('start', '1;id'),
            ('start', '../1'),
            ('start', '1\n2'),
            ('start', 'ssh'),
            ('--no-block', '1'),
        ):
            done = self.run_helper(*args)
            self.assertEqual(done.returncode, 2, args)
            self.assertFalse(os.path.exists(self.out), f'{args} reached systemctl')

    def test_each_verb_names_exactly_one_runner_unit(self):
        for verb, want in (
            ('start', ['start', 'varic-box-runner@41.service']),
            ('stop', ['stop', '--no-block', 'varic-box-runner@41.service']),
            ('reset-failed', ['reset-failed', 'varic-box-runner@41.service']),
        ):
            done = self.run_helper(verb, '41')
            self.assertEqual(done.returncode, 0, done.stderr)
            with open(self.out) as fh:
                self.assertEqual(fh.read().splitlines(), want)
            os.unlink(self.out)


if __name__ == '__main__':
    unittest.main()
