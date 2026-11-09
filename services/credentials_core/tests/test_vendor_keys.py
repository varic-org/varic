"""python -m unittest credentials_core.tests.test_vendor_keys -v"""

import unittest
from unittest.mock import MagicMock, patch

import httpx

from credentials_core import vendor_keys


class VendorKeyTests(unittest.TestCase):
    def test_tail_keeps_the_prefix_and_last_four(self):
        self.assertEqual(vendor_keys.tail('sk-proj-abcdefghijklmnop9f3a'), 'sk-proj-…9f3a')
        self.assertEqual(vendor_keys.tail('AIzaSyabcdefghijk7Qk2'), 'AIza…7Qk2')
        self.assertEqual((vendor_keys.tail('short'), vendor_keys.tail('')), ('…', ''))

    def test_check_reads_the_status_code_never_the_body(self):
        for code, ok, said in ((200, True, ''), (401, False, '401 — key revoked or wrong'),
                               (500, None, 'OpenAI answered 500.')):  # fmt: skip
            resp = MagicMock(status_code=code, text='sk-echoed-back')
            with patch.object(vendor_keys.httpx, 'get', return_value=resp):
                got = vendor_keys.check('openai', 'sk-x')
            self.assertEqual((got['ok'], got['error']), (ok, said))
        with patch.object(vendor_keys.httpx, 'get', side_effect=httpx.ConnectError('down')):
            self.assertIsNone(vendor_keys.check('google', 'k')['ok'])
        with self.assertRaises(ValueError):
            vendor_keys.check('nope', 'k')
