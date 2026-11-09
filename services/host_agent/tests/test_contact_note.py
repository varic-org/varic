import os
import tempfile
import time
import unittest
from unittest import mock

from host_agent import client


class _Answer:
    def __init__(self, status):
        self.status_code = status
        self.content = b'{}'
        self.text = '{}'

    def json(self):
        return {}


class _Session:
    def __init__(self, status):
        self.status = status

    def request(self, *a, **kw):
        return _Answer(self.status)


class _Cfg:
    base = 'https://varic.example/api/devtools'
    url = 'https://varic.example'
    token = 'vbh_secret_token'


class ContactNote(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.note = os.path.join(self.dir, 'last-contact')

    def call(self, status, runtime_dir):
        env = {'RUNTIME_DIRECTORY': runtime_dir} if runtime_dir is not None else {}
        with mock.patch.dict(os.environ, env, clear=False):
            if runtime_dir is None:
                os.environ.pop('RUNTIME_DIRECTORY', None)
            try:
                client.Client(_Cfg(), session=_Session(status))._call('GET', '/host/claim/')
            except client.Refused:
                pass

    def test_an_answer_is_recorded_with_its_time_and_status(self):
        before = int(time.time())
        self.call(204, self.dir)
        at, status = open(self.note).read().split()
        self.assertGreaterEqual(int(at), before)
        self.assertEqual(status, '204')

    def test_a_refusal_is_recorded_too(self):
        self.call(401, self.dir)
        self.assertEqual(open(self.note).read().split()[1], '401')

    def test_the_token_is_never_written(self):
        self.call(200, self.dir)
        self.assertNotIn('vbh_secret_token', open(self.note).read())

    def test_with_no_runtime_directory_nothing_is_written(self):
        self.call(200, None)
        self.assertEqual(os.listdir(self.dir), [])

    def test_a_directory_that_cannot_be_written_does_not_fail_the_call(self):
        self.call(200, os.path.join(self.dir, 'missing'))
        self.assertEqual(os.listdir(self.dir), [])


if __name__ == '__main__':
    unittest.main()
