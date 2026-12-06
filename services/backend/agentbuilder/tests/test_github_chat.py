"""The connected GitHub account as a read-only chat source (`integrations/github_chat.py`):
each tool is exactly one GET on GitHub's API, nothing the model sends can name another
request, answers are capped, a refusal is a sentence and the token appears nowhere.

Hermetic: a fake session stands in for `requests`, so nothing leaves this process.

    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh agentbuilder.tests.test_github_chat
"""

import base64
from unittest import mock

from django.test import SimpleTestCase

from agentbuilder.integrations import github_chat as gc
from agentbuilder.integrations.github import GITHUB_API, GitHubClient
from llm_core import sources as sources_mod
from llm_core.sources import catalog
from llm_core.sources.mcp_sdk import SourceDown

TOKEN = 'ghp_SECRETSECRETSECRET'


class Resp:
    def __init__(self, status=200, body=None, headers=None, text=''):
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self.text = text

    def json(self):
        if self._body is None:
            raise ValueError('no json')
        return self._body


class Session:
    """Replays queued responses and records every request; it has no `post` at all."""

    def __init__(self, *responses):
        self.queue = list(responses)
        self.calls = []
        self.closed = False

    def get(self, url, headers=None, params=None, timeout=None):
        self.calls.append({'url': url, 'headers': headers, 'params': params or {}})
        return self.queue.pop(0) if self.queue else Resp(200, [])

    def close(self):
        self.closed = True


def reads(*responses):
    session = Session(*responses)
    return gc.GithubReads(GitHubClient(TOKEN, session=session)), session


def file_body(text=None, raw=None, size=None, path='src/app.py'):
    data = raw if raw is not None else text.encode()
    return {
        'type': 'file',
        'path': path,
        'size': len(data) if size is None else size,
        'encoding': 'base64',
        'content': base64.b64encode(data).decode(),
    }


class EachToolIsOneFixedGet(SimpleTestCase):
    def ask(self, tool, args, *responses):
        session_reads, session = reads(*responses)
        text, is_error = session_reads.call(tool, args, 30)
        return text, is_error, session.calls

    def one(self, tool, args, url, params):
        _text, _err, calls = self.ask(tool, args)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]['url'], f'{GITHUB_API}{url}')
        self.assertEqual(calls[0]['params'], params)

    def test_the_request_of_every_read(self):
        per = {'per_page': gc.REPOS_PER_PAGE, 'page': 2, 'sort': 'pushed'}
        self.one('list_repositories', {'page': 2}, '/user/repos', per)
        self.one('list_directory', {'repo': 'o/r'}, '/repos/o/r/contents', {})
        self.one(
            'list_directory',
            {'repo': 'o/r', 'path': 'src/a b', 'ref': 'feat/x'},
            '/repos/o/r/contents/src/a%20b',
            {'ref': 'feat/x'},
        )
        self.one('read_file', {'repo': 'o/r', 'path': 'a/b.py'}, '/repos/o/r/contents/a/b.py', {})
        self.one('read_readme', {'repo': 'o/r'}, '/repos/o/r/readme', {})
        self.one(
            'search_code',
            {'repo': 'o/r', 'query': 'def  main'},
            '/search/code',
            {'q': 'def main repo:o/r', 'per_page': gc.SEARCH_CAP},
        )
        self.one(
            'list_commits',
            {'repo': 'o/r', 'ref': 'main', 'path': 'src'},
            '/repos/o/r/commits',
            {'per_page': gc.COMMITS_CAP, 'sha': 'main', 'path': 'src'},
        )
        self.one(
            'list_pull_requests',
            {'repo': 'o/r'},
            '/repos/o/r/pulls',
            {'state': 'open', 'per_page': gc.LIST_CAP},
        )
        self.one(
            'list_issues', {'repo': 'o/r'}, '/repos/o/r/issues', {'state': 'open', 'per_page': 100}
        )

    def test_the_tools_offered_are_exactly_the_reads(self):
        self.assertEqual({t['name'] for t in gc.TOOLS}, set(gc._READS))
        self.assertFalse(hasattr(gc.GithubReads, 'post'))

    def test_a_name_that_is_not_a_repository_path_or_ref_makes_no_request(self):
        bad = [
            ('read_file', {'repo': 'o/r/../../user', 'path': 'a'}),
            ('read_file', {'repo': 'https://evil.test/o/r', 'path': 'a'}),
            ('read_file', {'repo': 'o/r?x=1', 'path': 'a'}),
            ('read_file', {'repo': 'o/..', 'path': 'a'}),
            ('read_file', {'repo': 'o', 'path': 'a'}),
            ('read_file', {'repo': 'o/r', 'path': '../../../user'}),
            ('read_file', {'repo': 'o/r', 'path': '/etc/passwd'}),
            ('read_file', {'repo': 'o/r', 'path': 'https://evil.test/x'}),
            ('read_file', {'repo': 'o/r', 'path': 'a//b'}),
            ('read_file', {'repo': 'o/r', 'path': 'a\\b'}),
            ('read_file', {'repo': 'o/r', 'path': ''}),
            ('read_file', {'repo': 'o/r', 'path': 'a', 'ref': 'main&per_page=1'}),
            ('read_file', {'repo': 'o/r', 'path': 'a', 'ref': 'a..b'}),
            ('list_commits', {'repo': 'o/r', 'ref': '?x'}),
            ('search_code', {'repo': 'o/r', 'query': 'key repo:other/private'}),
            ('search_code', {'repo': 'o/r', 'query': 'x org:acme'}),
            ('search_code', {'repo': 'o/r', 'query': ''}),
        ]
        for tool, args in bad:
            with self.subTest(tool=tool, args=args):
                text, is_error, calls = self.ask(tool, args)
                self.assertTrue(is_error)
                self.assertEqual(calls, [], text)

    def test_a_segment_cannot_add_a_query_or_leave_the_host(self):
        _t, _e, calls = self.ask('read_file', {'repo': 'o/r', 'path': 'a?ref=x#y/%2e%2e'})
        self.assertEqual(
            calls[0]['url'], f'{GITHUB_API}/repos/o/r/contents/a%3Fref%3Dx%23y/%252e%252e'
        )

    def test_the_page_is_clamped(self):
        _t, _e, calls = self.ask('list_repositories', {'page': 999})
        self.assertEqual(calls[0]['params']['page'], gc.MAX_PAGE)

    def test_a_page_too_large_to_count_is_the_first(self):
        _t, _e, calls = self.ask('list_repositories', {'page': float('inf')})
        self.assertEqual(calls[0]['params']['page'], 1)


