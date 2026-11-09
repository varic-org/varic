"""The owned read-only loop spends a proxy token at Varic's proxy, never at the vendor: a box's
job token, or the desktop's team pass (`llm_core.providers.base.pass_route`).

Split from test_review_vendor.py (the 500-line ceiling).
"""

import os
import subprocess
import tempfile
import unittest
from unittest import mock

from llm_core import vendor_complete as vc
from llm_core import vendor_tools as vt
from runner.tests.test_review_vendor import FINAL_MAP, GOOGLE_MODEL, OPENAI_MODEL, _round, rvv


class ProxyTokenTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='rvv-proxy-')
        self.addCleanup(lambda: subprocess.run(['rm', '-rf', self.root], check=False))
        with open(os.path.join(self.root, 'x.py'), 'w') as f:
            f.write('the real content\n')

    def test_a_proxy_token_is_spent_at_the_proxy_never_the_vendor(self):
        # A box's job token, or the desktop's team pass: good only at Varic's proxy.
        from llm_core.providers import base

        seen = []

        class Row:
            def can(self, _):
                return False

            def tool_round(self, *args):
                seen.append(args[8])
                return _round(FINAL_MAP)

        self.addCleanup(base.allow_relays, {})
        creds = {
            'provider_keys': {'openai': 'vjt_job'},
            'llm_base_urls': {'openai': 'https://varic.test/llm/openai/v1'},
        }
        with mock.patch.dict(vt.REGISTRY, {'openai': Row()}):
            rvv.run_readonly_stage('map it', OPENAI_MODEL, 'openai', self.root, creds, 60)
            self.assertEqual(seen, ['https://varic.test/llm/openai'])
            creds['llm_base_urls'] = {}
            with self.assertRaises(vc.VendorRefused):
                rvv.run_readonly_stage('map it', OPENAI_MODEL, 'openai', self.root, creds, 60)
        self.assertEqual(len(seen), 1)

    def test_a_google_proxy_url_loses_its_v1beta_so_the_sdk_adds_it_once(self):
        # Hosted hands Gemini's proxy base with /v1beta on; llm_core adds its own. Kept on, the
        # proxy got /llm/google/v1beta/v1beta/models/... and answered 404.
        from llm_core.providers import base

        seen = []

        class Row:
            def can(self, _):
                return False

            def tool_round(self, *args):
                seen.append(args[8])
                return _round(FINAL_MAP)

        self.addCleanup(base.allow_relays, {})
        creds = {
            'provider_keys': {'google': 'vjt_job'},
            'llm_base_urls': {'google': 'https://varic.test/llm/google/v1beta'},
        }
        with mock.patch.dict(vt.REGISTRY, {'google': Row()}):
            rvv.run_readonly_stage('map it', GOOGLE_MODEL, 'google', self.root, creds, 60)
        self.assertEqual(seen, ['https://varic.test/llm/google'])


if __name__ == '__main__':
    unittest.main()
