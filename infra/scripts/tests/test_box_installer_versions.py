"""The installer records the release a box runs and says it once, correctly.

`write_versions` (phase_runner) writes runner=<commit> and release=<VERSION> to
/etc/varic-host/versions; `installed_version` reads one of them back for `verify`; phase_agent
names the release from the tree it installs, not from a file a later phase rewrites. The real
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
            *(_function(n) for n in ('src_release', 'installed_version', 'write_versions')),
            *body,
        ])  # fmt: skip
        return subprocess.run(['bash', '-c', script], capture_output=True, text=True, check=True)

    def test_the_record_names_the_commit_and_the_release_and_reads_back_one_each(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp, 'src')
            src.mkdir()
            (src / 'VERSION').write_text('1.5.2\n')
            (src / 'RUNNER_VERSION').write_text('0123abc\n')
            out = self.run_sh(
                tmp,
                'write_versions',
                'echo "[$(installed_version runner)|$(installed_version release)]"',
            ).stdout
            self.assertEqual(
                Path(tmp, 'etc/versions').read_text(), 'runner=0123abc\nrelease=1.5.2\n'
            )
            self.assertIn('ok varic-runner at 0123abc, release 1.5.2', out)
            self.assertIn('[0123abc|1.5.2]', out)

    def test_a_record_without_a_release_says_so_rather_than_printing_the_wrong_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, 'etc').mkdir()
            Path(tmp, 'etc/versions').write_text('runner=0123abc\n')
            out = self.run_sh(
                tmp, 'echo "[$(installed_version runner)|$(installed_version release)]"'
            )
            self.assertEqual(out.stdout.strip(), '[0123abc|?]')

    def test_the_agent_phase_names_the_release_of_the_tree_it_installs(self):
        phase = _function('phase_agent')
        self.assertIn('ok "varic-host $(src_release)"', phase)
        self.assertNotIn('/etc/varic-host/versions', phase.split('ok "varic-host')[1])


if __name__ == '__main__':
    unittest.main()
