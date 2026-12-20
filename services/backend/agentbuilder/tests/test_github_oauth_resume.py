"""Connect GitHub, slice 1d: the callback arriving in a browser that is NOT SIGNED IN.

    infra/scripts/backend_tests.sh agentbuilder.tests.test_github_oauth_resume

The fourth sibling of `test_github_oauth.py` (the start), `test_github_oauth_callback.py` (what
the round trip writes) and `test_github_oauth_chain.py` (the install leg) — the harness and the
fixtures are imported from the callback half, not restated.

ONE SUBJECT: a desktop-flagged flow whose consent happened in the SYSTEM browser. The hosted
pages inside the desktop app send GitHub there, and that browser is often signed in to nothing
— so the callback's exact-user guard, which is right and stays, used to end every such connect
at `not_the_initiator`. The callback now sends an anonymous desktop arrival through the hosted
sign-in and takes the same request again (`resumed=1`).

WHAT MUST STAY TRUE, and each is a case below: nothing is exchanged and nothing is written
before the user check passes; a different signed-in user is still refused; the detour happens
at most once; a state that does not verify earns no detour; and the web flow does not move.
"""

from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.core import signing
from django.test import TestCase, override_settings

from devtools.models import GitHubAccount

from .test_github_oauth import _CFG, _TOKEN_RESP, _USER_RESP, BASE
from .test_github_oauth_callback import _CallbackHarness

ORIGIN = 'https://uat.varic.ai'


