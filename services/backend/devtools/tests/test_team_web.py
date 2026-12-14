"""Where web search comes from (`web_tools.searcher`, `team_web`): this server's own SearXNG
first; else, on the desktop, the Varic server it is signed in to, on the team pass; else none,
with the reason. The pass names the search route only when the server has search, and every
failure through it is a sentence. No network: fake sessions.

    infra/scripts/backend_tests.sh devtools.tests.test_team_web
"""

from datetime import timedelta

import requests
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from devtools import team_link, team_pass, team_web, web_tools
from devtools.factories import workspace_for
from llm_core.web import SearchDown, searx

ROOT = 'https://varic.test'
DESKTOP = {'VARIC_HOST_TOKEN': 'h' * 40, 'BOX_RPC_TRANSPORT': 'inproc', 'VARIC_SEARXNG_URL': ''}


class _Resp:
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body

    def json(self):
        if self._body is None:
            raise ValueError('not json')
        return self._body


class _Session:
    def __init__(self, resp=None, raises=None):
        self.resp, self.raises, self.calls = resp, raises, []

    def post(self, url, **kw):
        self.calls.append((url, kw))
        if self.raises:
            raise self.raises
        return self.resp

    def close(self):
        pass


@override_settings(PUBLIC_APP_URL=ROOT)
class ThePass(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='dev')
        self.ws = workspace_for(self.user)

    @override_settings(VARIC_SEARXNG_URL='')
    def test_no_search_here_no_web_on_the_pass(self):
        self.assertEqual(team_pass.mint(self.user, self.ws)['web'], {})

    @override_settings(VARIC_SEARXNG_URL='http://searxng:8080')
    def test_the_pass_names_the_route_never_the_service(self):
        web = team_pass.mint(self.user, self.ws)['web']
        self.assertEqual(web, {'search_url': f'{ROOT}/llm/web/search'})


class WhereSearchComesFrom(TestCase):
    def link(self, web):
        team_link.push(
            {'id': 7, 'name': 'Acme'},
            {'token': 'vmp_pass', 'vendors': [], 'web': web,
             'expires_at': timezone.now() + timedelta(hours=1)},
            '',
        )  # fmt: skip
        self.addCleanup(team_link.forget)

    @override_settings(VARIC_SEARXNG_URL='http://searxng:8080', BOX_RPC_TRANSPORT='redis')
    def test_this_servers_own_search_first(self):
        search, why = web_tools.searcher()
        self.assertEqual((search.func, search.args), (searx.search, ('http://searxng:8080',)))
        self.assertEqual(why, '')

    @override_settings(VARIC_SEARXNG_URL='', BOX_RPC_TRANSPORT='redis')
    def test_a_server_with_none_says_so(self):
        self.assertEqual(web_tools.searcher(), (None, web_tools.NOT_HERE))
        text, err = web_tools.make().run('web_search', {'queries': ['q']})
        self.assertTrue(err)
        self.assertIn('not set up on this server', text)

    @override_settings(**DESKTOP)
    def test_the_desktop_searches_through_its_varic_server(self):
        self.link({'search_url': f'{ROOT}/llm/web/search'})
        search, why = web_tools.searcher()
        self.assertIsInstance(search, team_web.TeamSearch)
        self.assertEqual((search.url, search.token, search.workspace), (f'{ROOT}/llm/web/search', 'vmp_pass', 'Acme'))  # fmt: skip
        self.assertEqual(why, '')

    @override_settings(**DESKTOP)
    def test_a_desktop_not_signed_in_or_whose_server_has_none_says_so(self):
        self.assertEqual(web_tools.searcher(), (None, web_tools.NOT_SIGNED_IN))
        self.link({})
        self.assertEqual(web_tools.searcher()[0], None)

    def test_pages_are_cut_to_the_models_window(self):
        self.assertEqual(web_tools.make(window=32_000).page_chars, 16_000)
        self.assertEqual(web_tools.make().page_chars, 40_000)


class TeamSearchSays(TestCase):
    def search(self, session):
        return team_web.TeamSearch(f'{ROOT}/llm/web/search', 'vmp_pass', 'Acme', session=session)

    def test_results_come_back_as_hits_and_the_pass_is_the_bearer(self):
        session = _Session(_Resp(200, {
            'results': [{'title': 'A', 'url': 'https://a.test/', 'snippet': 's'}, {'title': 'no url'}],
            'unresponsive': ['google'],
        }))  # fmt: skip
        found = self.search(session)(['q'])
        self.assertEqual([h.url for h in found.hits], ['https://a.test/'])
        self.assertEqual(found.unresponsive, ('google',))
        url, kw = session.calls[0]
        self.assertEqual(kw['json'], {'queries': ['q']})
        self.assertEqual(kw['headers'], {'Authorization': 'Bearer vmp_pass'})

    def test_every_failure_is_a_sentence(self):
        cases = (
            (_Session(raises=requests.ConnectionError()), 'may be offline'),
            (_Session(_Resp(401, {})), 'sign in to it again'),
            (_Session(_Resp(429, {})), 'rate-limiting'),
            (_Session(_Resp(503, {})), 'not set up on Acme’s Varic server'),
            (_Session(_Resp(502, {'error': {'message': 'Web search did not answer: x.'}})), 'did not answer: x'),
            (_Session(_Resp(500)), 'HTTP 500'),
        )  # fmt: skip
        for session, words in cases:
            with self.assertRaises(SearchDown) as caught:
                self.search(session)(['q'])
            self.assertIn(words, caught.exception.reason)
