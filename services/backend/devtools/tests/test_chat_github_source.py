"""AI Chat reads the repositories the connected GitHub account can see — in a project's
chat and in the workspace chat that has no project — through the same three-tool catalog
as every other source, and says under the answer that it did. A workflow step is not given
it. GitHub's API is a fake session here; no model and no network is called.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_github_source
    infra/scripts/backend_tests.sh devtools.tests.test_chat_github_source
"""

import base64
import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, tag

from agentbuilder import agent_sources
from agentbuilder.integrations import github_chat
from agentbuilder.models import Connection
from credentials_core import VALIDATION_ERROR
from llm_core.providers.vendor_tools import RoundResult

from .. import chat_sources, workspace_keys
from ..connection_scope import SYSTEM
from ..factories import give_github, mkproject, workspace_for
from ..model_catalog_gen import model_for_tier
from ..models import DevToolsMessage
from .test_chat_all_models import frames, shipped

LUNA = model_for_tier('cheap', 'openai')
TOKEN = 'ghp_SECRETSECRETSECRET'
REPOS = [{'full_name': 'acme/api', 'default_branch': 'main', 'private': True, 'description': ''}]
README = {
    'type': 'file',
    'path': 'README.md',
    'size': 22,
    'encoding': 'base64',
    'content': base64.b64encode(b'# api\nBills customers.').decode(),
}


class _Resp:
    headers: dict = {}
    text = ''

    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


class _GitHub:
    """api.github.com, faked at the session `GitHubClient` opens."""

    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def Session(self):  # noqa: N802 — `requests.Session`
        return self

    def get(self, url, headers=None, params=None, timeout=None):
        self.calls.append((url, params or {}))
        return self.responses.pop(0)

    def close(self):
        pass


def _calls(tool, args, n=0):
    wanted = {'source': 'GitHub', 'tool': tool, 'args': args}
    return RoundResult(
        '', [{'id': f't{n}', 'name': 'source_call', 'input': wanted}], 'tool_use', LUNA, 50, 5
    )


def _answer(text='acme/api bills customers.'):
    return RoundResult(text, [], 'end_turn', LUNA, 60, 9)


