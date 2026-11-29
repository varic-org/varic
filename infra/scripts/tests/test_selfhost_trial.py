"""Trial mode under the stubbed host (selfhost_harness.py): `varic set-domain` turns a trial
(plain HTTP on the server's IP) into the normal HTTPS install in place. `setup --trial` itself is
setup_release's, in test_selfhost_release.py.

    python3 -m unittest discover -s infra/scripts/tests -p test_selfhost_trial.py
"""

import os
import subprocess
import unittest

from selfhost_harness import SOURCED, Harness

# Every host-touching step of setup / set-domain, replaced by a line in the log; docker is the
# stub above, so `dc …` lands in the same log in order. What runs, in what order, is the contract.
STEPS = (
    'require_supported_host install_deps require_compose ensure_memory require_ports_free check_dns'
    ' migrate ensure_cert install_renew_hook install_backup_timer box_isolation renderer_check box_script_check'
    ' backup_now mkdir'
)
FAKES = ''.join(f'{f}() {{ echo "{f}${{*:+ $*}}" >>"$STUB_LOG"; }}\n' for f in STEPS.split())
FAKES += 'health() { echo "health $1 $(app_scheme)" >>"$STUB_LOG"; }\n'
FAKES += 'workers_check() { echo workers_check >>"$STUB_LOG"; }\n'
TRIAL_IP = '203.0.113.7'  # TEST-NET-3: documentation only


class SetupFlow(Harness, unittest.TestCase):
    """trial.sh's set_domain() with every host step faked (STEPS)."""

    def flow(self, fn, *args, **env):
        script = f'{FAKES}{fn} "$@"\n'
        full = {
            'PATH': f'{self.bin}:/usr/bin:/bin',
            'HOME': self.dir,
            'STUB_LOG': self.log,
            **env,
        }
        return subprocess.run(
            ['bash', '-c', SOURCED + script, 'varic', *args],
            cwd=self.repo,
            env=full,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def steps(self):
        out = []
        for line in self.calls().splitlines():
            if line.startswith('git '):
                continue
            if line.startswith('compose '):
                line = line.split('docker-compose.prod.yml ', 1)[1]
            out.append(line.replace(os.path.realpath(self.repo), 'REPO').replace(self.repo, 'REPO'))
        return out

    def env(self):
        with open(os.path.join(self.repo, '.env.prod')) as fh:
            return dict(l.split('=', 1) for l in fh.read().splitlines() if l and l[0] != '#')

    def trial_env(self):
        os.remove(os.path.join(self.repo, '.env.prod'))
        r = subprocess.run(
            [
                'bash',
                'infra/scripts/selfhost/env.sh',
                '.env.prod.example',
                '.env.prod',
                TRIAL_IP,
                '1',
            ],
            cwd=self.repo,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(r.returncode, 0, r.stderr)

    # ── set-domain ──
    def test_set_domain_gets_the_cert_first_then_flips_env_and_serves_https(self):
        self.trial_env()
        secret = self.env()['CREDENTIAL_ENCRYPTION_KEY']
        r = self.flow('set_domain', '--domain', 'varic.example.com', '--email', 'ops@example.com')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            self.steps(),
            [
                'check_dns varic.example.com 0',
                'mkdir -p /var/www/certbot',
                'ensure_cert varic.example.com ops@example.com',
                'install_renew_hook',
                'backup_now',
                'up -d',
                'restart nginx',
                'health varic.example.com https',
                'workers_check',
                'box_script_check varic.example.com',
            ],
        )
        env = self.env()
        self.assertEqual(env['VARIC_TRIAL'], '')
        self.assertEqual(env['PUBLIC_APP_URL'], 'https://varic.example.com')
        self.assertEqual(env['CREDENTIAL_ENCRYPTION_KEY'], secret)
        self.assertIn('reinstalled', r.stdout)

    def test_set_domain_whose_cert_fails_leaves_the_trial_serving(self):
        self.trial_env()
        with open(os.path.join(self.repo, '.env.prod')) as fh:
            before = fh.read()
        r = self.flow(
            'ensure_cert() { echo "ensure_cert" >>"$STUB_LOG"; return 1; }; set_domain',
            '--domain',
            'varic.example.com',
            '--email',
            'ops@example.com',
        )
        self.assertNotEqual(r.returncode, 0)
        with open(os.path.join(self.repo, '.env.prod')) as fh:
            self.assertEqual(fh.read(), before)
        self.assertNotIn('up -d', self.steps())

    def test_set_domain_refuses_an_https_install(self):
        r = self.flow('set_domain', '--domain', 'other.example.com', '--email', 'ops@example.com')
        self.assertEqual(r.returncode, 1)
        self.assertIn('already serves https://varic.example.com', r.stderr)
        self.assertEqual(self.steps(), [])


class TrialHelpers(Harness, unittest.TestCase):
    def test_public_ip_falls_back_to_the_host_when_the_internet_will_not_say(self):
        self.stub('curl', '#!/bin/bash\nexit 7\n')
        self.stub('hostname', '#!/bin/bash\necho "10.0.0.5 172.17.0.1"\n')
        r = self.run_sh('public_ip')
        self.assertEqual((r.returncode, r.stdout), (0, '10.0.0.5\n'), r.stderr)

    def test_public_ip_ignores_an_answer_that_is_not_an_address(self):
        self.stub('curl', '#!/bin/bash\necho "<html>rate limited</html>"\n')
        self.stub('hostname', '#!/bin/bash\nexit 1\n')
        self.stub('ip', '#!/bin/bash\necho "1.1.1.1 via 10.0.0.1 dev eth0 src 10.0.0.9 uid 0"\n')
        r = self.run_sh('public_ip')
        self.assertEqual((r.returncode, r.stdout), (0, '10.0.0.9\n'), r.stderr)

    def test_health_and_box_check_speak_http_only_on_a_trial_install(self):
        self.stub(
            'curl',
            '#!/bin/bash\necho "$*" >>"$STUB_LOG"\ncase "$*" in *install.sh*) echo "VARIC_URL=$VARIC_URL_ECHO" ;;'
            ' */api/*) echo 401 ;; *) echo 200 ;; esac\n',
        )
        r = self.run_sh(
            'health varic.example.com; box_script_check varic.example.com',
            VARIC_URL_ECHO='https://varic.example.com',
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('https://varic.example.com/api/devtools/projects/', self.calls())
        self.assertNotIn('http://', self.calls())
        with open(os.path.join(self.repo, '.env.prod'), 'w') as fh:
            fh.write(f'VARIC_DOMAIN={TRIAL_IP}\nVARIC_TRIAL=1\n')
        open(self.log, 'w').close()
        r = self.run_sh(
            f'health {TRIAL_IP}; box_script_check {TRIAL_IP}', VARIC_URL_ECHO=f'http://{TRIAL_IP}'
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f'http://{TRIAL_IP}/box/install.sh', self.calls())
        self.assertNotIn('https://', self.calls())


if __name__ == '__main__':
    unittest.main()
