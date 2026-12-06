"""A member's desktop reads the team's GitHub through the Varic server (`boxlink/github_read`):
the team pass opens it as it opens the model proxy, the body can only name one of the fixed
reads, and the workspace's token reaches GitHub and nothing else.

GitHub is a fake session; nothing leaves this process.

    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_team_github_route
    infra/scripts/backend_tests.sh devtools.tests.test_team_github_route
"""

import json
from datetime import timedelta

from django.test import override_settings
from django.utils import timezone

from agentbuilder.models import Connection
from agentbuilder.tests.test_github_chat import Resp, Session
from credentials_core import VALIDATION_ERROR
from devtools import llm_tokens, team_github, team_pass
from devtools.factories import give_github, mkproject
from devtools.models import HostWork, JobLlmToken, WorkspaceMembership

from .test_llm_proxy_member import MemberPassTestCase

GH = 'ghp_SECRETSECRETSECRET'
READ = '/llm/github/read'
REPOS = [{'full_name': 'acme/api', 'default_branch': 'main', 'private': True, 'description': ''}]


class _Route(MemberPassTestCase):
    def setUp(self):
        super().setUp()
        self.project = mkproject(name='P', owner=self.user)
        self.assertEqual(self.project.workspace_id, self.ws.id)
        self.github = Session(Resp(200, REPOS))
        team_github.SESSION = self.github
        self.addCleanup(setattr, team_github, 'SESSION', None)

    def connect(self, **kwargs):
        return give_github(self.project, GH, validated=True, **kwargs)

    def read(self, tool='list_repositories', args=None, token=None, **body):
        return self.http.post(
            READ,
            headers={'authorization': f'Bearer {token or self.token}'},
            content=json.dumps({'tool': tool, 'args': args or {}, **body}),
        )

    def words(self, got):
        return got.json()['error']['message']


class AMemberReadsTheTeamsGitHub(_Route):
    def test_a_pass_gets_what_github_answered_and_the_token_stays_on_the_server(self):
        self.connect()
        got = self.read()
        self.assertEqual(got.status_code, 200, got.content)
        self.assertEqual(got.json()['is_error'], False)
        self.assertIn('acme/api — default branch main, private', got.json()['text'])
        (call,) = self.github.calls
        self.assertEqual(call['url'], 'https://api.github.com/user/repos')
        self.assertEqual(call['headers']['Authorization'], f'Bearer {GH}')
        self.assertNotIn(GH, got.text)
        self.assertNotIn(GH, str(got.headers))
        self.assertNotIn(self.token, got.text)

    def test_the_bucket_is_the_members_in_this_workspace(self):
        self.connect()
        self.read()
        self.assertEqual(self.buckets, [f'llmproxy:bucket:m{self.user.id}:w{self.ws.id}'])
        self.redis.wait_ms = 3000
        got = self.read()
        self.assertEqual(got.status_code, 429)
        self.assertEqual(got.headers['retry-after'], '3')
        self.assertEqual(len(self.github.calls), 1)

    def test_what_github_refuses_about_one_repository_is_a_sentence(self):
        self.connect()
        self.github.queue = [Resp(403, {'message': 'Resource not accessible'})]
        got = self.read('list_pull_requests', {'repo': 'acme/secret'})
        self.assertEqual(got.status_code, 200, got.content)
        self.assertEqual(got.json()['is_error'], True)
        self.assertIn('GitHub refused access to acme/secret (403)', got.json()['text'])

    def test_a_grant_github_itself_refuses_says_to_reconnect(self):
        self.connect()
        self.github.queue = [Resp(401, {'message': 'Bad credentials'})]
        got = self.read()
        self.assertEqual(got.status_code, 409)
        self.assertIn('reconnect GitHub on the Integrations page', self.words(got))
        self.assertNotIn(GH, got.text)


