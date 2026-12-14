"""SearXNG: queries merged by rank and de-duplicated, engines that did not answer named, and a
service that cannot answer is one `SearchDown` sentence. No network: httpx.MockTransport.

Run: PYTHONPATH=services python -m unittest llm_core.web.tests.test_searx -v
"""

import unittest

import httpx

from llm_core.web import searx

_A = {
    'results': [
        {'title': 'Alpha', 'url': 'https://Example.com/a/?utm_source=x#top', 'content': 'a1'},
        {'title': 'Beta', 'url': 'https://example.com/b', 'content': 'b1'},
    ],
    'unresponsive_engines': [['google', 'timeout']],
}
_B = {
    'results': [
        {'title': 'Alpha again', 'url': 'https://example.com/a', 'content': 'dup'},
        {'title': 'Gamma', 'url': 'https://example.org/g', 'content': 'x' * 900},
        {'title': 'Not web', 'url': 'javascript:alert(1)', 'content': ''},
        {'title': 'No host', 'url': 'http:///go/v1/AUtnq', 'content': 'an engine redirect'},
    ],
    'unresponsive_engines': [['google', 'timeout'], ['brave', 'too many requests']],
}


def _transport(handler):
    seen = []

    def wrap(request):
        seen.append(request)
        return handler(request)

    return httpx.MockTransport(wrap), seen


class Search(unittest.TestCase):
    def test_lists_are_merged_by_rank_and_deduplicated(self):
        transport, seen = _transport(
            lambda r: httpx.Response(200, json=_A if r.url.params['q'] == 'one' else _B)
        )
        found = searx.search('http://searxng:8080/', ['one', 'two'], transport=transport)
        self.assertEqual([h.title for h in found.hits], ['Alpha', 'Beta', 'Gamma'])
        self.assertEqual(found.unresponsive, ('google', 'brave'))
        self.assertTrue(found.hits[2].snippet.endswith('…'))
        self.assertLessEqual(len(found.hits[2].snippet), searx.SNIPPET_CHARS + 1)
        self.assertEqual(str(seen[0].url.copy_with(query=None)), 'http://searxng:8080/search')
        self.assertEqual(seen[0].url.params['format'], 'json')
        self.assertEqual(seen[0].url.params['safesearch'], '1')

    def test_most_caps_the_merged_list(self):
        many = {'results': [{'title': str(i), 'url': f'https://e.com/{i}'} for i in range(30)]}
        transport, _ = _transport(lambda r: httpx.Response(200, json=many))
        self.assertEqual(
            len(searx.search('http://s', ['q'], transport=transport, per_query=30).hits), 20
        )

    def test_json_turned_off_is_named(self):
        transport, _ = _transport(lambda r: httpx.Response(403, text='<html>Forbidden</html>'))
        with self.assertRaises(searx.SearchDown) as caught:
            searx.search('http://s', ['q'], transport=transport)
        self.assertIn('JSON output is off', caught.exception.reason)

    def test_a_timeout_is_search_down(self):
        def boom(request):
            raise httpx.ReadTimeout('slow', request=request)

        transport, _ = _transport(boom)
        with self.assertRaises(searx.SearchDown) as caught:
            searx.search('http://s', ['q'], transport=transport)
        self.assertIn('did not answer in time', caught.exception.reason)

    def test_a_later_failure_keeps_what_the_first_query_found(self):
        def handler(request):
            if request.url.params['q'] == 'one':
                return httpx.Response(200, json=_A)
            return httpx.Response(500)

        transport, _ = _transport(handler)
        found = searx.search('http://s', ['one', 'two'], transport=transport)
        self.assertEqual(len(found.hits), 2)

    def test_canonical(self):
        self.assertEqual(
            searx.canonical('https://Example.COM/a/?utm_medium=m&id=3#x'),
            'https://example.com/a?id=3',
        )


if __name__ == '__main__':
    unittest.main()
