"""Connect GitHub finished by the DESKTOP APP, with no sign-in in the browser.

    infra/scripts/backend_tests.sh agentbuilder.tests.test_github_oauth_finish

The callback hands GitHub's answer to the app when the app said it can take it (`handoff`, signed
by `start`), and the app posts it to `/github/oauth/finish/`. What must hold: nothing is spent or
written on the way through the browser, only the account that started can finish, and an app that
never said so keeps the sign-in (`test_github_oauth_resume.py`).
"""

import json
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.core import signing
from django.test import Client, TestCase, override_settings

from devtools.models import GitHubAccount

from .test_github_oauth import _CFG, _TOKEN_RESP, _USER_RESP, BASE
from .test_github_oauth_callback import _CallbackHarness

ORIGIN = 'https://uat.varic.ai'


@override_settings(**_CFG)
class FinishInTheAppTests(_CallbackHarness, TestCase):
    def _github(self, call, installs=()):
        with (
            patch('agentbuilder.github_app.oauth_exchange', return_value=_TOKEN_RESP) as exchange,
            patch('agentbuilder.github_app.authenticated_user', return_value=_USER_RESP),
            patch('agentbuilder.github_app.user_installation_ids', return_value=list(installs)),
        ):
            return call(), exchange

    def _browser(self, query):
        return self._github(lambda: self.client.get(f'{BASE}/github/oauth/callback/?{query}'))

    def _app(self, body, installs=(), client=None):
        return self._github(
            lambda: (client or self.client).post(
                f'{BASE}/github/oauth/finish/', json.dumps(body), content_type='application/json'
            ),
            installs,
        )

    def test_start_signs_the_handoff_only_for_a_desktop_flow(self):
        for query, want in (
            ('desktop=1&handoff=1', True),
            ('handoff=1', False),
            ('desktop=1', False),
        ):
            with self.subTest(query=query):
                url = self.client.get(f'{BASE}/github/oauth/start/?{query}').json()['url']
                state = parse_qs(urlsplit(url).query)['state'][0]
                self.assertIs(signing.loads(state, salt='github-oauth')['handoff'], want)

    def test_a_browser_that_is_not_the_initiator_hands_over_and_spends_nothing(self):
        state = self._state(desktop=True, handoff=True)
        for who in (None, self.mallory):
            with self.subTest(who=who):
                self.client.logout()
                if who:
                    self.client.force_login(who)
                resp, exchange = self._browser(
                    f'code=c&installation_id=77&next=//evil&state={state}'
                )
                at = urlsplit(resp['Location'])
                self.assertEqual(f'{at.scheme}://{at.netloc}{at.path}', f'{ORIGIN}/github/app')
                self.assertEqual(
                    parse_qs(at.query),
                    {'code': ['c'], 'installation_id': ['77'], 'state': [state]},
                )
                exchange.assert_not_called()
        self.assertFalse(GitHubAccount.objects.exists())

    def test_the_initiators_own_browser_still_completes_at_once(self):
        state = self._state(desktop=True, handoff=True)
        resp, _ = self._browser(f'code=c&installation_id=77&state={state}')
        self.assertEqual(resp['Location'], f'{ORIGIN}/open')
        self.assertEqual(GitHubAccount.objects.get().user, self.user)

    def test_the_app_finishes_it_for_the_account_that_started(self):
        state = self._state(desktop=True, handoff=True)
        resp, exchange = self._app({'code': 'c', 'state': state}, installs=[77])
        self.assertEqual(resp.json(), {'status': 'done', 'url': '', 'reason': ''})
        exchange.assert_called_once_with('c')
        acct = GitHubAccount.objects.get(user=self.user)
        self.assertEqual((acct.token, acct.connect_id, acct.installation_id), ('ghu_new', 'c1', 77))

    def test_a_first_connect_goes_on_to_the_install_page_and_its_return_hands_over_again(self):
        state = self._state(desktop=True, handoff=True)
        body = self._app({'code': 'c', 'state': state})[0].json()
        self.assertEqual(body['status'], 'continue')
        self.assertTrue(body['url'].startswith('https://github.com/apps/varic-dev/'), body['url'])
        onward = parse_qs(urlsplit(body['url']).query)['state'][0]
        self.client.logout()
        resp, _ = self._browser(f'code=c2&installation_id=77&setup_action=install&state={onward}')
        self.assertTrue(resp['Location'].startswith(f'{ORIGIN}/github/app?'), resp['Location'])
        self.client.force_login(self.user)
        resp, _ = self._app({'code': 'c2', 'installation_id': '77', 'state': onward})
        self.assertEqual(resp.json()['status'], 'done')
        self.assertEqual(GitHubAccount.objects.get().installation_id, 77)

    def test_another_account_is_refused_and_nothing_is_spent(self):
        """The whole point of the sign-in this replaces: a flow somebody else started must not
        take this person's GitHub, nor give them theirs."""
        state = self._state(desktop=True, handoff=True)
        self.client.force_login(self.mallory)
        resp, exchange = self._app({'code': 'c', 'state': state})
        self.assertEqual(
            resp.json(), {'status': 'refused', 'url': '', 'reason': 'not_the_initiator'}
        )
        exchange.assert_not_called()
        self.assertFalse(GitHubAccount.objects.exists())

    def test_a_state_that_is_forged_or_old_is_refused(self):
        good = self._state(desktop=True, handoff=True)
        old = self._state(desktop=True, handoff=True, age=1000)
        for state, reason in ((good[:-4] + 'aaaa', 'bad_state'), (old, 'expired_state')):
            with self.subTest(reason=reason):
                resp, exchange = self._app({'code': 'c', 'state': state})
                self.assertEqual(resp.json()['reason'], reason)
                exchange.assert_not_called()

    def test_it_needs_a_session_and_a_csrf_token(self):
        body = {'code': 'c', 'state': self._state(desktop=True, handoff=True)}
        self.assertEqual(self._app(body, client=Client())[0].status_code, 401)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.user)
        self.assertEqual(self._app(body, client=strict)[0].status_code, 403)
        self.assertFalse(GitHubAccount.objects.exists())

    def test_an_org_request_lands_pending(self):
        state = self._state(desktop=True, handoff=True)
        resp, _ = self._app({'setup_action': 'request', 'state': state})
        self.assertEqual(resp.json()['status'], 'done')
        self.assertEqual(GitHubAccount.objects.get().status, GitHubAccount.Status.PENDING)
