"""A credentials fetch the control plane REFUSES in words (409) refuses the run with that
sentence -- it never runs on the runner's ambient credentials (which may be an operator's).
Not configured (404) or unreachable keeps the ambient fallback.

    python3 -m unittest runner.tests.test_credentials_refused -v
"""

import unittest
from unittest import mock

from runner import creds, main

SPLIT = 'This project’s AI names models on two different servers (yours and the team’s).'


class _Resp:
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body

    def json(self):
        if self._body is None:
            raise ValueError('no body')
        return self._body


class CredentialsRefused(unittest.TestCase):
    def fetch(self, resp):
        with mock.patch.object(main.requests, 'get', return_value=resp):
            return main._fetch_credentials('http://cp', {})

    def test_a_409_is_a_refusal_with_its_own_sentence(self):
        with self.assertRaises(creds.Refused) as refused:
            self.fetch(_Resp(409, {'detail': SPLIT}))
        self.assertEqual(str(refused.exception), SPLIT)
        with self.assertRaises(creds.Refused) as plain:
            self.fetch(_Resp(409))
        self.assertIn('409', str(plain.exception))

    def test_none_set_or_an_error_keeps_the_ambient_fallback(self):
        self.assertIsNone(self.fetch(_Resp(404)))
        self.assertIsNone(self.fetch(_Resp(500)))

    def test_a_runner_refused_at_start_asks_again_instead_of_crashing(self):
        from runner import session_mode

        answers = [creds.Refused(SPLIT), {'github_repo': 'o/r'}]

        def fetch(*a):
            got = answers.pop(0)
            if isinstance(got, Exception):
                raise got
            return got

        with (
            mock.patch.object(main, '_fetch_credentials', side_effect=fetch),
            mock.patch.object(session_mode.time, 'sleep') as slept,
        ):
            self.assertEqual(
                session_mode._credentials_at_start('http://cp', 'tok'), {'github_repo': 'o/r'}
            )
        slept.assert_called_once_with(session_mode.REFUSED_RETRY_S)


if __name__ == '__main__':
    unittest.main()
