"""On the desktop, AI Chat reads the repositories the TEAM connected on its Varic server:
with no GitHub of this computer's own, the workspace chat and a local project's chat are
offered the team's, read through that server on the team pass. This computer's own wins;
unticked it is not asked; an unusable one is named with the remedy; a server that is
offline, or refuses the pass, is a sentence under the answer and never a failed turn.

The Varic server is a fake `requests` session; no model and no network is called.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_team_github
"""

import json
from datetime import timedelta
from unittest import skipUnless
from unittest.mock import patch

import requests
from django.conf import settings
from django.test import tag
from django.utils import timezone

from llm_core.providers.vendor_tools import RoundResult
from llm_core.sources.mcp_sdk import SourceDown

from .. import chat_sources, team_github, team_link
from .test_chat_github_source import LUNA, _answer, _calls, _GitHub, _Scope
from .test_chat_github_source import TOKEN as OWN_TOKEN
from .test_chat_github_source import _Resp as _Said

PASS = 'vmp_' + 's3cr3t' * 8
URL = 'https://varic.test/llm/github/read'
NAME = 'GitHub · Acme’s GitHub'
LISTED = {'connection_id': 12, 'name': 'GitHub', 'usable': True, 'state': 'valid', 'url': URL}
REPOS = '1 repository this GitHub account can read (page 1):\nacme/api — default branch main'


class _Server:
    """The team's Varic server, faked at the session `TeamReads` opens."""

    RequestException = requests.RequestException

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def Session(self):  # noqa: N802 — `requests.Session`
        return self

    def post(self, url, json=None, headers=None, timeout=None, allow_redirects=True):
        self.calls.append({'url': url, 'json': json, 'headers': headers, 'timeout': timeout})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def close(self):
        pass


def _refused(status, message):
    return _Said(status, {'type': 'error', 'error': {'type': 'x', 'message': message}})


@tag('desktop')
@skipUnless(getattr(settings, 'VARIC_HOST_TOKEN', ''), 'desktop profile only')
class _Team(_Scope):
    github_listed = LISTED

    def setUp(self):
        # Signed in first: what is made on this computer belongs to the workspace viewed.
        self.link(self.github_listed)
        self.addCleanup(team_link.forget)
        super().setUp()

    def link(self, listed):
        handed = {
            'token': PASS,
            'vendors': [],
            'expires_at': timezone.now() + timedelta(hours=12),
            'github': listed,
        }
        team_link.push({'id': 7, 'name': 'Acme'}, handed, '')

    def ask(self, rounds, *answers, **body):
        self.server = _Server(*answers)
        with patch.object(team_github, 'requests', self.server):
            return self.turn(rounds, **body)

    def called(self, tool, args, n=0):
        wanted = {'source': NAME, 'tool': tool, 'args': args}
        call = {'id': f't{n}', 'name': 'source_call', 'input': wanted}
        return RoundResult('', [call], 'tool_use', LUNA, 50, 5)


