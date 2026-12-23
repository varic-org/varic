"""The installer records the release a box runs and says it once.

`write_versions` (phase_ctl) writes release=<VERSION> to /etc/varic-host/versions. The real
functions run in bash against a temporary directory.

    python3 -m unittest discover -s infra/scripts/tests -p test_box_installer_versions.py -v
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / 'infra/scripts/install_host_agent.sh'


def _function(name):
    lines = SCRIPT.read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f'{name}() {{'))
    if lines[start].rstrip().endswith('}'):
        return lines[start]
    end = lines.index('}', start)
    return '\n'.join(lines[start : end + 1])


@unittest.skipIf(os.name == 'nt', 'bash installer')
class VersionsTest(unittest.TestCase):
    def run_sh(self, tmp, *body):
        script = '\n'.join([
            f'SUDO= _SRC={tmp}/src ETC_DIR={tmp}/etc',
            'say() { :; }; ok() { echo "ok $*"; }',
            *(_function(n) for n in ('src_release', 'write_versions')),
            *body,
        ])  # fmt: skip
        return subprocess.run(['bash', '-c', script], capture_output=True, text=True, check=True)

    def test_the_record_names_the_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp, 'src')
            src.mkdir()
            (src / 'VERSION').write_text('1.5.2\n')
            out = self.run_sh(tmp, 'write_versions').stdout
            self.assertEqual(Path(tmp, 'etc/versions').read_text(), 'release=1.5.2\n')
            self.assertIn('ok varic-host, release 1.5.2', out)

    def test_every_path_that_lays_code_down_writes_it(self):
        self.assertIn('write_versions', _function('phase_ctl'))
        text = SCRIPT.read_text()
        for mode in ('install', 'upgrade', 'software'):
            line = next(ln for ln in text.splitlines() if ln.startswith(f'  {mode}) '))
            self.assertIn('phase_ctl', line)


if __name__ == '__main__':
    unittest.main()
