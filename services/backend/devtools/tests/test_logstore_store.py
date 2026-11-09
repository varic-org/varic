"""The log store itself — round-trip integrity and backend/scheme dispatch.

gzip round-trip over ascii, empty, unicode + null bytes, CRLF and 5MB; the
<root>/<project>/<Y>/<M>/<D>/job-<id>.log.gz path layout; stream() agreeing with read();
and the dispatch table — default file, s3, unknown backend and unknown URI scheme raise,
and an s3:// URI without boto3 fails LOUDLY rather than falling through to a file read.
Its three call sites are test_logstore_complete/_upload/_backfill.

DB-GATED: needs the Postgres test DB (see how test_claim_gate.py is run).
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from unittest import mock

from django.test import TestCase
from django.utils import timezone

from devtools import logstore
from devtools.logstore import (
    FileSystemLogStore,
    S3LogStore,
    get_log_store,
)


class _FakeJob:
    """Minimal stand-in for a RunJob — put() only reads .id and .project_id."""

    def __init__(self, job_id=1, project_id=1):
        self.id = job_id
        self.project_id = project_id


def _store(tmp_root):
    with mock.patch.dict(os.environ, {'LOG_STORE_ROOT': tmp_root, 'LOG_STORE_BACKEND': 'file'}):
        return get_log_store()


class FileStoreRoundTripTest(TestCase):
    def setUp(self):
        self.root = self.mk_root()

    def mk_root(self):
        import tempfile

        d = tempfile.mkdtemp(prefix='ls-rt-')
        self.addCleanup(lambda: __import__('shutil').rmtree(d, ignore_errors=True))
        return d

    def _rt(self, text, job_id=1, project_id=1):
        with mock.patch.dict(
            os.environ, {'LOG_STORE_ROOT': self.root, 'LOG_STORE_BACKEND': 'file'}
        ):
            store = get_log_store()
            uri = store.put(_FakeJob(job_id, project_id), text)
            return uri, logstore.read(uri)

    def test_ascii_roundtrip(self):
        _, got = self._rt('hello world\nline two\n')
        self.assertEqual(got, b'hello world\nline two\n')

    def test_empty_string(self):
        uri, got = self._rt('')
        self.assertEqual(got, b'')

    def test_unicode_and_null_bytes(self):
        text = 'héllo ☃ wörld\x00mid\x00end\nданные'
        _, got = self._rt(text)
        self.assertEqual(got, text.encode('utf-8'))

    def test_embedded_newlines_and_crlf(self):
        text = 'a\r\nb\rc\n\n\nd'
        _, got = self._rt(text)
        self.assertEqual(got, text.encode('utf-8'))

    def test_large_5mb(self):
        text = 'x' * (5 * 1024 * 1024)
        _, got = self._rt(text)
        self.assertEqual(len(got), 5 * 1024 * 1024)
        self.assertEqual(got, text.encode('utf-8'))

    def test_path_layout_uses_project_and_job_id(self):
        uri, _ = self._rt('z', job_id=4242, project_id=77)
        # <root>/<project_id>/<YYYY>/<MM>/<DD>/job-<job_id>.log.gz
        now = timezone.now()
        expected_tail = f'/77/{now.year:04d}/{now.month:02d}/{now.day:02d}/job-4242.log.gz'
        self.assertTrue(uri.startswith('file://'), uri)
        self.assertTrue(uri.endswith(expected_tail), uri)
        # File actually exists on disk under the configured root.
        local = uri[len('file://') :]
        self.assertTrue(os.path.exists(local), local)
        self.assertTrue(local.startswith(os.path.abspath(self.root)), local)

    def test_stream_matches_read(self):
        with mock.patch.dict(
            os.environ, {'LOG_STORE_ROOT': self.root, 'LOG_STORE_BACKEND': 'file'}
        ):
            store = get_log_store()
            uri = store.put(_FakeJob(9, 9), 'streamed-bytes\nok')
            with logstore.stream(uri) as fh:
                self.assertEqual(fh.read(), b'streamed-bytes\nok')


class DispatchTest(TestCase):
    def test_get_log_store_default_is_file(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('LOG_STORE_BACKEND', None)
            self.assertIsInstance(get_log_store(), FileSystemLogStore)

    def test_get_log_store_s3(self):
        with mock.patch.dict(os.environ, {'LOG_STORE_BACKEND': 's3'}):
            self.assertIsInstance(get_log_store(), S3LogStore)

    def test_get_log_store_unknown_backend_raises(self):
        with mock.patch.dict(os.environ, {'LOG_STORE_BACKEND': 'bogus'}):
            with self.assertRaises(ValueError):
                get_log_store()

    def test_unknown_uri_scheme_raises(self):
        with self.assertRaises(ValueError):
            logstore.read('ftp://nope/x')
        with self.assertRaises(ValueError):
            logstore.read('/raw/path/no/scheme')

    def test_s3_uri_without_boto3_gives_clear_error_not_wrong_read(self):
        # An s3:// URI must hit the S3 path. With boto3 absent it must raise a
        # clear RuntimeError — never silently fall through to a file read.
        import builtins

        real_import = builtins.__import__

        def fake_import(name, *a, **k):
            if name == 'boto3':
                raise ImportError('no boto3')
            return real_import(name, *a, **k)

        with mock.patch.object(builtins, '__import__', side_effect=fake_import):
            with self.assertRaises(RuntimeError) as ctx:
                logstore.read('s3://bucket/some/key.log.gz')
        self.assertIn('boto3', str(ctx.exception))