@override_settings(**_CFG)
class ResumeAfterSignInTests(_CallbackHarness, TestCase):
    def _hit(self, query):
        """The harness's `_callback`, plus the EXCHANGE MOCK handed back.

        "The code was not spent" is half of every claim here, and an absent row cannot prove it
        — an exchange that ran and then failed to store leaves no row either, and GitHub's code
        is single-use, so the resumed request would arrive holding a dead one."""
        with (
            patch('agentbuilder.github_app.oauth_exchange', return_value=_TOKEN_RESP) as exchange,
            patch('agentbuilder.github_app.authenticated_user', return_value=_USER_RESP),
            patch('agentbuilder.github_app.user_installation_ids', return_value=[]),
        ):
            return self.client.get(f'{BASE}/github/oauth/callback/?{query}'), exchange

    def _query(self, resp):
        return {k: v[0] for k, v in parse_qs(urlsplit(resp['Location']).query).items()}

    # --- the detour ---------------------------------------------------------------

    def test_a_desktop_flow_in_a_signed_out_browser_is_sent_to_sign_in_not_refused(self):
        state = self._state(desktop=True)
        self.client.logout()
        resp, exchange = self._hit(f'code=gh_code&state={state}')
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp['Location'].startswith(f'{ORIGIN}/github/finish?'), resp['Location'])
        # THE SAME STATE, not a re-signed one: the 15-minute window is the initiator's, and a
        # stranger's browser must not be able to extend it by arriving.
        self.assertEqual(self._query(resp), {'code': 'gh_code', 'state': state})
        exchange.assert_not_called()
        self.assertFalse(GitHubAccount.objects.exists())

    def test_the_detour_forwards_the_install_legs_keys_and_nothing_else(self):
        """An ALLOWLIST. The callback is `auth=None` and reached by redirect, so its query is
        whatever the last hop wrote — forwarding it whole would let a crafted link put its own
        keys on a first-party URL."""
        state = self._state(desktop=True)
        self.client.logout()
        resp, _ = self._hit(
            f'code=c&installation_id=77&setup_action=install&next=//evil&resumed=&state={state}'
        )
        self.assertEqual(
            self._query(resp),
            {'code': 'c', 'installation_id': '77', 'setup_action': 'install', 'state': state},
        )

    # --- the resume ---------------------------------------------------------------

    def test_resumed_as_the_initiator_it_completes_and_only_brings_the_app_forward(self):
        """A BARE `/open`, even with a project. A named return reloads or dismisses the app's
        cloud view, and the page inside it is the one holding the `connect_id` — its own poll
        reads the grant once the window is forward."""
        state = self._state(project_id=7, desktop=True)
        resp, exchange = self._hit(f'code=c&installation_id=77&resumed=1&state={state}')
        self.assertEqual(resp['Location'], f'{ORIGIN}/open')
        exchange.assert_called_once_with('c')
        acct = GitHubAccount.objects.get(user=self.user)
        self.assertEqual(acct.token, 'ghu_new')
        self.assertEqual(acct.connect_id, 'c1')

    def test_resumed_as_ANOTHER_user_it_is_still_refused(self):
        """The guard the detour exists to satisfy, not to go around: signing in as somebody
        else must not attribute this grant to them."""
        state = self._state(desktop=True)
        self.client.force_login(self.mallory)
        resp, exchange = self._hit(f'code=c&resumed=1&state={state}')
        self.assertEqual(
            resp['Location'], f'{ORIGIN}/github/return?github=error&reason=not_the_initiator'
        )
        exchange.assert_not_called()
        self.assertFalse(GitHubAccount.objects.exists())

    def test_resumed_and_STILL_anonymous_is_refused_rather_than_detoured_again(self):
        """`resumed` is what bounds the loop: the finish page sits behind the session gate, so
        an anonymous resume means the sign-in did not hold, and a second detour would be a
        third and a fourth."""
        state = self._state(desktop=True)
        self.client.logout()
        resp, exchange = self._hit(f'code=c&resumed=1&state={state}')
        self.assertEqual(
            resp['Location'], f'{ORIGIN}/github/return?github=error&reason=not_the_initiator'
        )
        exchange.assert_not_called()
        self.assertFalse(GitHubAccount.objects.exists())

    def test_a_state_that_does_not_verify_earns_no_detour(self):
        """The detour is decided by the SIGNED `desktop` flag, so a state that cannot be trusted
        cannot ask for one — otherwise any link could park a stranger on our sign-in page."""
        good = self._state(desktop=True)
        cases = {
            'bad_state': good[:-4] + 'aaaa',
            'expired_state': self._state(desktop=True, age=1000),
        }
        self.client.logout()
        for reason, state in cases.items():
            with self.subTest(reason=reason):
                resp, exchange = self._hit(f'code=c&state={state}')
                self.assertNotIn('/github/finish', resp['Location'])
                self.assertIn(f'github=error&reason={reason}', resp['Location'])
                exchange.assert_not_called()
        self.assertFalse(GitHubAccount.objects.exists())

    def test_an_org_request_leg_with_no_code_detours_and_lands_pending_after_sign_in(self):
        """`setup_action=request` carries no `code` at all, so the detour cannot require one."""
        state = self._state(desktop=True)
        self.client.logout()
        resp, _ = self._hit(f'setup_action=request&state={state}')
        self.assertTrue(resp['Location'].startswith(f'{ORIGIN}/github/finish?'), resp['Location'])
        forwarded = self._query(resp)
        self.assertEqual(forwarded, {'setup_action': 'request', 'state': state})
        self.assertFalse(GitHubAccount.objects.exists())

        self.client.force_login(self.user)
        resp, _ = self._hit(f'setup_action=request&resumed=1&state={forwarded["state"]}')
        self.assertEqual(resp['Location'], f'{ORIGIN}/open')
        self.assertEqual(
            GitHubAccount.objects.get(user=self.user).status, GitHubAccount.Status.PENDING
        )

    # --- what did not move ----------------------------------------------------------

    def test_the_WEB_flow_in_a_signed_out_browser_is_refused_exactly_as_before(self):
        """No `desktop` flag, no detour: on the web the popup shares the session of the page
        that opened it, so an anonymous arrival there is a replay and not a second browser."""
        state = self._state(project_id=7)
        self.client.logout()
        resp, exchange = self._hit(f'code=c&state={state}')
        self.assertEqual(
            resp['Location'],
            f'{ORIGIN}/devtools/projects?github=error&reason=not_the_initiator&project_id=7',
        )
        exchange.assert_not_called()
        self.assertFalse(GitHubAccount.objects.exists())

    def test_a_desktop_DENIAL_is_read_on_a_page_the_system_browser_can_reach(self):
        """`/devtools/projects` sits behind the desktop gate, so a system browser landing there
        is folded into `/get-varic` and the reason is dropped. The flag is read off the state
        only because the state VERIFIES; without one the web redirect stands."""
        resp, _ = self._hit(f'error=access_denied&state={self._state(desktop=True)}')
        self.assertEqual(
            resp['Location'], f'{ORIGIN}/github/return?github=error&reason=github_denied'
        )
        resp, _ = self._hit('error=access_denied&state=forged')
        self.assertEqual(
            resp['Location'], f'{ORIGIN}/devtools/projects?github=error&reason=github_denied'
        )

    def test_putting_varic_on_a_repository_asks_nobody_to_sign_in_and_connects_nobody(self):
        self.client.logout()
        state = signing.dumps({'install_only': True}, salt='github-oauth')
        resp, exchange = self._hit(f'code=c&installation_id=77&setup_action=install&state={state}')
        self.assertEqual(resp['Location'], f'{ORIGIN}/open')
        exchange.assert_not_called()
        self.assertFalse(GitHubAccount.objects.exists())
