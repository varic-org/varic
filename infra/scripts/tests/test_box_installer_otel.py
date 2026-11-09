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
    end = lines.index('}', start)
    return '\n'.join(lines[start : end + 1])


@unittest.skipIf(os.name == 'nt', 'bash installer')
class OtelExtraTest(unittest.TestCase):
    def install(self, endpoint='', env_file=''):
        with tempfile.TemporaryDirectory() as tmp:
            venv = Path(tmp, 'venv/bin')
            venv.mkdir(parents=True)
            record = Path(tmp, 'pip.args')
            (venv / 'pip').write_text(f'#!/bin/sh\necho "$*" > {record}\n')
            (venv / 'varic-host').write_text('#!/bin/sh\necho 1.0\n')
            for f in venv.iterdir():
                f.chmod(0o755)
            env = Path(tmp, 'host.env')
            env.write_text(env_file)
            script = '\n'.join([
                f'SUDO= VENV={tmp}/venv _SRC=/src _HERE={tmp} ENV_FILE={env}',
                f'OTEL_ENDPOINT={endpoint!r}',
                'say() { :; }; ok() { :; }',
                f'printf "#!/bin/sh\\n" > {tmp}/drop_sdk_bundled_cli.sh',
                _function('traced'),
                _function('phase_agent'),
                'phase_agent',
            ])  # fmt: skip
            subprocess.run(['bash', '-c', script], check=True)
            return record.read_text().split()[-1]

    def test_no_endpoint_installs_the_plain_agent(self):
        self.assertEqual(self.install(), '/src/services/host_agent')

    def test_an_endpoint_installs_the_otel_extra(self):
        self.assertEqual(self.install('http://c:4318'), '/src/services/host_agent[otel]')

    def test_an_upgrade_of_a_traced_box_keeps_the_extra(self):
        traced = 'VARIC_URL=x\nOTEL_EXPORTER_OTLP_ENDPOINT=http://c:4318\n'
        self.assertEqual(self.install(env_file=traced), '/src/services/host_agent[otel]')


if __name__ == '__main__':
    unittest.main()
