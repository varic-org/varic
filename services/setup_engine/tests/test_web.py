"""Setup can read a URL the person gives it -- a public one. Private and internal addresses,
the cloud metadata service above all, are refused before anything connects.

The public site is a stub on this machine, reached under a public-looking name whose DNS answer
the test supplies (`setup_core.webread.vetted`, which every hop reads): the pinned connection then goes to exactly that address.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_web -v
"""

from __future__ import annotations

import http.server
import threading
import unittest
from unittest import mock

from setup_core import webread
from setup_engine import web
from setup_engine.home_harness import isolate_home

_PAGE = (
    b'<html><head><title>Setup docs</title><style>p{color:red}</style>'
    b'<script>var secret=1</script></head><body><h1>Install</h1>'
    b'<p>Run <code>make dev</code> then open port 8080.</p></body></html>'
)


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path == '/hop':
            self.send_response(302)
            self.send_header('Location', 'http://169.254.169.254/latest/meta-data/')
            self.end_headers()
            return
        if self.path == '/bin':
            self.send_response(200)
            self.send_header('Content-Type', 'application/octet-stream')
            self.end_headers()
            self.wfile.write(b'\x00\x01')
            return
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(_PAGE)

    def log_message(self, *a):
        pass


class ReadUrlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.port = cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        isolate_home(self)
        real = webread.vetted

        def vetted(host):
            return ['127.0.0.1'] if host == 'docs.example.com' else real(host)

        patch = mock.patch.object(webread, 'vetted', side_effect=vetted)
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_public_page_is_read_as_text(self):
        text, err = web.read_url(f'http://docs.example.com:{self.port}/setup')
        self.assertFalse(err, text)
        self.assertIn('Setup docs', text)
        self.assertIn('Run make dev then open port 8080.', text)
        self.assertNotIn('var secret', text)
        self.assertNotIn('color:red', text)

    def test_the_metadata_service_and_private_addresses_are_refused(self):
        for url in (
            'http://169.254.169.254/latest/meta-data/',
            'http://metadata.google.internal/computeMetadata/v1/',
            'http://10.0.0.5/',
            'http://192.168.1.1:8080/',
            f'http://127.0.0.1:{self.port}/',
            f'http://localhost:{self.port}/',
            'http://[::1]/',
            'http://2852039166/',
        ):
            text, err = web.read_url(url)
            self.assertTrue(err, url)
            self.assertIn('refused', text, url)

    def test_a_redirect_into_a_private_address_is_refused(self):
        text, err = web.read_url(f'http://docs.example.com:{self.port}/hop')
        self.assertTrue(err)
        self.assertIn('169.254.169.254', text)

    def test_only_http_and_text(self):
        self.assertTrue(web.read_url('file:///etc/passwd')[1])
        self.assertTrue(web.read_url('ftp://example.com/x')[1])
        self.assertTrue(web.read_url('http://user:pw@example.com/')[1])
        text, err = web.read_url(f'http://docs.example.com:{self.port}/bin')
        self.assertTrue(err)
        self.assertIn('not text', text)


if __name__ == '__main__':
    unittest.main()