class AnswersAreCompactAndCapped(SimpleTestCase):
    def test_repositories_name_branch_visibility_and_description(self):
        rows = [
            {
                'full_name': 'o/api',
                'default_branch': 'main',
                'private': True,
                'description': 'The API',
            },
            {
                'full_name': 'o/site',
                'default_branch': 'trunk',
                'private': False,
                'description': None,
            },
        ]
        text, is_error = reads(Resp(200, rows))[0].call('list_repositories', {}, 30)
        self.assertFalse(is_error)
        self.assertIn('o/api — default branch main, private — The API', text)
        self.assertIn('o/site — default branch trunk, public', text)

    def test_a_full_page_says_there_is_another(self):
        rows = [
            {'full_name': f'o/r{i}', 'default_branch': 'main', 'private': False}
            for i in range(gc.REPOS_PER_PAGE)
        ]
        text, _ = reads(Resp(200, rows))[0].call('list_repositories', {}, 30)
        self.assertIn('more on page 2', text)

    def test_a_directory_shows_at_most_the_cap_and_says_so(self):
        rows = [{'name': f'f{i}', 'type': 'file', 'size': 1} for i in range(gc.DIR_CAP + 5)]
        text, _ = reads(Resp(200, rows))[0].call('list_directory', {'repo': 'o/r'}, 30)
        self.assertIn(f'{gc.DIR_CAP + 5} entries, showing the first {gc.DIR_CAP}', text)
        self.assertNotIn(f'f{gc.DIR_CAP}', text.splitlines()[-1])

    def test_a_text_file_is_returned(self):
        text, is_error = reads(Resp(200, file_body('print(1)\n')))[0].call(
            'read_file', {'repo': 'o/r', 'path': 'src/app.py'}, 30
        )
        self.assertFalse(is_error)
        self.assertIn('print(1)', text)

    def test_a_long_file_is_cut_and_says_so(self):
        body = file_body('x' * (gc.FILE_CHARS + 50))
        text, _ = reads(Resp(200, body))[0].call('read_file', {'repo': 'o/r', 'path': 'a'}, 30)
        self.assertIn(f'the first {gc.FILE_CHARS} of {gc.FILE_CHARS + 50} characters', text)
        self.assertLess(len(text), gc.FILE_CHARS + 200)

    def test_a_file_over_the_size_limit_is_not_read(self):
        body = {**file_body('x'), 'size': gc.MAX_FILE_BYTES + 1}
        text, _ = reads(Resp(200, body))[0].call('read_file', {'repo': 'o/r', 'path': 'a'}, 30)
        self.assertIn('too large to read here', text)

    def test_a_binary_file_is_named_not_shown(self):
        body = file_body(raw=b'\x89PNG\x00\x01\xff', path='logo.png')
        text, _ = reads(Resp(200, body))[0].call(
            'read_file', {'repo': 'o/r', 'path': 'logo.png'}, 30
        )
        self.assertEqual(text, 'logo.png is a binary file (7 bytes), not text, so it is not shown.')

    def test_a_folder_read_as_a_file_points_at_the_listing(self):
        text, _ = reads(Resp(200, [{'name': 'a'}]))[0].call(
            'read_file', {'repo': 'o/r', 'path': 'src'}, 30
        )
        self.assertIn('list_directory', text)

    def test_search_shows_paths_and_an_excerpt_and_caps_them(self):
        items = [
            {'path': f'src/f{i}.py', 'text_matches': [{'fragment': 'def main():\n    pass'}]}
            for i in range(gc.SEARCH_CAP + 3)
        ]
        text, _ = reads(Resp(200, {'total_count': 91, 'items': items}))[0].call(
            'search_code', {'repo': 'o/r', 'query': 'main'}, 30
        )
        self.assertIn(f'{gc.SEARCH_CAP} of 91 matching files', text)
        self.assertIn('src/f0.py — def main(): pass', text)
        self.assertEqual(len(text.splitlines()), gc.SEARCH_CAP + 1)

    def test_an_empty_search_says_what_code_search_does_not_cover(self):
        text, _ = reads(Resp(200, {'total_count': 0, 'items': []}))[0].call(
            'search_code', {'repo': 'o/r', 'query': 'main'}, 30
        )
        self.assertIn('only repositories it has indexed', text)

    def test_a_search_github_cannot_run_is_a_sentence(self):
        text, is_error = reads(Resp(422, {'message': 'Validation Failed'}))[0].call(
            'search_code', {'repo': 'o/r', 'query': 'main'}, 30
        )
        self.assertTrue(is_error)
        self.assertIn('GitHub could not search o/r: Validation Failed', text)

    def test_commits_pull_requests_and_issues_are_one_line_each(self):
        commit = {
            'sha': 'abcdef1234',
            'commit': {
                'message': 'Fix login\n\nlong body',
                'author': {'name': 'Ada', 'date': '2026-12-01T10:00:00Z'},
            },
        }
        text, _ = reads(Resp(200, [commit]))[0].call('list_commits', {'repo': 'o/r'}, 30)
        self.assertIn('abcdef1 2026-12-01 Ada — Fix login', text)
        self.assertNotIn('long body', text)
        pr = {'number': 7, 'title': 'Add x', 'user': {'login': 'ada'}, 'updated_at': '2026-12-02T0'}
        text, _ = reads(Resp(200, [pr]))[0].call('list_pull_requests', {'repo': 'o/r'}, 30)
        self.assertIn('#7 Add x — by ada, updated 2026-12-02', text)
        text, _ = reads(Resp(200, [{**pr, 'pull_request': {}}, {**pr, 'number': 9}]))[0].call(
            'list_issues', {'repo': 'o/r'}, 30
        )
        self.assertIn('#9', text)
        self.assertNotIn('#7', text)


