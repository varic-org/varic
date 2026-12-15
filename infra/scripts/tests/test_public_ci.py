"""The quick-checks workflow every pull request runs, before any maintainer looks at it.

Plain-text assertions on purpose: the
pinned box has no YAML library in every lane, and these are the properties that matter — who may
trigger it, what it can touch, and that it never leaves the pinned container.
"""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
PUBLIC = os.path.join(ROOT, '.github', 'workflows', 'ci.yml')


QUICK_CHECKS = (
    'ruff check --output-format=github .',
    'ruff format --check .',
    'python infra/scripts/check_file_size.py',
    'python infra/scripts/test_gate.py',
    'npm run lint',
    'npm run typecheck',
    'VARIC_ENV=local npm run build --prefix apps/extension',
    'npm run build -w apps/frontend',
    'npm run build -w apps/control-panel',
)


class PublicCiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(PUBLIC) as f:
            cls.text = f.read()

    def test_runs_on_every_pull_request_without_a_label(self):
        self.assertRegex(self.text, r'\non:\n  pull_request:\n')
        self.assertNotIn('labeled', self.text)
        self.assertNotIn('github.event.label', self.text)

    def test_hosted_runners_only_and_no_secrets(self):
        self.assertNotIn('self-hosted', self.text)
        self.assertNotIn('secrets.', self.text)
        self.assertNotIn('environment:', self.text)
        self.assertEqual(self.text.count('runs-on: ubuntu-latest'), 3)

    def test_read_only_token_and_one_run_per_pr(self):
        self.assertIn('permissions:\n  contents: read\n', self.text)
        self.assertNotIn('write', self.text)
        self.assertIn('cancel-in-progress: true', self.text)

    def test_every_job_runs_inside_the_pinned_box_and_tears_it_down(self):
        jobs = re.findall(r'^  ([a-z]+):\n    runs-on:', self.text, re.M)
        self.assertEqual(jobs, ['python', 'tests', 'frontend'])
        self.assertEqual(self.text.count('bash infra/scripts/preflight-docker.sh --run'), 3)
        self.assertEqual(
            self.text.count('docker-compose.preflight.yml down --volumes --remove-orphans'), 3
        )
        self.assertEqual(self.text.count('if: always()'), 3)

    def test_the_quick_checks_run_the_gates(self):
        for cmd in QUICK_CHECKS:
            self.assertIn(cmd, self.text, cmd)
        self.assertNotIn('check_public_words', self.text)

    def test_what_is_left_out_is_named(self):
        for absent in ("preflight.sh'", 'renderer_container_check', 'e2e_ai.sh'):
            self.assertNotIn(absent, self.text)
        for word in ('golden journeys', 'renderer', 'AI tests'):
            self.assertIn(word, self.text)


if __name__ == '__main__':
    unittest.main()