class WhoAndWhatIsRefused(_Route):
    def test_a_workspace_with_no_github_is_told_to_connect_one(self):
        got = self.read()
        self.assertEqual(got.status_code, 409)
        self.assertEqual(self.words(got), team_github.NO_GITHUB)
        self.assertIn('Connect GitHub on the Integrations page', self.words(got))
        self.assertEqual(self.github.calls, [])

    def test_one_switched_off_or_refused_is_not_read_with(self):
        row = self.connect()
        Connection.objects.filter(pk=row.pk).update(enabled=False)
        self.assertEqual(self.read().status_code, 409)
        row = self.connect()
        row.public_config = {**row.public_config, VALIDATION_ERROR: 'Bad credentials'}
        row.save()
        got = self.read()
        self.assertEqual(got.status_code, 409)
        self.assertIn('is invalid: reconnect GitHub on the Integrations page', self.words(got))
        self.assertEqual(self.github.calls, [])

    def test_an_unknown_expired_or_revoked_pass_is_401(self):
        self.connect()
        self.assertEqual(self.read(token='vmp_' + 'x' * 43).status_code, 401)
        self.assertEqual(self.http.post(READ, content=b'{"tool": "list_repositories"}').status_code, 401)  # fmt: skip
        JobLlmToken.objects.update(expires_at=timezone.now())
        got = self.read()
        self.assertEqual(got.status_code, 401)
        self.assertIn('Sign in to your Varic server again', self.words(got))
        JobLlmToken.objects.update(expires_at=timezone.now() + timedelta(hours=1), revoked_at=timezone.now())  # fmt: skip
        self.assertEqual(self.read().status_code, 401)
        self.assertEqual(self.github.calls, [])

    def test_a_member_who_left_is_refused_at_once(self):
        self.connect()
        WorkspaceMembership.objects.filter(user=self.user).update(
            status=WorkspaceMembership.Status.SUSPENDED
        )
        got = self.read()
        self.assertEqual(got.status_code, 401)
        self.assertEqual(self.words(got), 'You are no longer in this workspace.')
        self.assertEqual(self.github.calls, [])

    def test_a_job_token_does_not_open_it(self):
        self.connect()
        work = HostWork.objects.create(
            project=self.project, workspace=self.ws, kind=HostWork.Kind.TICKETS
        )
        got = self.read(token=llm_tokens.mint(work, ['anthropic']))
        self.assertEqual(got.status_code, 403)
        self.assertEqual(self.github.calls, [])

    def test_only_the_fixed_reads_and_never_a_url_or_a_path_out_of_the_repository(self):
        self.connect()
        for tool in ('create_issue', 'GET', '', '../user', 'list_repositories/../x'):
            got = self.read(tool)
            self.assertEqual(got.status_code, 400, tool)
            self.assertIn('list_repositories, list_directory', self.words(got))
        for raw in (b'not json', b'[]', b'{"tool": "read_file", "args": "x"}', b'x' * 20000):
            got = self.http.post(READ, headers={'authorization': f'Bearer {self.token}'}, content=raw)  # fmt: skip
            self.assertEqual(got.status_code, 400)
        for args in (
            {'repo': 'acme/api', 'path': '../../../user'},
            {'repo': 'acme/api', 'path': 'https://evil.test/x'},
            {'repo': 'acme/api/../../user', 'path': 'a'},
            {'repo': 'https://evil.test/a/b', 'path': 'a'},
        ):
            got = self.read('read_file', args)
            self.assertEqual((got.status_code, got.json()['is_error']), (200, True), args)
        self.assertEqual(self.github.calls, [])
        # A URL or a method beside the arguments is not read at all.
        self.github.queue = [Resp(200, [])]
        got = self.read(
            'list_directory',
            {'repo': 'acme/api', 'url': 'https://evil.test', 'method': 'DELETE'},
            url='https://evil.test',
            path='/user/keys',
        )
        self.assertEqual(got.status_code, 200, got.content)
        self.assertEqual(
            [c['url'] for c in self.github.calls], ['https://api.github.com/repos/acme/api/contents']
        )  # fmt: skip


@override_settings(PUBLIC_APP_URL='https://varic.test')
class ThePassListsIt(_Route):
    def test_the_pass_says_the_team_has_one_and_never_its_token(self):
        self.assertEqual(team_pass.mint(self.user, self.ws)['github'], {})
        row = self.connect()
        minted = team_pass.mint(self.user, self.ws)
        listed = minted['github']
        self.assertEqual(
            {k: listed[k] for k in ('connection_id', 'name', 'usable', 'url')},
            {
                'connection_id': row.id,
                'name': 'GitHub',
                'usable': True,
                'url': 'https://varic.test/llm/github/read',
            },
        )
        self.assertNotIn(GH, json.dumps(minted, default=str))
        # The workspace list carries the same string, so the desktop sees it move.
        self.assertEqual(team_github.rev(self.ws), listed['rev'])
        self.client.force_login(self.user)
        (mine,) = [
            w for w in self.client.get('/api/devtools/workspaces/').json() if w['id'] == self.ws.id
        ]
        self.assertEqual(mine['github_rev'], listed['rev'])
        row.public_config = {**row.public_config, VALIDATION_ERROR: 'Bad credentials'}
        row.save()
        after = team_pass.mint(self.user, self.ws)['github']
        self.assertEqual((after['usable'], after['state']), (False, 'invalid'))
        self.assertNotEqual(after['rev'], listed['rev'])
