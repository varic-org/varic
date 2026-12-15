"""R211: the extension's test build (dev mode, Load unpacked) is uat's alone. uat's publish uploads
the build, its version file and the download page naming them; production publishes nothing —
the public extension is the Chrome Web Store's.

Hermetic: release-extension.sh runs in a temp tree with a stand-in build.mjs (writes the zip),
a curl that finds nothing published and an rsync that copies into a local feed directory.

    python3 -m unittest test_release_extension_page -v   (from infra/scripts/tests)
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
BUILD = """import fs from 'node:fs';
const v = JSON.parse(fs.readFileSync('manifest.json', 'utf8')).version;
fs.writeFileSync(`varic-extension-${process.env.VARIC_ENV}-${v}.zip`, 'zip');
"""
RSYNC = """#!/bin/bash
args=(); for a in "$@"; do case "$a" in -*) ;; *) args+=("$a") ;; esac; done
dest="${args[${#args[@]}-1]}"
for src in "${args[@]:0:${#args[@]}-1}"; do cp "$src" "$dest"; done
"""


@unittest.skipUnless(shutil.which('node') and shutil.which('bash'), 'needs node and bash')
class ExtensionPagePerLane(unittest.TestCase):
    def publish(self, lane):
        tmp = tempfile.mkdtemp(prefix='ext-page-')
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        root = os.path.join(tmp, 'repo')
        for rel in (
            'infra/scripts/release-extension.sh',
            'infra/scripts/env_claude.sh',
            'apps/extension/distribution/extension.html',
        ):
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, rel), os.path.join(root, rel))
        ext = os.path.join(root, 'apps/extension')
        with open(os.path.join(ext, 'manifest.json'), 'w') as fh:
            json.dump({'version': '9.9.9'}, fh)
        with open(os.path.join(ext, 'build.mjs'), 'w') as fh:
            fh.write(BUILD)
        bin_dir, feed = os.path.join(tmp, 'bin'), os.path.join(tmp, 'feed')
        os.makedirs(bin_dir)
        os.makedirs(feed)
        for name, body in (('rsync', RSYNC), ('curl', '#!/bin/bash\nexit 22\n')):
            with open(os.path.join(bin_dir, name), 'w') as fh:
                fh.write(body)
            os.chmod(os.path.join(bin_dir, name), 0o755)
        r = subprocess.run(
            ['bash', 'infra/scripts/release-extension.sh', lane],
            cwd=root, capture_output=True, text=True, timeout=60,
            env={
                'PATH': f'{bin_dir}:{os.environ["PATH"]}',
                'HOME': tmp,
                'VARIC_RELEASE_HOST': '',
                'VARIC_RELEASE_DIR': feed,
                'VARIC_RELEASE_BASE_URL': 'https://feed.test/desktop',
            },
        )  # fmt: skip
        return r, sorted(os.listdir(feed))

    def test_uat_publishes_its_build_and_the_page_naming_it(self):
        r, files = self.publish('uat')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(
            files,
            [
                'extension-uat.json',
                'extension.html',
                'varic-extension-uat-9.9.9.zip',
                'varic-extension-uat.zip',
            ],
        )
        with open(
            os.path.join(ROOT, 'apps/extension/distribution/extension.html'), encoding='utf-8'
        ) as fh:
            page = fh.read()
        self.assertIn('href="varic-extension-uat.zip"', page)
        self.assertIn("fetch('extension-uat.json'", page)

    def test_production_publishes_nothing(self):
        r, files = self.publish('production')
        self.assertEqual(r.returncode, 2)
        self.assertIn('Chrome Web Store', r.stderr)
        self.assertEqual(files, [])


if __name__ == '__main__':
    unittest.main()
