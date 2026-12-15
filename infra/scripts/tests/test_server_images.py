"""The self-host server images: one workflow builds all three for both architectures.

A self-hosted server pulls `ghcr.io/varic-org/varic-{backend,renderer,web}` (the names
docker-compose.prod.yml already carries), on amd64 or arm64. `.github/workflows/server-images.yml`
builds them on an arm64 runner (amd64 under QEMU); a release tag pushed to varic-org/varic is the
only thing that pushes and signs them.

Static text checks: this repo ships no YAML library (test_image_contract.py says why).

    python3 -m unittest discover -s infra/scripts/tests -p test_server_images.py -v
"""

import base64
import os
import re
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding='utf-8') as fh:
        return fh.read()


VERIFY = 'infra/scripts/selfhost/verify_images.sh'
WORKFLOW = _read('.github/workflows/server-images.yml')
DOCKERFILE_WEB = _read('Dockerfile.web')
IMAGES = {
    'varic-backend': 'services/backend/Dockerfile.prod',
    'varic-renderer': 'services/renderer/Dockerfile',
    'varic-web': 'Dockerfile.web',
}


class ServerImagesWorkflow(unittest.TestCase):
    def test_builds_each_compose_image_from_its_compose_dockerfile(self):
        compose = _read('docker-compose.prod.yml')
        for name, dockerfile in IMAGES.items():
            with self.subTest(image=name):
                self.assertIn(f'ghcr.io/varic-org/{name}:', compose)
                self.assertRegex(WORKFLOW, rf'(?m)^\s*build_one {name} {re.escape(dockerfile)}\b')

    def test_both_platforms_and_a_loud_refusal_without_emulation(self):
        self.assertIn('linux/amd64,linux/arm64', WORKFLOW)
        self.assertRegex(WORKFLOW, r'docker buildx inspect \S+ --bootstrap')
        self.assertIn('NO linux/amd64 ON THIS RUNNER', WORKFLOW)
        self.assertIn('One-time fix: docker run --privileged --rm tonistiigi/binfmt', WORKFLOW)

    def test_only_a_release_tag_on_the_public_repository_pushes(self):
        self.assertRegex(WORKFLOW, r"(?m)^  push:\n    tags: \['v\*\.\*\.\*'\]")
        self.assertIn('workflow_call:', WORKFLOW)
        self.assertIn('workflow_dispatch:', WORKFLOW)
        self.assertRegex(WORKFLOW, r'push:\n(?:\s+.*\n)*?\s+default: false')
        self.assertIn(
            "if: github.event_name != 'push' || github.repository == 'varic-org/varic'", WORKFLOW
        )
        self.assertIn('[ "$REPO" = varic-org/varic ] || fail', WORKFLOW)
        self.assertIn('[ "$REF" = "refs/tags/v$version" ] || fail', WORKFLOW)
        self.assertNotIn('VARIC_IMAGES_PUSH', WORKFLOW)
        self.assertIn('--password-stdin', WORKFLOW)

    def test_web_stamps_the_commit_the_box_bundle_names(self):
        self.assertIn('--build-arg RUNNER_VERSION=', WORKFLOW)
        self.assertIn('RUNNER_VERSION: ${{ github.sha }}', WORKFLOW)

    def test_images_carry_source_revision_and_version(self):
        for label in ('source=https://github.com/varic-org/varic', 'revision=', 'version='):
            self.assertIn(f'org.opencontainers.image.{label}', WORKFLOW)

    def test_a_hosted_arm64_runner_unless_one_is_named(self):
        self.assertIn(
            """runs-on: ${{ fromJSON(vars.LINUX_ARM64_RUNNER || '["ubuntu-24.04-arm"]') }}""",
            WORKFLOW,
        )
        step = WORKFLOW.split('- name: QEMU for linux/amd64\n', 1)[1].split('\n\n', 1)[0]
        self.assertIn("if: runner.environment == 'github-hosted'", step)
        self.assertRegex(step, r'tonistiigi/binfmt@sha256:[0-9a-f]{64} --install amd64')


class WebImageBuildsOffEmulation(unittest.TestCase):
    def test_architecture_free_stages_run_on_the_build_platform(self):
        stages = re.findall(
            r'(?m)^FROM\s+(--platform=\S+\s+)?\S+(?:\s+AS\s+(\w+))?', DOCKERFILE_WEB
        )
        froms = {stage: platform for platform, stage in stages}
        self.assertEqual(froms.get('builder'), '--platform=$BUILDPLATFORM ')
        self.assertEqual(froms.get('box'), '--platform=$BUILDPLATFORM ')
        self.assertEqual(froms.get(''), '', 'the nginx stage must stay the target platform')


