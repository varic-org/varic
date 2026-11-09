"""A Varic pass (`vmp_…` team pass, `vjt_…` job token) is good only at Varic's model proxy.

Every vendor call in `llm_core` goes through one guard: a pass with no address is sent to the
proxy registered for its vendor, a pass at a registered proxy goes through, and anything else
is refused before a byte leaves — the pass never reaches a vendor's own address.

Run:
    cd services && python3 -m unittest llm_core.providers.tests.test_pass_guard
"""

import unittest

import httpx

from llm_core import vendor_complete, vendor_http, vendor_tools
from llm_core.providers import base

PROXY = 'https://varic.test/llm/anthropic'


def _reply(request):
    return httpx.Response(
        200,
        json={
            'content': [{'type': 'text', 'text': 'ok'}],
            'stop_reason': 'end_turn',
            'usage': {'input_tokens': 1, 'output_tokens': 1},
        },
    )


class PassGuard(unittest.TestCase):
    def setUp(self):
        self.seen = []
        self.transport = httpx.MockTransport(lambda r: self.seen.append(r) or _reply(r))
        self.addCleanup(base.allow_relays, {})

    def complete(self, key, base_url=None):
        return vendor_complete.complete(
            'anthropic', 'claude-haiku-4-5', key, 'hi', transport=self.transport, base_url=base_url
        )

    def test_a_pass_with_no_proxy_known_is_refused_before_any_call(self):
        for key in ('vmp_pass', 'vjt_job'):
            with self.assertRaises(base.VendorRefused):
                self.complete(key)
        self.assertEqual(self.seen, [])

    def test_a_pass_with_no_address_goes_to_its_vendors_proxy(self):
        base.allow_relays({'anthropic': PROXY})
        self.complete('vmp_pass')
        self.assertEqual(str(self.seen[0].url), PROXY + '/v1/messages')

    def test_a_pass_pointed_anywhere_but_the_proxy_is_refused(self):
        base.allow_relays({'anthropic': PROXY})
        with self.assertRaises(base.VendorRefused):
            self.complete('vmp_pass', base_url='https://api.anthropic.com')
        self.assertEqual(self.seen, [])

    def test_a_pass_for_another_vendors_proxy_is_refused(self):
        base.allow_relays({'openai': 'https://varic.test/llm/openai'})
        with self.assertRaises(base.VendorRefused):
            self.complete('vmp_pass')

    def test_a_real_key_still_goes_to_the_vendor(self):
        self.complete('sk-ant-real')
        self.assertEqual(self.seen[0].url.host, 'api.anthropic.com')

    def test_the_tool_loop_is_guarded_too(self):
        with self.assertRaises(base.VendorRefused):
            vendor_tools.tool_round(
                'anthropic', 'claude-haiku-4-5', 'vmp_pass', [{'role': 'user', 'content': 'x'}],
                [], transport=self.transport,
            )  # fmt: skip
        self.assertEqual(self.seen, [])

    def test_the_sdk_client_is_guarded_and_pointed_at_the_proxy(self):
        with self.assertRaises(base.VendorRefused):
            vendor_http.anthropic_client('vjt_job')
        base.allow_relays({'anthropic': PROXY})
        self.assertEqual(str(vendor_http.anthropic_client('vjt_job').base_url).rstrip('/'), PROXY)
        with self.assertRaises(base.VendorRefused):
            vendor_http.anthropic_client('vjt_job', base_url='https://api.anthropic.com')


if __name__ == '__main__':
    unittest.main()