class TheTeamsGitHubIsASourceHere(_Team):
    def test_the_workspace_chat_reads_it_through_the_server_on_the_pass(self):
        got, rnd = self.ask(
            [self.called('list_repositories', {}), _answer()],
            _Said(200, {'text': REPOS, 'is_error': False}),
            sources=['team-12'],
        )
        done = got[-1]
        self.assertEqual(done['sources']['used'], [NAME])
        self.assertEqual(
            [(c['source'], c['tool']) for c in done['sources']['calls']],
            [(NAME, 'list_repositories')],
        )
        (call,) = self.server.calls
        self.assertEqual(call['url'], URL)
        self.assertEqual(call['json'], {'tool': 'list_repositories', 'args': {}})
        self.assertEqual(call['headers'], {'Authorization': f'Bearer {PASS}'})
        self.assertLessEqual(call['timeout'], team_github.WAIT)
        system = rnd.call_args.kwargs['system']
        self.assertIn(f'a connected GitHub account is available as the source `{NAME}`', system)
        fed = json.dumps(rnd.call_args.args[3], ensure_ascii=False)
        self.assertIn('acme/api — default branch main', fed)
        for where in (fed, system, json.dumps(got)):
            self.assertNotIn(PASS, where)
        self.assertTrue(chat_sources.has_any(None, workspace=self.ws))

    def test_a_local_projects_chat_reads_it_too(self):
        got, _rnd = self.ask(
            [self.called('list_repositories', {}), _answer()],
            _Said(200, {'text': REPOS, 'is_error': False}),
            url=f'/api/devtools/chat/stream/?project_id={self.project.id}',
            sources=['team-12'],
        )
        self.assertEqual(got[-1]['sources']['used'], [NAME])
        self.assertEqual(len(self.server.calls), 1)

    def test_it_is_ticked_by_its_own_id_and_unticked_it_is_not_asked(self):
        got, rnd = self.ask([_answer()], sources=['team-12'])
        self.assertEqual(got[-1]['sources'], {'used': []})  # offered, never called (R844)
        self.assertIn('source_call', [t['name'] for t in rnd.call_args.args[4]])
        got, rnd = self.ask([_answer()], sources=[])
        self.assertEqual(got[-1]['sources'], {'used': []})
        self.assertNotIn('source_call', [t['name'] for t in rnd.call_args.args[4]])
        self.assertNotIn('GITHUB', rnd.call_args.kwargs['system'])
        self.assertEqual(self.server.calls, [])

    def test_this_computers_own_github_wins(self):
        row = self.connect()
        own = _GitHub(_Said(200, []))
        self.server = _Server()
        with patch.object(team_github, 'requests', self.server):
            got, _rnd = self.turn(
                [_calls('list_repositories', {}), _answer()], own, sources=[str(row.id)]
            )
        self.assertEqual(got[-1]['sources']['used'], ['GitHub'])
        self.assertEqual(len(own.calls), 1)
        self.assertEqual(self.server.calls, [])
        self.assertNotIn(OWN_TOKEN, json.dumps(got))

    def test_the_page_is_told_it_is_there_and_never_the_pass(self):
        res = self.client.get('/api/devtools/this-computer/')
        self.assertEqual(
            res.json()['team']['github'], {'id': 'team-12', 'name': 'GitHub', 'usable': True}
        )
        self.assertNotIn(PASS, res.content.decode())

    def test_offline_or_a_failing_server_is_a_sentence_and_the_turn_still_answers(self):
        got, rnd = self.ask(
            [
                self.called('list_repositories', {}),
                self.called('list_repositories', {}, 1),
                _answer('I could not reach GitHub.'),
            ],
            requests.ConnectionError('boom'),
            _Said(502, None),
            sources=['team-12'],
        )
        self.assertEqual(len(got[-1]['sources']['calls']), 2, got[-1])
        self.assertIn('message_id', got[-1])
        fed = json.dumps(rnd.call_args.args[3], ensure_ascii=False)
        self.assertIn('Could not reach Acme’s Varic server (ConnectionError)', fed)
        self.assertIn('Acme’s Varic server could not read GitHub (HTTP 502)', fed)
        self.assertNotIn('Traceback', fed)

    def test_a_refused_pass_or_a_github_gone_drops_the_source_with_the_remedy(self):
        reads = team_github.TeamReads(URL, PASS, 'Acme', session=_Server(
            _refused(401, 'This team pass is not valid any more.'),
            _refused(409, team_github.NO_GITHUB),
            _refused(429, 'Too many calls for this pass.'),
            _refused(400, 'Not a GitHub read this server offers.'),
            requests.Timeout('slow'),
        ))  # fmt: skip
        with self.assertRaisesRegex(SourceDown, r'team pass \(401\).*Sign in to it again'):
            reads.call('list_repositories', {}, 30)
        with self.assertRaisesRegex(SourceDown, 'Connect GitHub on the Integrations page'):
            reads.call('list_repositories', {}, 30)
        self.assertEqual(
            reads.call('list_repositories', {}, 30),
            ('Acme’s Varic server is rate-limiting GitHub reads for you. Ask again in a minute.', True),
        )  # fmt: skip
        self.assertEqual(
            reads.call('list_repositories', {}, 30), ('Not a GitHub read this server offers.', True)
        )
        text, is_error = reads.call('list_repositories', {}, 5)
        self.assertTrue(is_error)
        self.assertIn('Timeout', text)
        self.assertEqual(reads.session.calls[-1]['timeout'], 5)


class ATeamGitHubThatCannotBeRead(_Team):
    github_listed = {**LISTED, 'usable': False, 'state': 'invalid'}

    def test_it_is_named_with_the_remedy_never_offered(self):
        got, rnd = self.ask([_answer()], sources=['team-12'])
        self.assertEqual(
            got[-1]['sources'],
            {
                'used': [],
                'unreached': [
                    {
                        'name': NAME,
                        'reason': 'connection is invalid — reconnect GitHub on the '
                        'Integrations page of Acme’s Varic server',
                    }
                ],
            },
        )
        self.assertEqual(self.server.calls, [])


class NoTeamGitHub(_Team):
    github_listed = {}

    def test_a_team_with_none_offers_none(self):
        got, rnd = self.ask([_answer()])
        self.assertNotIn('sources', got[-1])
        self.assertNotIn('source_call', [t['name'] for t in rnd.call_args.args[4]])
        self.assertIsNone(self.client.get('/api/devtools/this-computer/').json()['team']['github'])
        res = self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/chat/stream/',
            data=json.dumps({'message': 'hi', 'sources': ['team-12']}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 400)
