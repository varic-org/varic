"""install.sh on an update removes old varic releases before it checks the disk.

Every update used to leave the old release's images behind until the disk was full (a 38 GB
server held 21 GB of them). Kept: what `current` and `previous` pin. Removed: any other
ghcr.io/varic-org image and release directory. Never another vendor's image.
"""

import os
import re

from selfhost_install_base import Install


class Prune(Install):
    def setUp(self):
        super().setUp()
        self.installed('0.3.0')
        self.opt = os.path.join(self.root, 'opt', 'varic')
        self.rel = os.path.join(self.opt, 'releases')
        self.ids = os.path.join(self.dir, 'ids')
        self.images = os.path.join(self.dir, 'images')
        for v in ('0.2.8', '0.2.9'):
            os.makedirs(os.path.join(self.rel, v))
        with open(os.path.join(self.rel, '0.2.9', 'docker-compose.prod.yml'), 'w') as fh:
            fh.write('services:\n  backend:\n    image: ghcr.io/varic-org/varic-backend@sha256:p\n')
        os.symlink(os.path.join(self.rel, '0.2.9'), os.path.join(self.opt, 'previous'))
        refs = re.findall(r'^ *image: *(\S+)', self.compose('0.3.0'), re.M)
        with open(self.ids, 'w') as fh:
            fh.writelines(f'{r} sha256:cur{i}\n' for i, r in enumerate(refs))
            fh.write('ghcr.io/varic-org/varic-backend@sha256:p sha256:prev\n')
        with open(self.images, 'w') as fh:
            fh.write(
                'sha256:cur0 ghcr.io/varic-org/varic-backend <none> sha256:c\n'
                'sha256:prev ghcr.io/varic-org/varic-backend <none> sha256:p\n'
                'sha256:old1 ghcr.io/varic-org/varic-backend 0.2.8 <none>\n'
                'sha256:old2 ghcr.io/varic-org/varic-web <none> sha256:oldd\n'
                'sha256:x postgres 15 <none>\n'
            )
        with open(self.present, 'a') as fh:
            fh.write('ghcr.io/varic-org/varic-backend@sha256:p\n')
        self.have('0.3.1', tag='2')

    def update(self, **env):
        return self.run_install('0.3.1', tag='2', STUB_IDS=self.ids, STUB_IMAGES=self.images, **env)

    def removed(self):
        return [
            ln[len('docker image rm ') :]
            for ln in self.calls().splitlines()
            if ln.startswith('docker image rm ')
        ]

    def test_an_update_removes_old_varic_images_and_releases_and_keeps_current_and_previous(self):
        r = self.update()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            sorted(self.removed()),
            ['ghcr.io/varic-org/varic-backend:0.2.8', 'ghcr.io/varic-org/varic-web@sha256:oldd'],
        )
        self.assertEqual(sorted(os.listdir(self.rel)), ['0.2.9', '0.3.0', '0.3.1'])
        self.assertEqual(self.varic_line()[-1], 'VARIC 0.3.1 _apply')

    def test_an_image_listed_with_no_digest_is_removed_by_its_id(self):
        # The containerd image store lists a pulled image with an empty digest column.
        with open(self.images, 'w') as fh:
            fh.write(
                'sha256:prev ghcr.io/varic-org/varic-backend <none> \n'
                'sha256:old3 ghcr.io/varic-org/varic-renderer <none> \n'
            )
        r = self.update()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.removed(), ['sha256:old3'])

    def test_nothing_pinned_readable_removes_nothing(self):
        open(self.ids, 'w').close()
        r = self.update(IMAGE_ID='')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.removed(), [])
        self.assertIn('0.2.8', os.listdir(self.rel))

    def test_an_update_short_on_disk_frees_old_releases_first_then_says_so(self):
        r = self.update(FREE_KB=str(3 * 1048576))
        self.assertEqual(r.returncode, 1)
        self.assertIn(
            'need 5 GB free disk, have 3 GB (old varic releases already removed', r.stderr
        )
        self.assertEqual(len(self.removed()), 2)
        self.assertNotIn('pull', self.calls().split('docker image rm')[-1])

    def test_a_first_install_short_on_disk_refuses_before_docker(self):
        open(self.log, 'w').close()
        for f in ('.installed', 'current'):
            os.remove(os.path.join(self.opt, f))
        r = self.run_install('0.3.1', '--trial', tag='2', FREE_KB=str(3 * 1048576))
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stderr, r'need \d+ GB free disk, have 3 GB')
        self.assertNotIn('docker ', self.calls())


if __name__ == '__main__':
    import unittest

    unittest.main()
