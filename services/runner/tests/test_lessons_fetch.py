"""`_fetch_lessons` — recall is FAIL-SOFT, and it asks for exactly what it needs.

Split out of `test_lessons.py` (667 lines, over the ceiling). Invariant 1's recall half:
a RequestException, a non-200, malformed JSON or missing keys all return `('', [])` and
NEVER raise into the run loop — plus the query params (agent, kind, tags, paths,
count_hit) the runner actually sends. The distillation half is
`test_lessons_distill.py`.

Run:
    cd services && python3 -m unittest runner.tests.test_lessons_fetch
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner.lessons_harness import BASE, HEADERS
from runner.main import (
    _fetch_lessons,
)


# ───────────────────────────── _fetch_lessons fail-soft ──────────────────────
class TestFetchLessonsFailSoft(unittest.TestCase):
    @mock.patch('runner.main.requests.get')
    def test_request_exception_returns_empty(self, m_get):
        import requests

        m_get.side_effect = requests.RequestException('boom')
        self.assertEqual(_fetch_lessons(BASE, HEADERS, agent='bughunter'), ('', []))

    @mock.patch('runner.main.requests.get')
    def test_timeout_returns_empty(self, m_get):
        import requests

        m_get.side_effect = requests.Timeout('slow')
        self.assertEqual(_fetch_lessons(BASE, HEADERS), ('', []))

    @mock.patch('runner.main.requests.get')
    def test_http_500_returns_empty(self, m_get):
        m_get.return_value = mock.MagicMock(status_code=500)
        self.assertEqual(_fetch_lessons(BASE, HEADERS), ('', []))

    @mock.patch('runner.main.requests.get')
    def test_http_401_returns_empty(self, m_get):
        m_get.return_value = mock.MagicMock(status_code=401)
        self.assertEqual(_fetch_lessons(BASE, HEADERS), ('', []))

    @mock.patch('runner.main.requests.get')
    def test_invalid_json_returns_empty(self, m_get):
        resp = mock.MagicMock(status_code=200)
        resp.json.side_effect = ValueError('not json')
        m_get.return_value = resp
        self.assertEqual(_fetch_lessons(BASE, HEADERS), ('', []))

    @mock.patch('runner.main.requests.get')
    def test_missing_keys_returns_empty_strings(self, m_get):
        resp = mock.MagicMock(status_code=200)
        resp.json.return_value = {}  # no 'rendered'/'ids'
        m_get.return_value = resp
        self.assertEqual(_fetch_lessons(BASE, HEADERS), ('', []))

    @mock.patch('runner.main.requests.get')
    def test_null_values_coerced(self, m_get):
        # API could return rendered:null / ids:null — `or` guards must coerce to ('', []).
        resp = mock.MagicMock(status_code=200)
        resp.json.return_value = {'rendered': None, 'ids': None}
        m_get.return_value = resp
        self.assertEqual(_fetch_lessons(BASE, HEADERS), ('', []))

    @mock.patch('runner.main.requests.get')
    def test_happy_path_returns_rendered_and_ids(self, m_get):
        resp = mock.MagicMock(status_code=200)
        resp.json.return_value = {'rendered': '- [avoid] x', 'ids': [1, 2, 3]}
        m_get.return_value = resp
        rendered, ids = _fetch_lessons(BASE, HEADERS, agent='bughunter', kind='avoid')
        self.assertEqual(rendered, '- [avoid] x')
        self.assertEqual(ids, [1, 2, 3])

    @mock.patch('runner.main.requests.get')
    def test_agent_and_kind_passed_as_params(self, m_get):
        # Slice 2: _fetch_lessons now also threads tags/paths relevance hints. With none
        # supplied they default to '' but the keys are still sent.
        resp = mock.MagicMock(status_code=200)
        resp.json.return_value = {'rendered': '', 'ids': []}
        m_get.return_value = resp
        _fetch_lessons(BASE, HEADERS, agent='codezilla', kind='fact')
        _, kwargs = m_get.call_args
        self.assertEqual(
            kwargs['params'],
            {'agent': 'codezilla', 'kind': 'fact', 'tags': '', 'paths': '', 'count_hit': '1'},
        )
        # 15s timeout guards against a hung control plane wedging the run.
        self.assertEqual(kwargs['timeout'], 15)

    @mock.patch('runner.main.requests.get')
    def test_tags_and_paths_passed_as_params(self, m_get):
        # Slice 2: explicit relevance hints reach the query string verbatim (the backend
        # splits them comma-separated for dumb relevance ranking).
        resp = mock.MagicMock(status_code=200)
        resp.json.return_value = {'rendered': '', 'ids': []}
        m_get.return_value = resp
        _fetch_lessons(
            BASE,
            HEADERS,
            agent='bughunter',
            kind='avoid',
            tags='bughunter,queue,races',
            paths='services/runner/main.py',
        )
        _, kwargs = m_get.call_args
        self.assertEqual(
            kwargs['params'],
            {
                'agent': 'bughunter',
                'kind': 'avoid',
                'tags': 'bughunter,queue,races',
                'paths': 'services/runner/main.py',
                'count_hit': '1',
            },
        )

    @mock.patch('runner.main.requests.get')
    def test_secondary_recall_asks_not_to_be_counted(self, m_get):
        """A ticket recalls twice — implementer, then reviewers narrowed to kind='avoid'.
        The second call's ids are discarded, so it must not bump hit_count either, or
        avoid-kind lessons carry twice the denominator of prefer/fact and
        `usefulness = helped/hit` stops being comparable across kinds."""
        resp = mock.MagicMock(status_code=200)
        resp.json.return_value = {'rendered': '', 'ids': []}
        m_get.return_value = resp
        _fetch_lessons(BASE, HEADERS, agent='bughunter', kind='avoid', count_hit=False)
        _, kwargs = m_get.call_args
        self.assertEqual(kwargs['params']['count_hit'], '0')

    @mock.patch('runner.main.requests.get')
    def test_failsoft_still_holds_with_tags_paths(self, m_get):
        # The new hint params must not weaken fail-soft: a RequestException still → ('', []).
        import requests

        m_get.side_effect = requests.RequestException('boom')
        self.assertEqual(
            _fetch_lessons(BASE, HEADERS, agent='b', tags='x,y', paths='a/b.py'),
            ('', []),
        )


if __name__ == '__main__':
    unittest.main()
