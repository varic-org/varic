"""Varic opens a project's pull requests: who may have a token, for which repository, and what
is said when there is none.

GitHub is a fake at `requests`' own edge, so the calls asserted are the ones that would be
sent. The App's key is generated here, per run.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_varic_github
"""

import base64
import json
import logging
from datetime import timedelta
from unittest.mock import patch

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from .. import local_box, varic_github
from ..factories import give_github, mkproject
from ..models import (
    DevToolsTicket,
    Project,
    Run,
    RunJob,
    RunnerToken,
    RunSession,
    Workspace,
    WorkspaceMembership,
)

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _pem(key=KEY):
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


PEM = _pem()
OWN, APP = 'ghp_the-projects-own', 'ghs_minted-for-one-pull-request'
APP_ON = {'GITHUB_APP_ID': '4242', 'GITHUB_APP_PRIVATE_KEY': PEM}
TOKEN_URL = '/api/devtools/runner/pull-request-token/'
WRITE = {'pull_requests': 'write', 'contents': 'write', 'metadata': 'read'}


class FakeGitHub:
    """Repositories by name, who may push to each, and where the App is installed."""

    def __init__(self):
        self.calls = []
        self.repos = {
            'acme/web': {'id': 11, 'full_name': 'acme/web', 'permissions': {'push': True}},
            'other/secret': {'id': 99, 'full_name': 'other/secret', 'permissions': {'push': False}},
        }
        self.installation = {'id': 7, 'permissions': WRITE, 'suspended_at': None}
        self.status = {}
        self.settings = ''  # the App's page on the repository's account, when it is there
        self.minted = {'token': APP, 'repositories': [{'id': 11}]}
        self.down = False
        # What GitHub answers a push made with the project's token, which its role does not say.
        self.push_status = 200

    def request(self, method, url, headers=None, auth=None, **sent):
        path = url.removeprefix('https://api.github.com')
        bearer = auth[1] if auth else headers['Authorization'].split()[-1]
        self.calls.append((method.upper(), path, bearer, sent.get('json')))
        if self.down:
            raise requests.ConnectionError(f'could not send {bearer}')
        status, body = self.answer(path)
        resp = requests.Response()
        resp.status_code = next((c for p, c in self.status.items() if path.endswith(p)), status)
        resp._content = json.dumps(body).encode()
        resp._content_consumed = True
        return resp

    def answer(self, path):
        if path.endswith('.git/info/refs'):
            return self.push_status, {}
        if path.startswith('/users/'):
            if path.endswith('/installation'):
                return (200, {'html_url': self.settings}) if self.settings else (404, {})
            return 200, {'id': 55}
        if path == '/user':
            return 200, {'login': 'ada'}
        if path.endswith('/access_tokens'):
            return 201, self.minted
        if path.endswith('/installation'):
            return (200, self.installation) if self.installation else (404, {})
        repo = self.repos.get(path.removeprefix('/repos/').lower())
        return (200, repo) if repo else (404, {})

    def mints(self):
        return [c for c in self.calls if c[1].endswith('/access_tokens')]


