"""A member's desktop searches the web through the Varic server (`boxlink/web_search`): the team
pass opens it as it opens the model proxy, the body is 1–3 short queries and nothing else, and
a server with no search says so. SearXNG is `searx.search`, patched; nothing leaves this process.

    infra/scripts/backend_tests.sh devtools.tests.test_team_web_route
"""

import json
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone

from devtools import llm_tokens
from devtools.factories import mkproject
from devtools.models import HostWork, JobLlmToken, WorkspaceMembership
from llm_core.web import Found, Hit, SearchDown

from .test_llm_proxy_member import MemberPassTestCase

SEARCH = '/llm/web/search'
URL = 'http://searxng:8080'


@override_settings(VARIC_SEARXNG_URL=URL)
class TheSearchRoute(MemberPassTestCase):
    def setUp(self):
        super().setUp()
        self.asked = []

        def search(base, queries):
            self.asked.append((base, queries))
            return Found((Hit('A', 'https://a.test/', 'snip'),), ('google',))

        patcher = patch('llm_core.web.searx.search', side_effect=search)
        patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, body=None, token=None, raw=None):
        return self.http.post(
            SEARCH,
            headers={'authorization': f'Bearer {token or self.token}'},
            content=raw if raw is not None else json.dumps(body or {'queries': ['varic']}),
        )

    def words(self, got):
        return got.json()['error']['message']

    def test_a_pass_gets_the_results(self):
        got = self.post({'queries': ['varic', 'varic docs']})
        self.assertEqual(got.status_code, 200, got.content)
        self.assertEqual(
            got.json(),
            {'results': [{'title': 'A', 'url': 'https://a.test/', 'snippet': 'snip'}],
             'unresponsive': ['google']},
        )  # fmt: skip
        self.assertEqual(self.asked, [(URL, ['varic', 'varic docs'])])
        self.assertEqual(got.headers['cache-control'], 'no-store')

    def test_only_one_to_three_short_queries(self):
        for body in ({'queries': []}, {'queries': ['a'] * 4}, {'queries': ['x' * 301]},
                     {'queries': 'one'}, {'queries': [3]}, {'url': 'http://10.0.0.1/'}):  # fmt: skip
            self.assertEqual(self.post(body).status_code, 400, body)
        for raw in (b'not json', b'[]', b'x' * 5000):
            self.assertEqual(self.post(raw=raw).status_code, 400)
        self.assertEqual(self.asked, [])

    def test_the_pass_is_checked(self):
        self.assertEqual(self.post(token='vmp_' + 'x' * 43).status_code, 401)
        self.assertEqual(self.http.post(SEARCH, content=b'{"queries": ["q"]}').status_code, 401)
        WorkspaceMembership.objects.filter(user=self.user).update(
            status=WorkspaceMembership.Status.SUSPENDED
        )
        got = self.post()
        self.assertEqual(got.status_code, 401)
        self.assertEqual(self.words(got), 'You are no longer in this workspace.')
        JobLlmToken.objects.update(revoked_at=timezone.now())
        self.assertEqual(self.post().status_code, 401)
        self.assertEqual(self.asked, [])

    def test_a_job_token_does_not_open_it(self):
        project = mkproject(name='P', owner=self.user)
        work = HostWork.objects.create(
            project=project, workspace=self.ws, kind=HostWork.Kind.TICKETS
        )
        self.assertEqual(self.post(token=llm_tokens.mint(work, ['anthropic'])).status_code, 403)
        self.assertEqual(self.asked, [])

    def test_the_members_bucket(self):
        self.post()
        self.assertEqual(self.buckets, [f'llmproxy:bucket:m{self.user.id}:w{self.ws.id}'])
        self.redis.wait_ms = 3000
        got = self.post()
        self.assertEqual(got.status_code, 429)
        self.assertEqual(got.headers['retry-after'], '3')
        self.assertEqual(len(self.asked), 1)

    @override_settings(VARIC_SEARXNG_URL='')
    def test_a_server_with_no_search_says_so(self):
        got = self.post()
        self.assertEqual(got.status_code, 503)
        self.assertEqual(self.words(got), 'Web search is not set up on this Varic server.')

    def test_search_down_is_502_with_its_reason(self):
        with patch('llm_core.web.searx.search', side_effect=SearchDown('it timed out')):
            got = self.post()
        self.assertEqual(got.status_code, 502)
        self.assertEqual(self.words(got), 'Web search did not answer: it timed out.')
