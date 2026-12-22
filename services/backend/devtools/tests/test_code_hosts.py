"""GitHub as a code host: the account check needs no repository; the listing carries push.

infra/scripts/backend_tests.sh devtools.tests.test_code_hosts
"""

from unittest import mock

import httpx
from django.test import SimpleTestCase

from ..code_hosts import HOSTS, HostRefused, HostUnreached, github


def _resp(status, payload=None, scopes=''):
    return mock.Mock(status_code=status, json=lambda: payload, headers={'X-OAuth-Scopes': scopes})


class Account(SimpleTestCase):
    def ask(self, resp=None, **kw):
        with mock.patch('httpx.get', return_value=resp, **kw) as get:
            out = github.account('github_pat_x')
        return out, get

    def test_a_fine_grained_token_is_accepted_on_the_account_alone(self):
        (verdict, login), get = self.ask(_resp(200, {'login': 'octo'}))
        self.assertTrue(verdict.ok)
        self.assertEqual(login, 'octo')
        self.assertEqual(get.call_count, 1)
        self.assertTrue(get.call_args.args[0].endswith('/user'))

    def test_a_classic_token_needs_the_repo_scope(self):
        (verdict, _), _ = self.ask(_resp(200, {'login': 'octo'}, scopes='read:user'))
        self.assertFalse(verdict.ok)
        self.assertFalse(verdict.unreached)
        (verdict, _), _ = self.ask(_resp(200, {'login': 'octo'}, scopes='repo, read:user'))
        self.assertTrue(verdict.ok)

    def test_401_is_an_ended_grant_and_403_a_refusal(self):
        (verdict, _), _ = self.ask(_resp(401))
        self.assertEqual((verdict.ok, verdict.expired, verdict.unreached), (False, True, False))
        (verdict, _), _ = self.ask(_resp(403))
        self.assertEqual((verdict.ok, verdict.expired, verdict.unreached), (False, False, False))

    def test_unreached_is_not_a_refusal(self):
        (verdict, _), _ = self.ask(side_effect=httpx.ConnectError('down'))
        self.assertTrue(verdict.unreached)
        (verdict, _), _ = self.ask(_resp(502))
        self.assertTrue(verdict.unreached)


class Repos(SimpleTestCase):
    def test_a_token_lists_its_repositories_with_push(self):
        page = [{'full_name': f'o/r{i}', 'private': True, 'permissions': {'push': i % 2 == 0}}
                for i in range(github.PER_PAGE)]  # fmt: skip
        last = [{'full_name': 'o/last', 'private': False, 'permissions': {}}]
        with mock.patch('httpx.get', side_effect=[_resp(200, page), _resp(200, last)]) as get:
            repos = github.repos('github_pat_x', 'token')
        self.assertEqual(len(repos), github.PER_PAGE + 1)
        self.assertEqual(repos[0], {'full_name': 'o/r0', 'private': True, 'push': True})
        self.assertEqual(repos[-1], {'full_name': 'o/last', 'private': False, 'push': False})
        self.assertEqual([c.kwargs['params']['page'] for c in get.call_args_list], [1, 2])

    def test_a_refused_token_and_an_unreachable_host_are_told_apart(self):
        with mock.patch('httpx.get', return_value=_resp(401)), self.assertRaises(HostRefused):
            github.repos('github_pat_x', 'token')
        with (
            mock.patch('httpx.get', side_effect=httpx.ConnectError('down')),
            self.assertRaises(HostUnreached),
        ):
            github.repos('github_pat_x', 'token')

    def test_an_app_grant_lists_through_its_installations(self):
        from agentbuilder.github_app import GitHubTokenRevoked

        listed = [{'full_name': 'org/a', 'private': True, 'push': True}]
        with mock.patch('agentbuilder.github_app.granted_repositories', return_value=([1], listed)):
            self.assertEqual(github.repos('ghu_x', 'app'), listed)
        with (
            mock.patch(
                'agentbuilder.github_app.granted_repositories', side_effect=GitHubTokenRevoked('x')
            ),
            self.assertRaises(HostRefused),
        ):
            github.repos('ghu_x', 'app')

    def test_how_a_token_was_connected_is_read_off_its_shape(self):
        self.assertEqual(github.via_of('ghu_abc'), 'app')
        self.assertEqual(github.via_of('github_pat_abc'), 'token')
        self.assertEqual(github.web_url('o/r'), 'https://github.com/o/r')
        self.assertIs(HOSTS['github'], github)


class OneRepository(SimpleTestCase):
    def ask(self, resp=None, **kw):
        with mock.patch('httpx.get', return_value=resp, **kw) as get:
            out = github.repo('github_pat_x', 'octo/web', timeout=3)
        self.assertTrue(get.call_args.args[0].endswith('/repos/octo/web'))
        self.assertEqual(get.call_args.kwargs['timeout'], 3)
        return out

    def test_one_call_gives_the_hosts_own_name_and_push(self):
        name, verdict = self.ask(
            _resp(200, {'full_name': 'Octo/Web', 'permissions': {'push': True}})
        )
        self.assertEqual((name, verdict.ok), ('Octo/Web', True))
        name, verdict = self.ask(_resp(200, {'full_name': 'Octo/Web', 'permissions': {}}))
        self.assertEqual((verdict.ok, verdict.denied), (False, True))

    def test_a_repository_it_cannot_see_is_a_lookup_error(self):
        with self.assertRaises(LookupError):
            self.ask(_resp(404))

    def test_401_refuses_the_token_and_an_outage_is_unreached(self):
        with self.assertRaises(HostRefused):
            self.ask(_resp(401))
        _, verdict = self.ask(side_effect=httpx.ConnectError('x'))
        self.assertTrue(verdict.unreached)


class DisconnectForgets(SimpleTestCase):
    def test_only_the_owners_connections_are_read(self):
        with (
            mock.patch('agentbuilder.models.Connection.objects') as rows,
            mock.patch('devtools.models.GitHubAccount.objects') as accounts,
        ):
            rows.filter.return_value = []
            accounts.filter.return_value = []
            github.on_disconnect({7}, {'ghu_x'})
        rows.filter.assert_called_once_with(integration=github.INTEGRATION, owner_id__in={7})
