"""release-health.sh server checks a site at its root and a file URL as written.

uat's release failed twice on https://varic.ai/desktop/version.json: the check asked for
`version.json/` (a slash appended to every extra URL), which nginx answers 404.
"""

import os
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[3]
SCRIPT = ROOT / 'infra/scripts/release-health.sh'

# 401 for the API, 200 for everything else; every URL asked for is logged.
CURL = """#!/bin/sh
for a in "$@"; do url="$a"; done
echo "$url" >> "$CURL_LOG"
case "$url" in
  */api/*) printf 401 ;;
  */version.json/) printf 404 ;;
  *) printf 200 ;;
esac
"""


class ServerHealth(unittest.TestCase):
    def run_server(self, extra):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            (tmp / 'curl').write_text(CURL)
            (tmp / 'curl').chmod(0o755)
            log = tmp / 'urls'
            env = {
                **os.environ,
                'PATH': f'{tmp}:{os.environ["PATH"]}',
                'CURL_LOG': str(log),
                'VARIC_PUBLIC_URL': 'https://uat.example.test',
                'VARIC_CONTROL_URL': '',
                'VARIC_EXTRA_HEALTH_URLS': extra,
            }
            r = subprocess.run(
                ['bash', str(SCRIPT), 'server'], env=env, capture_output=True, text=True
            )
            return r, log.read_text().split() if log.exists() else []

    def test_a_file_url_is_checked_as_written(self):
        r, urls = self.run_server('https://varic.ai/desktop/version.json')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('https://varic.ai/desktop/version.json', urls)

    def test_a_site_is_checked_at_its_root(self):
        r, urls = self.run_server('https://varic.ai https://www.example.test/')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('https://varic.ai/', urls)
        self.assertIn('https://www.example.test/', urls)


if __name__ == '__main__':
    unittest.main()