class AFullPageOfIssuesIsNotTheWholeAnswer(SimpleTestCase):
    PR = {'number': 1, 'title': 'Bump', 'user': {'login': 'bot'}, 'updated_at': '2026-12-02T0',
          'pull_request': {}}  # fmt: skip
    ISSUE = {'number': 9, 'title': 'Crash', 'user': {'login': 'ada'}, 'updated_at': '2026-12-02T0'}

    def ask(self, rows):
        return reads(Resp(200, rows))[0].call('list_issues', {'repo': 'o/r'}, 30)[0]

    def test_a_page_of_only_pull_requests_does_not_say_there_are_no_issues(self):
        text = self.ask([self.PR] * gc.ISSUES_PAGE)
        self.assertNotIn('has no open issues', text)
        self.assertIn('are all pull requests', text)

    def test_the_issues_left_on_a_full_page_say_there_are_more(self):
        text = self.ask([self.PR] * (gc.ISSUES_PAGE - 10) + [self.ISSUE] * 10)
        self.assertIn('10 open issues in o/r (there are more):', text)

    def test_a_short_page_is_the_whole_answer(self):
        self.assertEqual(self.ask([self.PR] * 3), 'o/r has no open issues.')
        self.assertIn('1 open issues in o/r:', self.ask([self.PR, self.ISSUE]))


