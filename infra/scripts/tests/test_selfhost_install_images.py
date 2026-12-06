"""infra/selfhost/install.sh: the images. The public images pull with no token and no question; a
refused pull asks for one once, hidden, and it never reaches the output or a command line; pulled
images must pass signature verification; images loaded from tars are trusted only by id + layers.

    python3 -m unittest discover -s infra/scripts/tests -p 'test_selfhost_install*.py'
"""

import os
import re
import unittest

import selfhost_install_base as base
from selfhost_install_base import CFG, INSTALL, LAYERS, TOKEN, pin, release


class Install(base.Install):
    # ── private images: the token ──
    def assert_token_hidden(self, r):
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(TOKEN, r.stdout + r.stderr)
        log = self.calls()
        self.assertNotIn(TOKEN, log, 'never on a command line')
        with open(self.log + '.login') as fh:
            self.assertEqual(fh.read().strip(), TOKEN, 'docker login got it on stdin')
        with open(self.log + '.env') as fh:
            self.assertNotIn(TOKEN, fh.read(), 'not handed on to varic')
        self.assertIn('docker login ghcr.io -u varic --password-stdin', log)
        cfg = re.search(r'login-config (\S+)', log).group(1)
        self.assertTrue(
            cfg.startswith(os.path.join(self.dir, 'varic-registry.')), 'a throwaway config'
        )
        self.assertIn(f'pull-config {cfg}', log)
        self.assertFalse(os.path.exists(cfg), 'removed before the hand-over')
        self.assertNotIn('docker logout', log, "root's own ghcr.io login is never touched")
        for img in release('1').values():
            self.assertIn(img['digest'], log)

    def test_r679_token_file_is_used_and_never_echoed(self):
        f = os.path.join(self.dir, 'token')
        with open(f, 'w') as fh:
            fh.write(TOKEN + '\n')
        self.assert_token_hidden(self.run_install('0.3.0', '--trial', '--registry-token-file', f))

    def test_r679_token_from_the_environment_is_never_echoed(self):
        self.assert_token_hidden(self.run_install('0.3.0', '--trial', VARIC_REGISTRY_TOKEN=TOKEN))

    def test_public_images_pull_without_a_token_and_without_a_question(self):
        # A terminal is open and nothing is typed: the public images must not need an answer.
        r = self.run_install('0.3.0', '--trial', '--no-box', tty='', FREE_KB=str(20 * 1048576))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn('ghcr.io token', r.stderr)
        self.assertNotIn('docker login', self.calls(), 'no token, no login: public images')

    def test_a_refused_pull_asks_for_the_token_once_hidden_and_retries(self):
        r = self.run_install(
            '0.3.0',
            '--trial',
            '--no-box',
            tty=TOKEN + '\n',
            FREE_KB=str(20 * 1048576),
            PULL_RC='auth',
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('refused the pull', r.stderr)
        self.assertIn('not shown', r.stderr)
        self.assertEqual(r.stderr.count('not shown'), 1, 'asked once, not per image')
        self.assert_token_hidden(r)
        log = self.calls()
        self.assertLess(
            log.index('docker pull'), log.index('docker login'), 'tried anonymously first'
        )

    def test_a_refused_pull_with_no_terminal_says_what_to_do(self):
        r = self.run_install('0.3.0', '--trial', '--no-box', PULL_RC='auth')
        self.assertEqual(r.returncode, 1)
        self.assertIn('--registry-token-file', r.stderr)
        self.assertNotIn('docker login', self.calls())

    def test_an_expired_token_given_up_front_does_not_block_the_public_images(self):
        # Prod kept a token file from before the images went public; once it expired, every
        # release stopped at the login (2026-12-06, v1.0.4). The public images need none.
        f = os.path.join(self.dir, 'token')
        with open(f, 'w') as fh:
            fh.write(TOKEN + '\n')
        r = self.run_install('0.3.0', '--trial', '--registry-token-file', f, LOGIN_RC='1')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('pulling without one', r.stderr)
        self.assertNotIn(TOKEN, r.stdout + r.stderr)
        log = self.calls()
        self.assertNotIn(TOKEN, log)
        cfg = re.search(r'login-config (\S+)', log).group(1)
        self.assertNotIn(f'pull-config {cfg}', log, 'pulled without the refused login')
        self.assertFalse(os.path.exists(cfg))
        for img in release('1').values():
            self.assertIn(img['digest'], log)

    def test_the_public_images_pull_with_no_home_set(self):
        # varic-deploy runs the update in a systemd-run unit with no HOME (2026-12-06, v1.0.4).
        r = self.run_install('0.3.0', '--trial', HOME=None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn('parameter not set', r.stderr)

    def test_an_expired_token_with_private_images_still_fails_the_pull(self):
        f = os.path.join(self.dir, 'token')
        with open(f, 'w') as fh:
            fh.write(TOKEN + '\n')
        r = self.run_install(
            '0.3.0', '--trial', '--registry-token-file', f, LOGIN_RC='1', PULL_RC='auth'
        )
        self.assertEqual(r.returncode, 1)
        self.assertIn('--registry-token-file', r.stderr)

    def test_r679_pulled_images_must_pass_signature_verification(self):
        r = self.run_install('0.3.0', '--trial')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('VERIFY 0.3.0 user=varic', self.calls())
        r = self.run_install('0.3.1', tag='2', VERIFY_RC='1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('failed signature verification', r.stderr)
        self.assertFalse(
            os.path.exists(os.path.join(self.root, 'opt', 'varic', 'releases', '0.3.1'))
        )

    def test_r679_a_failed_pull_says_how_to_get_the_images(self):
        r = self.run_install('0.3.0', '--trial', PULL_RC='1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('--images-from', r.stderr)
        self.assertNotIn('docker login', self.calls(), 'no token, no login: public images')

    # ── images loaded from docker save tars ──
    def load(self, **env):
        d = os.path.join(self.dir, 'imgs')
        os.mkdir(d)
        open(os.path.join(d, 'varic.tar'), 'w').close()
        loads = ' '.join(f'{img["repo"]}:{img["tag"]}' for img in release('1').values())
        return d, self.run_install('0.3.0', '--trial', '--images-from', d, LOADS=loads, **env)

    def test_r679_loaded_image_without_digest_is_accepted_by_its_id_and_layers(self):
        d, r = self.load(IMAGE_LAYERS=' '.join(LAYERS), IMAGE_ID=CFG)
        self.assertEqual(r.returncode, 0, r.stderr)
        log = self.calls()
        self.assertIn(f'docker load -i {d}/varic.tar', log)
        self.assertNotIn('docker pull', log)
        h = pin.layers_hash(LAYERS)[:12]
        self.assertIn(f'image: varic.local/varic-web:0.3.0-{h}', self.compose('0.3.0'))
        self.assertIn(f'image: varic.local/postgres:16-{h}', self.compose('0.3.0'))
        self.assertIn('signatures were not verified', r.stderr)
        self.assertNotIn('VERIFY', log)

    def test_r679_loaded_image_with_other_layers_is_not_trusted(self):
        _, r = self.load(IMAGE_LAYERS='sha256:evil', IMAGE_ID=CFG)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('is not the pinned one', r.stderr)
        self.assertIn('docker pull ghcr.io/varic-org/varic-web@sha256:', self.calls())

    def test_r679_loaded_image_with_another_id_is_not_trusted(self):
        _, r = self.load(IMAGE_LAYERS=' '.join(LAYERS), IMAGE_ID='sha256:' + 'f' * 64)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('docker pull ghcr.io/varic-org/varic-web@sha256:', self.calls())


class Render(unittest.TestCase):
    def test_r679_render_fills_the_one_marker(self):
        with open(INSTALL) as fh:
            out = pin.render(fh.read(), '0.3.0', release('1'))
        self.assertNotIn(pin.MARK, out)
        self.assertIn("VARIC_VERSION='0.3.0'", out)
        img = release('1')['varic-backend']
        self.assertIn(f'varic-backend {img["repo"]} 0.3.0 {img["digest"]} amd64.layers=', out)
        self.assertIn(f'amd64.id={CFG},', out)


if __name__ == '__main__':
    unittest.main()
