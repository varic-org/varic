"""GitHub connected once per workspace, in Integrations, by an admin.

infra/scripts/backend_tests.sh agentbuilder.tests.test_code_hosts_api
"""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from credentials_core import GITHUB, LOGIN, VALIDATED_AT, VIA, Verdict
from devtools.code_hosts import HostUnreached
from devtools.factories import give_github, host_sees, mkproject, workspace_for
from devtools.models import GitHubAccount, WorkspaceMembership

from ..models import Connection

BASE = '/api/agent/workflow/code-hosts'
ACCOUNT = 'devtools.code_hosts.github.account'
REPOS = 'devtools.code_hosts.github.repos'
ACCESS = 'devtools.code_hosts.github.repo_access'
OK = (Verdict(True, (), ''), 'octo')
LISTED = [{'full_name': 'octo/web', 'private': True, 'push': True},
          {'full_name': 'acme/api', 'private': True, 'push': True}]  # fmt: skip


class Case(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user('own', 'own@t.com', 'pw')
        self.ws = workspace_for(self.owner)
        self.member = User.objects.create_user('mem', 'mem@t.com', 'pw')
        WorkspaceMembership.objects.create(
            workspace=self.ws, user=self.member, role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )  # fmt: skip
        self.client.force_login(self.owner)

    def post(self, path, body=None):
        return self.client.post(
            f'{BASE}{path}', {'workspace_id': self.ws.id, **(body or {})},
            content_type='application/json',
        )  # fmt: skip

    def status(self, repos=LISTED, account=OK):
        with mock.patch(REPOS, return_value=repos), mock.patch(ACCOUNT, return_value=account):
            resp = self.client.get(f'{BASE}/?workspace_id={self.ws.id}')
        self.assertEqual(resp.status_code, 200, resp.content)
        return resp.json()[0]

    def save_token(self, account=OK):
        with mock.patch(ACCOUNT, return_value=account), mock.patch(REPOS, return_value=LISTED):
            return self.post('/github/token/', {'token': 'github_pat_x'})

    def row(self):
        return Connection.objects.filter(workspace=self.ws, integration=GITHUB).first()


class Listing(Case):
    def test_not_connected_says_so_and_who_may_connect(self):
        body = self.status()
        self.assertEqual((body['host'], body['connected'], body['repos']), ('github', False, []))
        self.assertTrue(body['can_manage'])
        self.client.force_login(self.member)
        self.assertFalse(self.status()['can_manage'])

    def test_connected_lists_every_repository_and_the_project_using_it(self):
        self.save_token()
        mkproject(name='Website', owner=self.owner, github_repo='octo/web')
        body = self.status()
        self.assertEqual((body['connected'], body['via'], body['login']), (True, 'token', 'octo'))
        self.assertEqual(body['state'], 'valid')
        self.assertEqual(body['connected_by'], 'own')
        rows = {r['full_name']: r for r in body['repos']}
        self.assertEqual(rows['octo/web']['used_by'], ['Website'])
        self.assertEqual(rows['acme/api']['used_by'], [])

    def test_a_turned_off_connection_says_so_and_asks_github_nothing(self):
        from agentbuilder.models import Connection

        self.save_token()
        Connection.objects.filter(integration='github').update(enabled=False)
        with mock.patch(REPOS) as repos, mock.patch(ACCOUNT) as account:
            body = self.status()
        self.assertEqual((body['connected'], body['enabled'], body['repos']), (True, False, []))
        self.assertIn('turned off', body['error'])
        self.assertIsNotNone(body['connection_id'])
        repos.assert_not_called()
        account.assert_not_called()

    def test_a_project_repository_the_connection_no_longer_reaches_is_named(self):
        self.save_token()
        mkproject(name='Old', owner=self.owner, github_repo='octo/gone')
        gone = next(r for r in self.status()['repos'] if r['full_name'] == 'octo/gone')
        self.assertEqual((gone['problem'], gone['used_by']), ('gone', ['Old']))

    def test_an_unreachable_host_keeps_the_connection_and_says_so(self):
        self.save_token()
        with (
            mock.patch(REPOS, side_effect=HostUnreached('x')),
            mock.patch(ACCOUNT, return_value=OK),
        ):
            body = self.post('/github/check/').json()
        self.assertTrue(body['connected'])
        self.assertTrue(body['repos_error'])
        self.assertEqual(len(body['repos']), 2, 'the kept list still shows')

    def test_a_read_uses_the_kept_list_and_repos_0_skips_it(self):
        self.save_token()
        with mock.patch(REPOS) as asked, mock.patch(ACCOUNT, return_value=OK):
            body = self.client.get(f'{BASE}/?workspace_id={self.ws.id}').json()[0]
            bare = self.client.get(f'{BASE}/?workspace_id={self.ws.id}&repos=0').json()[0]
        asked.assert_not_called()
        self.assertEqual(len(body['repos']), 2)
        self.assertEqual((bare['connected'], bare['login'], bare['repos']), (True, 'octo', []))
        listed = self.client.get(f'/api/agent/workflow/connections/?workspace_id={self.ws.id}')
        self.assertNotIn('repos_listed', str(listed.content))

    def test_an_unchecked_account_is_asked_again_on_read(self):
        give_github(mkproject(name='p', owner=self.owner))
        with mock.patch(REPOS, return_value=[]), mock.patch(ACCOUNT, return_value=OK) as asked:
            body = self.client.get(f'{BASE}/?workspace_id={self.ws.id}').json()[0]
        asked.assert_called_once()
        self.assertEqual((body['state'], body['login']), ('valid', 'octo'))


class Token(Case):
    def test_a_token_is_checked_on_the_account_with_no_repository(self):
        resp = self.save_token()
        self.assertEqual(resp.status_code, 200, resp.content)
        config = self.row().public_config
        self.assertTrue(config[VALIDATED_AT])
        self.assertEqual((config[LOGIN], config[VIA]), ('octo', 'token'))

    def test_a_token_github_refuses_is_not_saved(self):
        resp = self.save_token(account=(Verdict(False, (), 'GitHub didn’t accept'), ''))
        self.assertEqual(resp.status_code, 400)
        self.assertIsNone(self.row())

    def test_a_token_saved_while_github_is_down_reads_not_checked(self):
        down = (Verdict(False, (), 'down', unreached=True), '')
        resp = self.save_token(account=down)
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertNotIn(VALIDATED_AT, self.row().public_config)

    def test_check_now_records_a_new_answer(self):
        self.save_token()
        gone = (Verdict(False, (), 'gone', expired=True), '')
        with mock.patch(ACCOUNT, return_value=gone), mock.patch(REPOS, return_value=[]):
            resp = self.post('/github/check/')
        self.assertEqual(resp.json()['state'], 'expired')


class AdminOnly(Case):
    def test_a_member_cannot_connect_save_or_disconnect(self):
        self.save_token()
        self.client.force_login(self.member)
        self.assertEqual(self.save_token().status_code, 403)
        self.assertEqual(self.post('/github/use-grant/', {'connect_id': 'c1'}).status_code, 403)
        resp = self.client.delete(f'{BASE}/github/?workspace_id={self.ws.id}')
        self.assertEqual(resp.status_code, 403)
        self.assertIsNotNone(self.row())
        generic = self.client.post(
            '/api/agent/workflow/connections/',
            {'integration': 'github', 'name': 'GitHub', 'workspace_id': self.ws.id,
             'secrets': {'token': 'ghp_member'}},
            content_type='application/json',
        )  # fmt: skip
        self.assertEqual(generic.status_code, 403)

    def test_a_member_cannot_turn_the_connection_off(self):
        self.save_token()
        self.client.force_login(self.member)
        resp = self.client.post(
            f'/api/agent/workflow/connections/{self.row().id}/enabled/', {'enabled': False},
            content_type='application/json',
        )  # fmt: skip
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(self.row().enabled)

    def test_a_member_may_read_and_check(self):
        self.save_token()
        self.client.force_login(self.member)
        with mock.patch(ACCOUNT, return_value=OK), mock.patch(REPOS, return_value=LISTED):
            self.assertEqual(self.post('/github/check/').status_code, 200)
        with host_sees(LISTED, Verdict(True, (), '')):
            resp = self.post('/github/repos/check/', {'full_name': 'octo/web'})
            self.assertEqual(resp.json()['state'], 'ok')
            self.assertEqual(
                self.post('/github/repos/check/', {'full_name': 'x/y'}).status_code, 400
            )


class NoWorkspace(Case):
    def test_a_code_host_row_with_no_workspace_is_never_written_unguarded(self):
        from ninja.errors import HttpError

        from devtools.code_hosts.workspace import manage_integration

        with self.assertRaises(HttpError) as refused:
            manage_integration(mock.Mock(), GITHUB, None)
        self.assertEqual(refused.exception.status_code, 403)
        self.assertIsNone(manage_integration(mock.Mock(), 'slack', None))


class Disconnect(Case):
    def test_it_names_the_projects_and_keeps_their_repository(self):
        self.save_token()
        project = mkproject(name='Website', owner=self.owner, github_repo='octo/web')
        resp = self.client.delete(f'{BASE}/github/?workspace_id={self.ws.id}')
        self.assertEqual(resp.json(), {'projects': 1})
        self.assertIsNone(self.row())
        project.refresh_from_db()
        self.assertEqual(project.github_repo, 'octo/web')

    def test_the_app_grant_goes_only_when_no_other_connection_holds_it(self):
        account = GitHubAccount(user=self.owner, account_login='octo', connect_id='c1',
                                status=GitHubAccount.Status.CONNECTED)  # fmt: skip
        account.token = 'ghu_t'
        account.save()
        other = workspace_for(User.objects.create_user('x', 'x@t.com', 'pw'))
        twin = Connection(owner=self.owner, workspace=other, integration=GITHUB, name='GitHub')
        twin.secret_config = {'token': 'ghu_t'}
        twin.save()
        for held_elsewhere in (True, False):
            if not held_elsewhere:
                twin.delete()
            with (
                mock.patch('agentbuilder.github_app.granted_repositories', return_value=([7], [])),
                mock.patch(REPOS, return_value=[]),
            ):
                self.assertEqual(
                    self.post('/github/use-grant/', {'connect_id': 'c1'}).status_code, 200
                )
            self.client.delete(f'{BASE}/github/?workspace_id={self.ws.id}')
            kept = GitHubAccount.objects.filter(pk=account.pk).exists()
            self.assertEqual(kept, held_elsewhere)


class UseGrant(Case):
    def grant(self, status=GitHubAccount.Status.CONNECTED, token='ghu_t'):
        account = GitHubAccount(user=self.owner, account_login='octo', connect_id='c1',
                                status=status)  # fmt: skip
        account.token = token
        account.save()
        return account

    def use(self, ids):
        with (
            mock.patch('agentbuilder.github_app.granted_repositories', return_value=(ids, [])),
            mock.patch(REPOS, return_value=[]),
        ):
            return self.post('/github/use-grant/', {'connect_id': 'c1'})

    def test_waiting_is_named_until_the_grant_lands(self):
        self.assertEqual(self.use([]).json()['status'], 'unset')
        self.grant()
        resp = self.use([])
        self.assertEqual((resp.status_code, resp.json()['status']), (409, 'incomplete'))
        self.assertIsNone(self.row())

    def test_an_approved_org_install_is_promoted_and_used(self):
        account = self.grant(status=GitHubAccount.Status.PENDING)
        resp = self.use([42])
        self.assertEqual(resp.status_code, 200, resp.content)
        account.refresh_from_db()
        self.assertEqual(account.status, GitHubAccount.Status.CONNECTED)
        self.assertEqual(self.row().public_config[VIA], 'app')
        self.assertEqual(resp.json()['login'], 'octo')