class TellingTwo404sApartStaysInsideTheOneWait(SimpleTestCase):
    def ask(self, took):
        waits = []

        class Timed(Session):
            def get(self, url, headers=None, params=None, timeout=None):
                waits.append(timeout)
                return super().get(url, headers, params)

        ticks = iter([100, 100 + took])
        clock = mock.patch.object(gc.time, 'monotonic', lambda: next(ticks, 100 + took))
        session = Timed(Resp(404, {'message': 'Not Found'}), Resp(200, {}))
        with clock:
            text, _ = gc.GithubReads(GitHubClient(TOKEN, session=session)).call(
                'read_file', {'repo': 'o/r', 'path': 'nope.py'}, 30
            )
        return text, waits

    def test_the_second_request_gets_only_what_is_left_of_the_wait(self):
        text, waits = self.ask(took=12)
        self.assertIn('o/r is readable', text)
        self.assertEqual(waits, [gc.CALL_SECONDS, gc.CALL_SECONDS - 12])

    def test_with_none_left_it_is_not_asked_and_the_answer_is_the_plain_404(self):
        text, waits = self.ask(took=gc.CALL_SECONDS)
        self.assertEqual(waits, [gc.CALL_SECONDS])
        self.assertIn('GitHub cannot see o/r (404)', text)


class ARefusalIsASentence(SimpleTestCase):
    def test_a_rejected_account_drops_the_source_with_the_remedy(self):
        with self.assertRaises(SourceDown) as raised:
            reads(Resp(401, {'message': 'Bad credentials'}))[0].call('list_repositories', {}, 30)
        self.assertIn('reconnect GitHub on the Integrations page', str(raised.exception))

    def test_an_account_that_may_not_list_repositories_drops_the_source(self):
        with self.assertRaises(SourceDown) as raised:
            reads(Resp(403, {'message': 'Resource not accessible'}))[0].call(
                'list_repositories', {}, 30
            )
        self.assertIn('repository access', str(raised.exception))

    def test_a_repository_it_may_not_read_is_a_sentence_and_the_source_lives(self):
        text, is_error = reads(Resp(403, {'message': 'SSO required'}))[0].call(
            'read_readme', {'repo': 'o/r'}, 30
        )
        self.assertTrue(is_error)
        self.assertIn('GitHub refused access to o/r (403)', text)

    def test_a_rate_limit_says_when_it_lifts(self):
        for resp in (
            Resp(403, {'message': 'API rate limit exceeded'}, {'X-RateLimit-Remaining': '0'}),
            Resp(429, {'message': 'slow down'}, {'Retry-After': '120'}),
            Resp(403, {'message': 'secondary'}, text='You have exceeded a secondary rate limit'),
        ):
            text, is_error = reads(resp)[0].call('search_code', {'repo': 'o/r', 'query': 'x'}, 30)
            self.assertTrue(is_error)
            self.assertIn('rate-limiting', text)
        self.assertIn('about 2 min', text := reads(Resp(429, {}, {'Retry-After': '120'}))[0].call(
            'list_issues', {'repo': 'o/r'}, 30)[0], text)  # fmt: skip

    def test_a_missing_path_in_a_visible_repository_says_it_is_the_path(self):
        text, _ = reads(Resp(404, {'message': 'Not Found'}), Resp(200, {}))[0].call(
            'read_file', {'repo': 'o/r', 'path': 'nope.py'}, 30
        )
        self.assertIn("o/r is readable, but it has no 'nope.py'", text)

    def test_a_repository_it_cannot_see_says_so(self):
        text, _ = reads(Resp(404, {'message': 'Not Found'}), Resp(404, {}))[0].call(
            'read_file', {'repo': 'o/r', 'path': 'a.py'}, 30
        )
        self.assertIn('GitHub cannot see o/r (404)', text)

    def test_a_network_failure_names_no_address(self):
        import requests

        class Down(Session):
            def get(self, *a, **k):
                raise requests.ConnectionError(f'https://api.github.com/?token={TOKEN}')

        text, is_error = gc.GithubReads(GitHubClient(TOKEN, session=Down())).call(
            'list_repositories', {}, 30
        )
        self.assertEqual(text, 'GitHub did not answer (ConnectionError). Try once more.')
        self.assertTrue(is_error)