class KeylessSigning(unittest.TestCase):
    """Every pushed image signed by digest with the job's OIDC identity; no key exists."""

    def test_the_job_may_mint_an_oidc_token(self):
        self.assertIn('id-token: write', WORKFLOW)

    def test_cosign_is_installed_per_job_pinned_by_sha_only_when_pushing(self):
        step = WORKFLOW.split('- name: cosign\n', 1)[1].split('\n\n', 1)[0]
        self.assertIn("if: env.PUSH == 'true'", step)
        self.assertRegex(step, r'uses: sigstore/cosign-installer@[0-9a-f]{40} #')
        self.assertRegex(step, r'cosign-release: v3\.')
        self.assertIn('install-dir: ${{ runner.temp }}', step)

    def test_signs_the_pushed_digest_never_a_tag(self):
        build = WORKFLOW.split('build_one() {', 1)[1]
        push = build.split('if [ "$PUSH" = true ]; then\n', 1)[1].split(' fi\n', 1)[0]
        self.assertIn('containerimage.digest', push)
        self.assertIn('cosign sign --yes "$ref@$digest"', push)
        self.assertNotRegex(WORKFLOW, r'cosign (sign|verify).*--key\b')

    def test_every_push_is_verified_the_way_a_server_verifies(self):
        step = WORKFLOW.split('- name: verify the signatures\n', 1)[1].split('\n\n', 1)[0]
        self.assertIn("if: env.PUSH == 'true'", step)
        self.assertIn(f'run: {VERIFY} "$VERSION"', step)

    def test_identity_pins_the_public_workflow_at_the_release_tag(self):
        r = subprocess.run(
            [
                'bash',
                '-c',
                f'set -- 1.2.3; . /dev/stdin <<<"$(sed -n "/^version=/,/^ISSUER=/p" {os.path.join(ROOT, VERIFY)})"; echo "$identity"',
            ],
            env={'PATH': '/usr/bin:/bin'},
            capture_output=True,
            text=True,
        )
        ident = r.stdout.strip()
        base = 'https://github.com/varic-org/varic/.github/workflows/'
        self.assertRegex(base + 'server-images.yml@refs/tags/v1.2.3', ident)
        for other in (
            base + 'server-images.yml@refs/heads/main',
            base + 'server-images.yml@refs/tags/v1.2.4',
            base + 'server-images.yml@refs/tags/v1x2x3',
            base + 'server-images.yml@refs/tags/v1.2.3.evil',
            base + 'ci.yml@refs/tags/v1.2.3',
            'https://github.com/varic-org/other/.github/workflows/server-images.yml@refs/tags/v1.2.3',
            'https://github.com/someone/varic/.github/workflows/server-images.yml@refs/tags/v1.2.3',
        ):
            self.assertNotRegex(other, ident)
        self.assertIn("ISSUER='https://token.actions.githubusercontent.com'", _read(VERIFY))


COSIGN = r"""#!/bin/bash
if [ "$1" = version ]; then echo "GitVersion:    ${COSIGN_VERSION:-v3.1.4}"; exit 0; fi
printf '%s\n' "$*" >>"$STUB_LOG"
[ -z "${DOCKER_CONFIG:-}" ] || { echo "$DOCKER_CONFIG" >>"$STUB_LOG.dir"; cat "$DOCKER_CONFIG/config.json" >>"$STUB_LOG.cfg"; }
case "$*" in *"${FAIL_ON:-none}"*) exit 1 ;; esac
"""


class VerifyImages(unittest.TestCase):
    """verify_images.sh with cosign stubbed: what the installer gets back."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.bin = os.path.join(self.dir, 'bin')
        os.mkdir(self.bin)
        self.log = os.path.join(self.dir, 'calls.log')
        open(self.log, 'w').close()

    def with_cosign(self):
        path = os.path.join(self.bin, 'cosign')
        with open(path, 'w') as fh:
            fh.write(COSIGN)
        os.chmod(path, 0o755)

    def run_it(self, *args, **env):
        full = {
            'PATH': f'{self.bin}:/usr/bin:/bin',
            'STUB_LOG': self.log,
            'TMPDIR': self.dir,
            **env,
        }
        return subprocess.run(
            ['bash', os.path.join(ROOT, VERIFY), *args], env=full, capture_output=True, text=True
        )

    def calls(self, suffix=''):
        try:
            with open(self.log + suffix) as fh:
                return fh.read()
        except FileNotFoundError:
            return ''

    def test_no_cosign_skips_with_a_warning(self):
        r = self.run_it('0.2.47')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('signatures were NOT checked', r.stderr)

    def test_all_three_verified_against_the_pinned_identity(self):
        self.with_cosign()
        r = self.run_it('0.2.47')
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = self.calls().splitlines()
        self.assertEqual(len(lines), 3)
        for line, name in zip(lines, ('varic-backend', 'varic-renderer', 'varic-web'), strict=True):
            self.assertTrue(
                line.startswith('verify --certificate-identity-regexp ^https://github'), line
            )
            self.assertIn(
                '--certificate-oidc-issuer https://token.actions.githubusercontent.com', line
            )
            self.assertTrue(line.endswith(f'ghcr.io/varic-org/{name}:0.2.47'), line)

    def test_a_bad_signature_fails_closed_and_stops(self):
        self.with_cosign()
        r = self.run_it('0.2.47', FAIL_ON='varic-renderer')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('varic-renderer:0.2.47: no valid signature', r.stderr)
        self.assertNotIn('varic-web', self.calls())

    def test_cosign_2_is_refused_not_trusted(self):
        self.with_cosign()
        r = self.run_it('0.2.47', COSIGN_VERSION='v2.6.5')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('install cosign 3 or newer', r.stderr)
        self.assertEqual(self.calls(), '')

    def test_no_version_is_a_usage_error(self):
        self.with_cosign()
        self.assertNotEqual(self.run_it().returncode, 0)

    def test_a_registry_token_goes_in_a_throwaway_config_never_argv(self):
        self.with_cosign()
        token = 'ghp_' + 'x' * 36
        r = self.run_it('0.2.47', VARIC_REGISTRY_USER='bot', VARIC_REGISTRY_TOKEN=token)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(token, self.calls())
        auth = base64.b64encode(f'bot:{token}'.encode()).decode()
        self.assertIn(f'"ghcr.io":{{"auth":"{auth}"}}', self.calls('.cfg'))
        cfg_dir = self.calls('.dir').splitlines()[0]
        self.assertTrue(cfg_dir.startswith(self.dir))
        self.assertFalse(os.path.exists(cfg_dir), 'the config holding the token outlived the run')

    def test_a_token_without_a_user_is_refused(self):
        self.with_cosign()
        r = self.run_it('0.2.47', VARIC_REGISTRY_TOKEN='t')
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.calls(), '')


if __name__ == '__main__':
    unittest.main()