@tag('desktop')
@override_settings(**APP_ON)
class VaricGitHubTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ada@acme.test', 'ada@acme.test', 'pw')
        self.project = self.make('acme/web', 'tok-a')
        self.hub = FakeGitHub()
        edge = patch('requests.sessions.Session.request', lambda _s, **kw: self.hub.request(**kw))
        edge.start()
        self.addCleanup(edge.stop)
        # These are a Varic server's rules; `test_this_computer_*` is the desktop's.
        here = patch.object(local_box, 'on_this_computer', return_value=False)
        here.start()
        self.addCleanup(here.stop)
        self.job = self.running_job(self.project)
        self.client.force_login(self.user)

    def make(self, repo, token, owner=None):
        project = mkproject(owner=owner or self.user, name=token, github_repo=repo)
        give_github(project, OWN)
        RunnerToken.objects.create(project=project, token=token)
        return project

    def running_job(self, project, tid='T-001', status='running'):
        ticket = DevToolsTicket.objects.create(
            id=tid, type='feature', status='in_progress', prerequisites=[], notes='',
            what_to_do='Add subtract', acceptance_criteria=[], owner=project.owner, project=project,
        )  # fmt: skip
        run = Run.objects.create(owner=project.owner, project=project, status=status)
        return RunJob.objects.create(
            run=run, ticket=ticket, owner=project.owner, project=project, status=status
        )

    def ask(self, body=None, token='tok-a'):
        return self.client.post(
            TOKEN_URL,
            data=json.dumps({'job_id': self.job.id} if body is None else body),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {token}',
        )

    def refused(self, state):
        answer = self.ask()
        self.assertEqual(answer.status_code, 200, answer.content)
        self.assertEqual(answer.json(), {'token': '', 'note': varic_github.SAID[state]})
        return answer

    # ── the token ────────────────────────────────────────────────────────────

    def test_a_token_is_minted_for_that_one_repository_and_nothing_more(self):
        answer = self.ask()
        self.assertEqual(answer.json(), {'token': APP, 'note': ''})
        self.assertEqual(answer['Cache-Control'], 'no-store')
        proof, push, installed, mint = self.hub.calls
        self.assertEqual(proof[:3], ('GET', '/repos/acme/web', OWN))
        self.assertEqual(push[:3], ('GET', 'https://github.com/acme/web.git/info/refs', OWN))
        self.assertEqual(installed[:2], ('GET', '/repos/acme/web/installation'))
        self.assertEqual(mint[:2], ('POST', '/app/installations/7/access_tokens'))
        self.assertEqual(
            mint[3],
            {
                'repository_ids': [11],
                'permissions': {'contents': 'read', 'pull_requests': 'write'},
            },
        )

    def test_the_app_signs_its_own_short_lived_identity(self):
        self.ask()
        head, claims, signature = self.hub.calls[2][2].split('.')

        def raw(part):
            return base64.urlsafe_b64decode(part + '=' * (-len(part) % 4))

        KEY.public_key().verify(
            raw(signature), f'{head}.{claims}'.encode(), padding.PKCS1v15(), hashes.SHA256()
        )
        claims = json.loads(raw(claims))
        self.assertEqual(json.loads(raw(head))['alg'], 'RS256')
        self.assertEqual(claims['iss'], '4242')
        self.assertLessEqual(claims['exp'] - claims['iat'], 600)

    def test_a_key_on_one_line_with_escaped_newlines_works(self):
        with override_settings(GITHUB_APP_PRIVATE_KEY=PEM.replace('\n', '\\n')):
            self.assertEqual(self.ask().json()['token'], APP)

    # ── another customer's repository ────────────────────────────────────────

    def test_a_repository_the_projects_token_cannot_push_to_gets_nothing(self):
        """The App IS installed there; the project only typed its name."""
        for repo in ('other/secret', 'https://github.com/other/secret', 'other/unseen'):
            with self.subTest(repo):
                self.hub.calls.clear()
                Project.objects.filter(id=self.project.id).update(github_repo=repo)
                self.refused(varic_github.NO_PUSH)
                self.assertEqual([c[2] for c in self.hub.calls], [OWN])

    def test_a_repository_name_that_is_a_path_is_never_sent(self):
        for repo in ('acme/web/../../other/secret', 'acme/..', '../user', 'acme/web?x=1', 'acme'):
            with self.subTest(repo):
                self.hub.calls.clear()
                Project.objects.filter(id=self.project.id).update(github_repo=repo)
                self.assertEqual(self.ask().json()['token'], '')
                self.assertEqual(self.hub.mints(), [])
                for call in self.hub.calls:
                    self.assertNotIn('secret', call[1])
                    self.assertNotIn('..', call[1])

    def test_push_must_be_said_outright(self):
        for said in ({}, None, {'push': 'yes'}, {'pull': True, 'triage': True}):
            with self.subTest(said):
                self.hub.repos['acme/web']['permissions'] = said
                self.refused(varic_github.NO_PUSH)
        self.assertEqual(self.hub.mints(), [])

    def test_a_token_limited_to_other_repositories_gets_nothing(self):
        """The account may push here, so the API says so; this token may not."""
        for status, state in (
            (401, varic_github.NO_PUSH),
            (403, varic_github.NO_PUSH),
            (404, varic_github.NO_PUSH),
            (301, varic_github.UNKNOWN),
            (500, varic_github.UNKNOWN),
        ):
            with self.subTest(status):
                self.hub.push_status = status
                self.refused(state)
        self.assertEqual(self.hub.mints(), [])

    def test_the_caller_cannot_name_a_repository_or_a_project(self):
        self.ask({'job_id': self.job.id, 'repo': 'other/secret', 'project_id': 1})
        self.assertTrue(all('secret' not in c[1] for c in self.hub.calls))
        self.assertEqual(self.hub.mints()[0][3]['repository_ids'], [11])

    def test_a_job_of_another_project_is_refused(self):
        other = User.objects.create_user('eve', 'eve@evil.test', 'pw')
        self.make('other/secret', 'tok-eve', owner=other)
        self.assertEqual(self.ask(token='tok-eve').status_code, 409)
        self.assertEqual(self.ask(token='nobody').status_code, 401)
        self.assertEqual(self.hub.calls, [])

    def test_only_work_being_delivered_gets_one(self):
        self.assertEqual(self.ask({}).status_code, 409)
        RunJob.objects.filter(id=self.job.id).update(status='done')
        self.assertEqual(self.ask().status_code, 409)
        RunJob.objects.filter(id=self.job.id).update(status='running')
        Project.objects.filter(id=self.project.id).update(deleted_at=timezone.now())
        self.assertEqual(self.ask().status_code, 409)
        self.assertEqual(self.hub.calls, [])

    def test_a_merge_operation_counts_while_its_lease_holds(self):
        stream = RunSession.objects.create(
            project=self.project,
            owner=self.user,
            auto_close=False,
            base_branch='feat/s1',
            merge_state='delivering',
            merge_lease_expires_at=timezone.now() + timedelta(minutes=5),
        )
        self.assertEqual(self.ask({'stream_id': stream.id}).json()['token'], APP)
        for change in (
            {'merge_lease_expires_at': timezone.now() - timedelta(minutes=1)},
            {'merge_state': 'syncing', 'merge_lease_expires_at': timezone.now() + timedelta(1)},
        ):
            RunSession.objects.filter(id=stream.id).update(**change)
            self.assertEqual(self.ask({'stream_id': stream.id}).status_code, 409)

    # ── every reason there is none ───────────────────────────────────────────

    def test_not_installed_or_suspended(self):
        self.hub.installation['suspended_at'] = '2026-01-01T00:00:00Z'
        self.refused(varic_github.NOT_INSTALLED)
        self.hub.installation = None
        self.refused(varic_github.NOT_INSTALLED)

    def test_installed_without_permission_to_write_pull_requests(self):
        for granted in ({'pull_requests': 'read', 'contents': 'write'}, {'contents': 'write'}, {}):
            self.hub.installation['permissions'] = granted
            self.refused(varic_github.NO_PERMISSION)
        self.assertEqual(self.hub.mints(), [])

    def test_no_key_or_a_bad_one_asks_github_nothing(self):
        wrong_kind = _pem(ec.generate_private_key(ec.SECP256R1()))
        for key in ('', 'not a key', wrong_kind):
            with override_settings(GITHUB_APP_PRIVATE_KEY=key):
                self.refused(varic_github.NOT_CONFIGURED)
        self.assertEqual(self.hub.calls, [])

    def test_this_computer_uses_the_connected_account_and_says_nothing(self):
        with patch.object(local_box, 'on_this_computer', return_value=True):
            self.assertEqual(self.ask().json(), {'token': '', 'note': ''})
        self.assertEqual(self.hub.calls, [])

    def test_every_github_error_is_a_reason_and_never_a_failure(self):
        for path, code in (
            ('/repos/acme/web', 500),
            ('/repos/acme/web', 403),
            ('/installation', 502),
            ('/installation', 401),
            ('/access_tokens', 422),
        ):
            with self.subTest(f'{path} {code}'):
                self.hub.status = {path: code}
                self.refused(varic_github.UNKNOWN)
        self.hub.status = {}
        self.hub.minted = {'token': APP, 'repositories': [{'id': 99}]}
        self.refused(varic_github.UNKNOWN)

    def test_nothing_secret_is_logged_or_said(self):
        self.hub.down = True
        with self.assertLogs('varic', 'DEBUG') as logs:
            said = self.refused(varic_github.UNKNOWN).content.decode()
        self.hub.down = False
        with self.assertLogs(level='DEBUG') as more:
            logging.getLogger().debug('ran')
            self.ask()
        text = said + ''.join(logs.output + more.output)
        for secret in (OWN, APP, PEM.splitlines()[1], self.hub.calls[-2][2]):
            self.assertNotIn(secret, text)

    def test_the_connected_account_setting_never_asks_github(self):
        Workspace.objects.update(github_identity='account')
        self.assertEqual(self.ask().json(), {'token': '', 'note': ''})
        self.assertEqual(self.hub.calls, [])

    # ── settings ─────────────────────────────────────────────────────────────

    def choose(self, identity, workspace_id=None):
        return self.client.put(
            f'/api/devtools/workspaces/{workspace_id or self.project.workspace_id}/github-identity/',
            data=json.dumps({'identity': identity}),
            content_type='application/json',
        )

    def test_the_workspace_chooses_once_for_every_project(self):
        self.assertEqual(self.project.workspace.github_identity, 'varic')
        second = self.make('acme/api', 'tok-b')
        self.assertEqual(second.workspace_id, self.project.workspace_id)
        self.assertEqual(self.choose('account').json(), {'identity': 'account'})
        self.assertEqual(self.choose('bot').status_code, 400)
        for project in (self.project, second):
            self.assertFalse(varic_github.acts(Project.objects.get(id=project.id)))
        url = f'/api/devtools/workspaces/{second.workspace_id}/github-identity/'
        self.assertEqual(self.client.get(url).json(), {'identity': 'account'})

    def test_only_an_admin_changes_it_and_an_outsider_learns_nothing(self):
        member = User.objects.create_user('mo', 'mo@acme.test', 'pw')
        WorkspaceMembership.objects.create(
            workspace=self.project.workspace, user=member, role='member', status='active'
        )
        self.client.force_login(member)
        url = f'/api/devtools/workspaces/{self.project.workspace_id}/github-identity/'
        self.assertEqual(self.client.get(url).json(), {'identity': 'varic'})
        self.assertEqual(self.choose('account').status_code, 403)
        self.client.force_login(User.objects.create_user('eve', 'eve@evil.test', 'pw'))
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.choose('account').status_code, 404)
        self.project.workspace.refresh_from_db()
        self.assertEqual(self.project.workspace.github_identity, 'varic')

    def test_a_token_for_another_repository_needs_the_same_proof(self):
        """A workflow names the repository it comments on; the App is installed there too."""
        with self.assertRaises(varic_github.Unavailable) as refused:
            varic_github.token_for(self.project, 'other/secret')
        self.assertEqual(refused.exception.state, varic_github.NO_PUSH)
        self.assertEqual(self.hub.mints(), [])

    def test_settings_show_whether_varic_can_and_never_a_token(self):
        url = f'/api/devtools/projects/{self.project.id}/varic-on-github/'
        self.assertEqual(
            self.client.get(url).json(),
            {'state': 'ready', 'reason': '', 'repo': 'acme/web', 'account_login': 'ada'},
        )
        self.assertEqual(self.hub.mints(), [])
        self.hub.installation = None
        self.assertEqual(self.client.get(url).json()['state'], 'not_installed')
        self.client.force_login(User.objects.create_user('eve', 'eve@evil.test', 'pw'))
        self.assertEqual(self.client.get(url).status_code, 404)

    # ── the note, and who asked ──────────────────────────────────────────────

    def test_the_runs_note_reaches_the_ticket(self):
        note = 'Opened from the connected account. Varic isn’t installed on this repository.'
        answer = self.client.post(
            f'/api/devtools/runner/jobs/{self.job.id}/complete/',
            data=json.dumps(
                {
                    'status': 'done',
                    'pr_url': 'https://github.com/acme/web/pull/7',
                    'pr_note': f'{note} https://x:{OWN}@github.com',
                }
            ),
            content_type='application/json',
            HTTP_AUTHORIZATION='Bearer tok-a',
        )
        self.assertEqual(answer.status_code, 200, answer.content)
        rows = self.client.get(f'/api/devtools/tickets/?project_id={self.project.id}').json()
        self.assertEqual(rows[0]['delivery_state'], 'delivered')
        self.assertIn(note, rows[0]['delivery_note'])
        self.assertNotIn(OWN, rows[0]['delivery_note'])

    def test_a_retried_delivery_names_who_asked_and_keeps_its_note(self):
        stream = RunSession.objects.create(
            project=self.project,
            owner=self.user,
            auto_close=False,
            base_branch='feat/s1',
            merge_state='delivering',
        )
        DevToolsTicket.objects.filter(id='T-001').update(
            stream=stream, status='done', requested_by=self.user
        )
        failed = {'status': 'failed', 'error_kind': 'delivery', 'completed_at': timezone.now()}
        RunJob.objects.filter(id=self.job.id).update(**failed)
        auth = {'HTTP_AUTHORIZATION': 'Bearer tok-a'}
        op = self.client.get('/api/devtools/runner/next-merge-op/?caps=deliver', **auth)
        self.assertEqual(op.status_code, 200, op.content)
        self.assertEqual(op.json()['requested_by'], 'ada')
        self.assertEqual(self.ask({'stream_id': op.json()['stream_id']}).json()['token'], APP)
        result = {
            'stream_id': stream.id,
            'op': 'deliver',
            'outcome': 'delivered',
            'pr_url': 'https://github.com/acme/web/pull/8',
            'pr_note': 'Opened from the connected account.',
        }
        self.client.post(
            '/api/devtools/runner/merge-op-result/',
            data=json.dumps(result),
            content_type='application/json',
            **auth,
        )
        self.job.refresh_from_db()
        self.assertEqual((self.job.status, self.job.pr_note), ('done', result['pr_note']))

    def test_a_shipped_branch_names_its_tickets_requesters(self):
        stream = RunSession.objects.create(
            project=self.project,
            owner=self.user,
            auto_close=False,
            base_branch='ada/own',
            user_owned_branch=True,
            merge_state='shipping',
        )
        DevToolsTicket.objects.filter(id='T-001').update(stream=stream, requested_by=self.user)
        op = self.client.get(
            '/api/devtools/runner/next-merge-op/?caps=user-branch',
            HTTP_AUTHORIZATION='Bearer tok-a',
        )
        self.assertEqual((op.json()['op'], op.json()['requested_by']), ('ship', 'ada'))

    def test_the_claim_names_who_pressed_run_without_their_email(self):
        ticket = self.job.ticket
        RunJob.objects.filter(id=self.job.id).update(status='done')
        Run.objects.filter(id=self.job.run_id).update(status='done')
        DevToolsTicket.objects.filter(id=ticket.id).update(status='ready')
        with patch('devtools.api._assert_run_allowed'):
            run = self.client.post(
                f'/api/devtools/tickets/{ticket.id}/run/?project_id={self.project.id}'
            )
        self.assertEqual(run.status_code, 200, run.content)
        with patch('devtools.api._credentials_valid', return_value=True):
            claim = self.client.get(
                '/api/devtools/runner/next-job-v2/', HTTP_AUTHORIZATION='Bearer tok-a'
            )
        self.assertEqual(claim.status_code, 200, claim.content)
        self.assertEqual(claim.json()['requested_by'], 'ada')
        self.assertNotIn(APP, claim.content.decode())
        self.assertNotIn('PRIVATE KEY', claim.content.decode())

    def test_names(self):
        from ..requester import names

        sam = User.objects.create_user('sam@acme.test', first_name='Sam', last_name='Rivera')
        mail = User.objects.create_user('kim@acme.test', first_name='kim@acme.test')
        asked = [DevToolsTicket(requested_by=u) for u in (sam, None, mail, sam)]
        self.assertEqual(names(asked), 'Sam Rivera, kim')
        with patch.object(local_box, 'on_this_computer', return_value=True):
            self.assertEqual(names(asked), 'Sam Rivera')