class BehindTheCatalog(SimpleTestCase):
    """The same three meta-tools every source sits behind, on the real `SourcesRuntime`."""

    def runtime(self, *responses):
        self.events = []
        self.session = Session(*responses)
        server = gc.server(GitHubClient(TOKEN, session=self.session), 'GitHub')
        runtime = sources_mod.build(
            [], sources_mod.caps({}), self.events.append, read_only=True, builtin=[server]
        )
        self.addCleanup(runtime.close)
        return runtime

    def test_it_is_listed_described_and_called_through_the_catalog(self):
        repos = [{'full_name': 'o/api', 'default_branch': 'main', 'private': True}]
        runtime = self.runtime(Resp(200, repos), Resp(200, file_body('hello')))
        self.assertEqual([t['name'] for t in catalog.catalog_tools(runtime)], list(catalog.NAMES))
        listed, _ = catalog.run(runtime, 'sources', {})
        self.assertIn('GitHub — the connected GitHub account, read-only', listed)
        tools, _ = catalog.run(runtime, 'source_tools', {'source': 'GitHub'})
        for name in gc._READS:
            self.assertIn(name, tools)
        self.assertIn('read_file(repo: string, path: string)', tools)
        got, is_error = catalog.run(
            runtime, 'source_call', {'source': 'GitHub', 'tool': 'list_repositories', 'args': {}}
        )
        self.assertFalse(is_error)
        self.assertIn('o/api', got)
        args = {'repo': 'o/api', 'path': 'README.md'}
        got, _ = catalog.run(
            runtime, 'source_call', {'source': 'GitHub', 'tool': 'read_file', 'args': args}
        )
        self.assertIn('hello', got)
        self.assertEqual(
            [(c['source'], c['tool']) for c in runtime.call_log()],
            [('GitHub', 'list_repositories'), ('GitHub', 'read_file')],
        )

    def test_a_rejected_account_leaves_the_turn_and_is_reported_with_the_remedy(self):
        runtime = self.runtime(Resp(401, {'message': 'Bad credentials'}))
        text, is_error = catalog.run(
            runtime, 'source_call', {'source': 'GitHub', 'tool': 'list_repositories', 'args': {}}
        )
        self.assertTrue(is_error)
        self.assertEqual(runtime.names(), [])
        self.assertEqual(
            runtime.unreached(),
            [
                {
                    'name': 'GitHub',
                    'reason': 'refused the connected account (401): '
                    'reconnect GitHub on the Integrations page',
                }
            ],
        )
        self.assertTrue(self.session.closed)

    def test_the_token_is_in_no_answer_event_or_log(self):
        runtime = self.runtime(
            Resp(200, [{'full_name': 'o/api', 'default_branch': 'main', 'private': True}]),
            Resp(404, {'message': 'Not Found'}),
            Resp(404, {}),
            Resp(500, {'message': 'boom'}),
        )
        said = []
        for tool, args in (
            ('list_repositories', {}),
            ('read_file', {'repo': 'o/r', 'path': 'a'}),
            ('list_issues', {'repo': 'o/r'}),
        ):
            said.append(
                catalog.run(
                    runtime, 'source_call', {'source': 'GitHub', 'tool': tool, 'args': args}
                )[0]
            )
        everything = repr([said, self.events, runtime.call_log(), runtime.unreached()])
        self.assertNotIn(TOKEN, everything)
        self.assertNotIn('Bearer', everything)
        # ... while every request carried it, in the header and nowhere else.
        for call in self.session.calls:
            self.assertEqual(call['headers']['Authorization'], f'Bearer {TOKEN}')
            self.assertNotIn(TOKEN, call['url'] + repr(call['params']))
