"""Pluggable storage for RunJob log text — keeps the bloat out of Postgres.

The configured backend (env `LOG_STORE_BACKEND=file|s3`) writes logs and returns
a self-describing URI (`file://...` / `s3://...`). Readers dispatch on the URI
scheme via the module-level `read()` / `stream()`, so a caller holding only a URI
can read it regardless of which backend is currently configured.
"""

import gzip
import io
import os

from django.conf import settings
from django.utils import timezone


def _date_parts():
    now = timezone.now()
    return f'{now.year:04d}', f'{now.month:02d}', f'{now.day:02d}'


class LogStore:
    def put(self, run_job, text: str) -> str:
        raise NotImplementedError

    def get(self, uri: str) -> bytes:
        raise NotImplementedError

    def open_stream(self, uri: str):
        raise NotImplementedError


class FileSystemLogStore(LogStore):
    def __init__(self):
        # The env var is read at call time (a test or an operator repoints it without a
        # restart); otherwise the profile's setting, whose hosted default is /app/joblogs.
        self.root = os.environ.get('LOG_STORE_ROOT') or settings.LOG_STORE_ROOT

    def _path(self, run_job) -> str:
        y, m, d = _date_parts()
        return os.path.join(self.root, str(run_job.project_id), y, m, d, f'job-{run_job.id}.log.gz')

    @staticmethod
    def _local_path(uri: str) -> str:
        return uri[len('file://') :]

    def put(self, run_job, text: str) -> str:
        path = self._path(run_job)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with gzip.open(path, 'wb') as f:
            f.write(text.encode('utf-8'))
        return f'file://{os.path.abspath(path)}'

    def get(self, uri: str) -> bytes:
        with gzip.open(self._local_path(uri), 'rb') as f:
            return f.read()

    def open_stream(self, uri: str):
        return gzip.open(self._local_path(uri), 'rb')


class S3LogStore(LogStore):
    def __init__(self):
        self.bucket = os.environ.get('LOG_STORE_S3_BUCKET', '')
        self.prefix = os.environ.get('LOG_STORE_S3_PREFIX', '').strip('/')

    def root(self) -> str:
        return f's3://{self.bucket}/{self.prefix}'

    @staticmethod
    def _client():
        try:
            import boto3
        except ImportError as e:
            raise RuntimeError(
                'boto3 is required for LOG_STORE_BACKEND=s3 — pip install boto3'
            ) from e
        return boto3.client('s3')

    @staticmethod
    def _split(uri: str):
        # s3://bucket/key/with/slashes
        rest = uri[len('s3://') :]
        bucket, _, key = rest.partition('/')
        return bucket, key

    def put(self, run_job, text: str) -> str:
        y, m, d = _date_parts()
        name = f'{run_job.project_id}/{y}/{m}/{d}/job-{run_job.id}.log.gz'
        key = f'{self.prefix}/{name}' if self.prefix else name
        self._client().put_object(
            Bucket=self.bucket, Key=key, Body=gzip.compress(text.encode('utf-8'))
        )
        return f's3://{self.bucket}/{key}'

    def get(self, uri: str) -> bytes:
        bucket, key = self._split(uri)
        body = self._client().get_object(Bucket=bucket, Key=key)['Body'].read()
        return gzip.decompress(body)

    def open_stream(self, uri: str):
        return io.BytesIO(self.get(uri))


def get_log_store() -> LogStore:
    backend = os.environ.get('LOG_STORE_BACKEND', 'file')
    if backend == 'file':
        return FileSystemLogStore()
    if backend == 's3':
        return S3LogStore()
    raise ValueError(f'Unknown LOG_STORE_BACKEND: {backend!r} (expected file|s3)')


def _store_for(uri: str) -> LogStore:
    if uri.startswith('file://'):
        return FileSystemLogStore()
    if uri.startswith('s3://'):
        return S3LogStore()
    raise ValueError(f'Unknown log URI scheme: {uri!r}')


def read(uri: str) -> bytes:
    return _store_for(uri).get(uri)


def stream(uri: str):
    return _store_for(uri).open_stream(uri)
