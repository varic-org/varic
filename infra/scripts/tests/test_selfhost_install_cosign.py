"""install.sh puts cosign on a host that has none, so the image signatures are checked
rather than warned about (selfhost_install_base.py has the fixture and the stubs).

    python3 -m unittest discover -s infra/scripts/tests -p test_selfhost_install_cosign.py
"""

import hashlib
import os
import unittest

import selfhost_install_base as base
from selfhost_install_base import INSTALL

COSIGN_URL = 'https://github.com/sigstore/cosign/releases/download/v3.1.6/cosign-linux-'
# The sums published beside the release (cosign_checksums.txt, v3.1.6).
SUMS = {
    'amd64': '318a99ade4156a0c4113aa983b46c0a0830fa7896a096c63121ee47b610a94c6',
    'arm64': 'bbb2ebc765f483cf9fac42da8763dddc2b55b350ee12ea0c44a520a6d6d52334',
}


class Install(base.Install):
    def curl_writes(self, body):
        # `curl -fsSL -o FILE URL`: write BODY to FILE, log the URL.
        self.stub_curl(
            '#!/bin/sh\necho "curl $*" >>"$STUB_LOG"\n'
            'out=""; prev=""; for a in "$@"; do [ "$prev" = -o ] && out="$a"; prev="$a"; done\n'
            f'[ -z "$out" ] || printf %s "{body}" >"$out"\n'
        )

    def stub_curl(self, body):
        path = os.path.join(self.bin, 'curl')
        with open(path, 'w') as fh:
            fh.write(body)
        os.chmod(path, 0o755)

    def cosign_on_host(self):
        return os.path.exists(os.path.join(self.root, 'usr', 'local', 'bin', 'cosign'))

    def test_the_pinned_sums_are_the_published_ones_for_both_architectures(self):
        with open(INSTALL) as fh:
            src = fh.read()
        self.assertIn('COSIGN_VERSION=3.1.6', src)
        for arch, digest in SUMS.items():
            self.assertIn(f'COSIGN_SHA256_{arch}={digest}', src)

    def test_a_host_without_cosign_gets_the_pinned_one_before_verification(self):
        body = 'not-really-cosign'
        self.curl_writes(body)
        # The pin is the published sum; the stub's bytes can never match it, so this test
        # drives the checksum through the sum of what the stub serves instead.
        with open(INSTALL) as fh:
            script = fh.read().replace(SUMS['amd64'], hashlib.sha256(body.encode()).hexdigest())
        patched = os.path.join(self.dir, 'install-patched.sh')
        with open(patched, 'w') as fh:
            fh.write(base.pin.render(script, '0.3.0', base.release('1', '0.3.0')))
        r = self.run_install('0.3.0', '--trial', script=patched)
        self.assertEqual(r.returncode, 0, r.stderr)
        log = self.calls()
        self.assertIn('curl -fsSL -o', log)
        self.assertIn(COSIGN_URL + 'amd64', log)
        self.assertTrue(self.cosign_on_host(), 'installed to /usr/local/bin/cosign')
        self.assertLess(log.index(COSIGN_URL), log.index('VERIFY 0.3.0'), 'cosign before verify')
        self.assertNotIn('could not fetch cosign', r.stderr)

    def test_arm64_asks_for_the_arm64_binary(self):
        r = self.run_install('0.3.0', '--trial', ARCH_M='aarch64')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(COSIGN_URL + 'arm64', self.calls())

    def test_a_download_that_fails_warns_and_the_install_goes_on(self):
        # The base stub's curl exits 1.
        r = self.run_install('0.3.0', '--trial')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('could not fetch cosign 3.1.6 for amd64', r.stderr)
        self.assertIn('signatures will NOT be checked', r.stderr)
        self.assertFalse(self.cosign_on_host())
        self.assertIn(
            'VERIFY 0.3.0', self.calls(), 'verification still runs (and warns on its own)'
        )

    def test_a_download_whose_checksum_does_not_match_is_never_installed(self):
        self.curl_writes('tampered')
        r = self.run_install('0.3.0', '--trial')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('could not fetch cosign', r.stderr)
        self.assertFalse(self.cosign_on_host(), 'bytes that do not match the pin never land')

    def test_a_host_that_has_cosign_downloads_nothing(self):
        path = os.path.join(self.bin, 'cosign')
        with open(path, 'w') as fh:
            fh.write('#!/bin/sh\necho "GitVersion: v3.1.6"\n')
        os.chmod(path, 0o755)
        r = self.run_install('0.3.0', '--trial')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(COSIGN_URL, self.calls())
        self.assertNotIn('cosign 3.1.6 (checks', r.stdout + r.stderr)

    def test_loaded_images_skip_verification_and_so_need_no_cosign(self):
        self.have('0.3.0')
        r = self.run_install('0.3.0', '--trial')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(COSIGN_URL, self.calls())


if __name__ == '__main__':
    unittest.main()
