"""DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_github"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from unittest import mock

from devtools.tests.test_cloud_agents import AgentCase, _bearer


class GithubToolTests(AgentCase):
    def test_a_turn_reads_its_repository_through_varic(self):
        self.turn()
        work = self.claim()
        with mock.patch('devtools.agents_github.token', return_value='ghp-secret'):
            spec = self.client.get(
                f'/api/devtools/host/work/{work}/agent/', **_bearer(self.box)
            ).json()
            self.assertEqual(spec['varic_tools'], ['github', 'jobs', 'chats', 'memory'])
            url = f'/api/devtools/host/work/{work}/agent/tools/'
            answer = mock.Mock(
                status_code=200, reason='OK', headers={}, json=lambda: [{'number': 7}]
            )
            with mock.patch('requests.request', return_value=answer) as call:
                got = self.post(url, {'tool': 'mcp__varic__github', 'input': {'path': '/pulls?state=open'}},
                                **_bearer(self.box)).json()  # fmt: skip
            escapes = [self.post(url, {'tool': 'github', 'input': {'path': p}}, **_bearer(self.box))
                       for p in ('/../../orgs/x', '/%2e%2e/%2e%2e/user/repos', '/.%2e/x', '/%252e%252e/x')]  # fmt: skip
        self.assertIn('"number":7', got['text'])
        method, where = call.call_args.args
        self.assertEqual(
            (method, where), ('GET', 'https://api.github.com/repos/o/r/pulls?state=open')
        )
        self.assertEqual(call.call_args.kwargs['headers']['Authorization'], 'Bearer ghp-secret')
        for escape in escapes:
            self.assertIn('relative to the repository', escape.json()['error'])
        self.assertEqual(call.call_count, 1)
        self.assertNotIn('ghp-secret', str(spec))

    def test_a_list_answer_is_slim_enough_to_hold_many_items(self):
        from devtools.agents_github import _slim

        pr = {'number': 7, 'title': 'Fix', 'url': 'https://api.github.com/x', 'diff_url': 'x',
              'html_url': 'https://github.com/o/r/pull/7', 'body': 'b' * 5000, 'node_id': 'n',
              'user': {'login': 'ana', 'id': 1, 'type': 'User', 'avatar_url': 'a'},
              'head': {'ref': 'feat', 'repo': {'full_name': 'o/r', 'owner': {}}}, 'labels': []}  # fmt: skip
        self.assertEqual(_slim([pr]), [{'number': 7, 'title': 'Fix', 'html_url': 'https://github.com/o/r/pull/7',
                                        'body': 'b' * 300 + '…', 'user': 'ana', 'head': {'ref': 'feat', 'repo': 'o/r'}}])  # fmt: skip
        self.assertEqual(len(_slim(pr)['body']), 5000)

    def test_a_list_with_more_pages_says_where_the_rest_is(self):
        from devtools.agents_github import _more

        base = 'https://api.github.com/repos/o/r/pulls/7/reviews?per_page=30'
        paged = mock.Mock(
            links={'next': {'url': f'{base}&page=2'}, 'last': {'url': f'{base}&page=3'}}
        )
        self.assertIn('add page=2; the last page is 3', _more(paged))
        self.assertIn('newest are on the last page', _more(paged))
        self.assertEqual(_more(mock.Mock(links={})), '')