class _Scope(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ada', 'ada@example.com', 'pw')
        self.project = mkproject(name='P', owner=self.user)
        self.ws = self.project.workspace
        self.client.force_login(self.user)
        with patch.object(workspace_keys.agent_models, 'fetch', return_value=[]):
            workspace_keys.save(self.user, self.ws, 'openai', 'sk-oai-ws')

    def connect(self, **kwargs):
        return give_github(self.project, TOKEN, validated=True, **kwargs)

    def turn(self, rounds, github=None, url=None, **body):
        """One turn on an OpenAI model whose rounds are scripted; `(frames, round mock)`."""
        github = github or _GitHub()
        url = url or f'/api/devtools/workspaces/{self.ws.id}/chat/stream/'
        with (
            shipped(),
            patch('agentbuilder.integrations.github.requests', github),
            patch('llm_core.providers.vendor_tools.tool_round', side_effect=list(rounds)) as rnd,
        ):
            res = self.client.post(
                url,
                data=json.dumps({'message': 'what does acme/api do?', 'model': LUNA, **body}),
                content_type='application/json',
            )
            self.assertEqual(res.status_code, 200, getattr(res, 'content', b'')[:300])
            got = frames(res)
        self.github = github
        return got, rnd


@tag('desktop')
class TheWorkspaceChatReadsTheConnectedAccount(_Scope):
    def test_the_model_lists_repositories_reads_a_file_and_the_answer_says_so(self):
        row = self.connect()
        got, rnd = self.turn(
            [
                _calls('list_repositories', {}),
                _calls('read_file', {'repo': 'acme/api', 'path': 'README.md'}, 1),
                _answer(),
            ],
            _GitHub(_Resp(200, REPOS), _Resp(200, README)),
            sources=[str(row.id)],
        )
        done = got[-1]
        self.assertEqual(done['sources']['used'], ['GitHub'])
        self.assertEqual(
            [(c['source'], c['tool']) for c in done['sources']['calls']],
            [('GitHub', 'list_repositories'), ('GitHub', 'read_file')],
        )
        self.assertEqual(
            [url for url, _params in self.github.calls],
            [
                'https://api.github.com/user/repos',
                'https://api.github.com/repos/acme/api/contents/README.md',
            ],
        )
        # The round was offered the catalog, never GitHub's tools one by one ...
        offered = [t['name'] for t in rnd.call_args.args[4]]
        self.assertTrue({'sources', 'source_tools', 'source_call'} <= set(offered), offered)
        self.assertFalse(set(github_chat._READS) & set(offered))
        # ... was told the account is there and what to do with a repo nobody named ...
        system = rnd.call_args.kwargs['system']
        self.assertIn('a connected GitHub account is available as the source `GitHub`', system)
        self.assertIn('list the repositories and ask which they mean', system)
        # ... and read what GitHub answered.
        fed = json.dumps(rnd.call_args.args[3], ensure_ascii=False)
        self.assertIn('acme/api — default branch main, private', fed)
        self.assertIn('Bills customers.', fed)
        # The token reached GitHub and nothing else: not the model, the frames or the rows.
        stored = list(DevToolsMessage.objects.values_list('content', 'sources'))
        for where in (fed, system, json.dumps(got), repr(stored)):
            self.assertNotIn(TOKEN, where)
        self.assertEqual(
            DevToolsMessage.objects.get(pk=done['message_id']).sources, done['sources']
        )

    def test_it_is_off_by_default_and_ticked_by_its_connection_id(self):
        row = self.connect()
        got, rnd = self.turn([_answer()])  # a send that names nothing: projects, not GitHub
        self.assertNotIn('source_call', [t['name'] for t in rnd.call_args.args[4]])
        self.assertEqual(self.github.calls, [])
        got, rnd = self.turn([_answer()], sources=[str(row.id)])
        self.assertEqual(got[-1]['sources'], {'used': []})  # offered, never called: not consulted
        self.assertIn('source_call', [t['name'] for t in rnd.call_args.args[4]])

    def test_unticked_it_is_not_offered_and_nothing_is_recorded(self):
        self.connect()
        got, rnd = self.turn([_answer()], sources=[])
        self.assertEqual(got[-1]['sources'], {'used': []})
        self.assertNotIn('source_call', [t['name'] for t in rnd.call_args.args[4]])
        self.assertNotIn('GITHUB', rnd.call_args.kwargs['system'])
        self.assertEqual(self.github.calls, [])

    def test_no_connected_account_no_source(self):
        got, rnd = self.turn([_answer()])
        self.assertNotIn('sources', got[-1])
        self.assertNotIn('source_call', [t['name'] for t in rnd.call_args.args[4]])
        self.assertFalse(chat_sources.has_any(None, workspace=self.ws, actor=SYSTEM))

    def test_an_account_switched_off_in_integrations_is_not_offered(self):
        row = self.connect()
        Connection.objects.filter(pk=row.pk).update(enabled=False)
        got, _rnd = self.turn([_answer()])
        self.assertNotIn('sources', got[-1])

    def test_a_refused_grant_is_named_with_the_remedy_never_offered(self):
        row = self.connect()
        row.public_config = {**row.public_config, VALIDATION_ERROR: 'Bad credentials'}
        row.save()
        got, rnd = self.turn([_answer()], sources=[str(row.id)])
        self.assertEqual(
            got[-1]['sources'],
            {
                'used': [],
                'unreached': [
                    {
                        'name': 'GitHub',
                        'reason': 'connection is invalid — '
                        'reconnect GitHub on the Integrations page',
                    }
                ],
            },
        )
        self.assertNotIn('source_call', [t['name'] for t in rnd.call_args.args[4]])
        self.assertIn('SOURCES YOU CANNOT ASK', rnd.call_args.kwargs['system'])
        self.assertEqual(self.github.calls, [])

    def test_a_token_github_rejects_mid_turn_becomes_the_unreached_line(self):
        row = self.connect()
        got, _rnd = self.turn(
            [_calls('list_repositories', {}), _answer('I could not reach GitHub.')],
            _GitHub(_Resp(401, {'message': 'Bad credentials'})),
            sources=[str(row.id)],
        )
        self.assertEqual(got[-1]['sources']['used'], [])
        self.assertEqual(
            got[-1]['sources']['unreached'],
            [
                {
                    'name': 'GitHub',
                    'reason': 'refused the connected account (401): '
                    'reconnect GitHub on the Integrations page',
                }
            ],
        )


@tag('desktop')
class WhoseAccount(_Scope):
    def test_a_projects_chat_reads_its_workspaces_account(self):
        row = self.connect()
        got, _rnd = self.turn(
            [_calls('list_repositories', {}), _answer()],
            _GitHub(_Resp(200, REPOS)),
            url=f'/api/devtools/chat/stream/?project_id={self.project.id}',
            sources=[str(row.id)],
        )
        self.assertEqual(got[-1]['sources']['used'], ['GitHub'])

    def test_another_workspace_never_gets_it(self):
        row = self.connect()
        other = User.objects.create_user('eve', 'eve@example.com', 'pw')
        theirs = workspace_for(other)
        server, unreached, line = chat_sources.github_for(None, None, workspace=theirs)
        self.assertEqual((server, unreached, line), (None, [], ''))
        self.assertFalse(chat_sources.has_any(None, workspace=theirs, actor=SYSTEM))
        # Ticking its id from there is refused before anything runs.
        self.client.force_login(other)
        res = self.client.post(
            f'/api/devtools/workspaces/{theirs.id}/chat/stream/',
            data=json.dumps({'message': 'hi', 'model': LUNA, 'sources': [str(row.id)]}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 400, res.content[:200])

    def test_someone_outside_the_workspace_cannot_chat_in_it(self):
        self.connect()
        self.client.force_login(User.objects.create_user('eve', 'eve@example.com', 'pw'))
        res = self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/chat/stream/',
            data=json.dumps({'message': 'list my repos', 'model': LUNA}),
            content_type='application/json',
        )
        self.assertIn(res.status_code, (403, 404))
        self.assertFalse(DevToolsMessage.objects.exists())

    def test_a_source_of_the_same_name_does_not_hide_it(self):
        row = self.connect()
        server, _unreached, line = chat_sources.github_for(
            None, {str(row.id)}, workspace=self.ws, taken=['GitHub']
        )
        self.assertRegex(server.name, r'^GitHub#\d+$')
        self.assertIn(server.name, line)


@tag('desktop')
class AWorkflowStepIsNotGivenIt(_Scope):
    def test_the_steps_resolver_and_its_runtime_carry_no_github_account(self):
        self.connect()
        self.assertEqual(agent_sources.project_sources(self.project, actor=SYSTEM), ([], []))

        class Ctx:
            config = {agent_sources.USE_PROJECT_SOURCES: 'true'}
            events = []
            emit = events.append

        with patch('agentbuilder.integrations.github.requests', _GitHub()) as github:
            runtime, unreached, brief = agent_sources.for_step(Ctx, self.project, actor=SYSTEM)
        self.addCleanup(runtime.close)
        self.assertEqual((runtime.names(), runtime.tools(), unreached), ([], [], []))
        self.assertNotIn('GITHUB', brief)
        self.assertEqual(github.calls, [])
