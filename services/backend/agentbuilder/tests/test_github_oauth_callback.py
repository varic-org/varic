"""Connect GitHub, slice 1b: what the CALLBACK writes when the browser comes back.

    infra/scripts/backend_tests.sh agentbuilder.tests.test_github_oauth_callback

The twin of `test_github_oauth.py`, which owns the start of the same round trip and whose
fixtures this imports rather than restates. Pinned here: the signed state and its tampered /
expired / replayed-by-another-actor refusals, the INSTALLATION PROBE that the authorize
endpoint makes necessary (it sends no `installation_id`, so the id is asked for), the PENDING
org-request branch that must never read as connected, the desktop bounce, and the happy path
landing an ENCRYPTED token on a row keyed to the GITHUB ACCOUNT it belongs to.

D2 (2026-09-09): a user may hold SEVERAL grants, so the callback keys on
`(user, account_login)` and a second account lands beside the first instead of overwriting
it — and it stamps the `connect_id` the start route signed into the state, which is how a
surface with no project (the create wizard) says *the grant I just authorized*.
"""

import time
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import signing
from django.test import Client, TestCase, override_settings

from devtools.models import GitHubAccount

from .test_github_oauth import _CFG, _TOKEN_RESP, _USER_RESP, BASE


class _CallbackHarness:
    """setUp and the two request helpers, shared by the classes below rather than copied.

    A MIXIN and not a base TestCase: subclassing a TestCase re-runs every one of its cases
    under the child's name, which is how a suite silently doubles its runtime and its ids."""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.mallory = User.objects.create_user(username='mallory', password='pw')
        self.client = Client()
        # the session cookie rides GitHub's Lax redirect → the callback binds to the
        # logged-in initiator, not merely to the signed state.
        self.client.force_login(self.user)

    def _state(
        self,
        user_id=None,
        project_id=None,
        age=0,
        desktop=False,
        connect_id='c1',
        chained=False,
        handoff=False,
    ):
        """`chained` DEFAULTS TO FALSE, because `start` mints nothing else. The callback is the
        only writer of `True`, so a shared fixture handing out a state production cannot produce
        would invert the discipline the rest of this suite is built on.

        IT DEFAULTED TO TRUE FOR ONE DAY, on the argument that most cases here are about what the
        round trip WRITES and the chain would rewrite their *destination*. The argument was true
        about the cost and wrong about the cure: seven tests went on passing while silently
        pinning the SECOND leg, four of them describing a FIRST leg in their own prose — the
        create-wizard journey among them, whose claim moved without a single assertion changing.
        A default that quietly relabels which leg a test is about is not a fixture, it is a
        disguise.

        So the leg is named at the three call sites that are genuinely about the second one, and
        the rest assert the first-leg destination they always meant. Where a case needs a first
        leg that SETTLES rather than chains, it passes an `installation_id` — which is the honest
        shape anyway: a grant that reaches an installation has nothing left to install."""
        payload = {
            'user_id': user_id or self.user.id,
            'project_id': project_id,
            'desktop': desktop,
            'handoff': handoff,
            'connect_id': connect_id,
            'chained': chained,
        }
        if not age:
            return signing.dumps(payload, salt='github-oauth')
        # A genuinely old signature — the signer's own clock is wound back, so the
        # 15-minute window is tested rather than a mocked-out `loads`.
        with patch('django.core.signing.time.time', return_value=time.time() - age):
            return signing.dumps(payload, salt='github-oauth')

    def _callback(self, query, token=None, who=None, installs=None):
        """`installs` PATCHES BY DEFAULT, and the default is the empty list.

        The authorize entry point sends no `installation_id`, so the callback now asks
        `GET /user/installations` for it — which means every case here that omits the id
        would otherwise reach github.com for real. An empty answer is also the honest
        default: it is what a token with nothing installed gets."""
        with (
            patch(
                'agentbuilder.github_app.oauth_exchange',
                **(token or {'return_value': _TOKEN_RESP}),
            ),
            patch(
                'agentbuilder.github_app.authenticated_user',
                **(who or {'return_value': _USER_RESP}),
            ),
            patch(
                'agentbuilder.github_app.user_installation_ids',
                **(installs or {'return_value': []}),
            ),
        ):
            return self.client.get(f'{BASE}/github/oauth/callback/?{query}')


@override_settings(**_CFG)
class OAuthCallbackTests(_CallbackHarness, TestCase):
    # --- the happy path ---------------------------------------------------------

    def test_connects_and_stores_an_encrypted_token(self):
        resp = self._callback(f'code=c&installation_id=77&state={self._state()}')
        self.assertEqual(resp.status_code, 302)
        self.assertIn('github=connected', resp['Location'])
        self.assertNotIn('reason=', resp['Location'])
        acct = GitHubAccount.objects.get(user=self.user)
        self.assertEqual(acct.status, GitHubAccount.Status.CONNECTED)
        self.assertEqual(acct.installation_id, 77)
        self.assertEqual(acct.account_login, 'octocat')
        self.assertEqual(acct.account_type, 'User')
        self.assertEqual(acct.token, 'ghu_new')
        # STAMPED WITH THE ROUND TRIP THAT MADE IT, which is how the create wizard — which has
        # no project to resolve a grant from — names this account on the link that follows.
        self.assertEqual(acct.connect_id, 'c1')
        # at rest it is ciphertext, not the token
        self.assertNotIn(b'ghu_new', bytes(acct.token_enc))

    def test_reauthorizing_the_SAME_account_refreshes_its_row(self):
        """Keyed on `(user, account_login)`: the same GitHub account is the same identity, so
        a re-auth replaces its token and installation rather than accumulating rows."""
        self._callback(f'code=c&installation_id=1&state={self._state()}')
        with patch(
            'agentbuilder.github_app.oauth_exchange', return_value={'access_token': 'ghu_2'}
        ):
            with patch('agentbuilder.github_app.authenticated_user', return_value=_USER_RESP):
                self.client.get(
                    f'{BASE}/github/oauth/callback/?code=c&installation_id=2'
                    f'&state={self._state(connect_id="c2")}'
                )
        self.assertEqual(GitHubAccount.objects.filter(user=self.user).count(), 1)
        acct = GitHubAccount.objects.get(user=self.user)
        self.assertEqual(acct.token, 'ghu_2')
        self.assertEqual(acct.installation_id, 2)
        self.assertEqual(acct.connect_id, 'c2')

    def test_a_SECOND_github_account_gets_its_own_row(self):
        """D2's data-model half in one assertion. A user may want to connect a second
        GitHub account — under the old `OneToOneField` the second connect overwrote the
        first, so a person with a work and a personal account could only ever reach one
        of them."""
        self._callback(f'code=c&installation_id=1&state={self._state()}')
        with (
            patch(
                'agentbuilder.github_app.oauth_exchange', return_value={'access_token': 'ghu_home'}
            ),
            patch(
                'agentbuilder.github_app.authenticated_user',
                return_value={'login': 'ash-personal', 'type': 'User'},
            ),
        ):
            self.client.get(
                f'{BASE}/github/oauth/callback/?code=c&installation_id=2'
                f'&state={self._state(connect_id="c2")}'
            )
        rows = GitHubAccount.objects.filter(user=self.user).order_by('account_login')
        self.assertEqual([r.account_login for r in rows], ['ash-personal', 'octocat'])
        self.assertEqual([r.token for r in rows], ['ghu_home', 'ghu_new'])
        self.assertEqual([r.connect_id for r in rows], ['c2', 'c1'])

    def test_the_project_id_rides_back_so_the_wizard_can_resume(self):
        """A FIRST LEG that settles, which is what this claim was always about: the browser
        started at a project and has to land back there. It settles because the grant reaches an
        installation — the ordinary shape for a surface that HAS a project, since a project
        connecting GitHub usually already has the App somewhere.

        `project_id` rides the onward leg too, and that is pinned in `InstallChainTests`; what is
        pinned here is the arrival."""
        resp = self._callback(f'code=c&installation_id=77&state={self._state(project_id=9)}')
        self.assertIn('project_id=9', resp['Location'])
        self.assertIn('github=connected', resp['Location'])

    def test_a_failed_user_lookup_keeps_the_grant_github_just_made(self):
        """A SECOND-LEG state, named: the claim is about the ROW (the grant survives a `/user`
        that would not answer), and the second leg is where that row is final. On a first leg
        the same empty probe chains onward, which is `InstallChainTests`' subject, not this
        one's."""
        resp = self._callback(
            f'code=c&state={self._state(chained=True)}', who={'side_effect': RuntimeError('502')}
        )
        self.assertIn('github=connected', resp['Location'])
        acct = GitHubAccount.objects.get(user=self.user)
        self.assertEqual(acct.token, 'ghu_new')
        self.assertEqual(acct.account_login, '')

    # --- the installation, which authorize does not send -------------------------

    def test_a_callback_with_no_installation_id_ASKS_which_installation_this_is(self):
        """The price of Connect no longer dead-ending, and the thing that pays it.

        `login/oauth/authorize` answers about a USER: it returns a code and never an
        `installation_id`. So the id the repo listing needs is asked for instead — the same
        `GET /user/installations` the pending re-probe asks — and the case that broke (App
        already installed, authorize completes) lands fully CONNECTED, not half-connected."""
        resp = self._callback(f'code=c&state={self._state()}', installs={'return_value': [4242]})
        self.assertIn('github=connected', resp['Location'])
        acct = GitHubAccount.objects.get(user=self.user)
        self.assertEqual(acct.status, GitHubAccount.Status.CONNECTED)
        self.assertEqual(acct.installation_id, 4242)

    def test_the_redirects_own_installation_id_wins_and_no_probe_is_made(self):
        """The INSTALL path still sends one, and it names the installation that trip just
        produced. Asking again would spend a third party's rate limit to re-derive an answer
        GitHub has already given — and could pick a different one for a user with two."""
        resp = self._callback(
            f'code=c&installation_id=77&state={self._state()}',
            installs={'side_effect': AssertionError('probed despite being told')},
        )
        self.assertIn('github=connected', resp['Location'])
        self.assertEqual(GitHubAccount.objects.get(user=self.user).installation_id, 77)

    def test_a_token_with_NO_installation_anywhere_is_incomplete_not_connected(self):
        """A user who authorized us and has installed the App nowhere: the token works and
        there is nothing to list from. Asserted THROUGH THE LISTING, because `incomplete` is
        not a stored status — it is what use-grant's `_granted` answers for a connected row with no
        installation, and a test that only read the row would pin half the mechanism."""
        self._callback(f'code=c&state={self._state()}')
        acct = GitHubAccount.objects.get(user=self.user)
        self.assertEqual(acct.status, GitHubAccount.Status.CONNECTED)
        self.assertIsNone(acct.installation_id)
        with patch('agentbuilder.github_app.user_installation_ids', return_value=[]):
            body = _use_grant(self, 'c1')
        self.assertEqual(body['status'], 'incomplete')

    def test_a_probe_that_FAILS_keeps_the_grant_github_just_minted(self):
        """A rate limit at callback time must not lose a token GitHub minted seconds ago.
        The row lands `incomplete`, which is re-probed on every later read — so the recovery
        is a page load, not a whole new browser trip.

        A FIRST-LEG STATE, deliberately, and the destination assertion below is now load-bearing
        rather than incidental. "The recovery is a page load" is only true if a failed probe does
        not chain: `_installation_for` collapses "probed empty" and "probe failed" into one
        `None`, and a chain reading that collapsed answer would send a user who already has the
        App to `select_target` for an account that already has it — github.com's settings page,
        no redirect back, the dead end the whole change exists to remove. `probe_ok` keeps this
        one leg long. `InstallChainTests` states the same claim from the chain's side."""
        resp = self._callback(
            f'code=c&state={self._state()}', installs={'side_effect': RuntimeError('429')}
        )
        self.assertIn('github=connected', resp['Location'])
        self.assertNotIn('github.com', resp['Location'])
        acct = GitHubAccount.objects.get(user=self.user)
        self.assertEqual(acct.token, 'ghu_new')
        self.assertIsNone(acct.installation_id)

    # --- pending: the state most likely to be got wrong --------------------------

    def test_org_request_is_pending_with_no_token(self):
        resp = self._callback(f'setup_action=request&state={self._state()}')
        self.assertIn('github=pending', resp['Location'])
        self.assertNotIn('github=connected', resp['Location'])
        acct = GitHubAccount.objects.get(user=self.user)
        self.assertEqual(acct.status, GitHubAccount.Status.PENDING)
        self.assertIsNone(acct.token_enc)
        self.assertEqual(acct.token, '')
        self.assertIsNone(acct.installation_id)

    def test_org_request_keeps_the_user_token_so_the_wait_can_be_checked(self):
        """WHY A PENDING ROW HOLDS A TOKEN AT ALL. use-grant re-probes a pending
        grant (`GET /user/installations`) so an admin's approval is actually noticed — and
        that probe needs a credential. GitHub does send `code` alongside
        `setup_action=request` when the App asks for user authorization during install, so
        throwing it away was throwing away the only way to ever answer *"has it been
        approved yet?"*.

        Still PENDING, and that is the point: a token proves who the user is, not that an
        installation exists."""
        resp = self._callback(f'code=c&setup_action=request&state={self._state()}')
        self.assertIn('github=pending', resp['Location'])
        acct = GitHubAccount.objects.get(user=self.user)
        self.assertEqual(acct.status, GitHubAccount.Status.PENDING)
        self.assertEqual(acct.token, 'ghu_new')
        self.assertNotIn(b'ghu_new', bytes(acct.token_enc))
        self.assertIsNone(acct.installation_id)

    def test_org_request_with_an_unusable_code_is_still_pending(self):
        """The exchange is best-effort here: the install request is real whatever GitHub
        says about the code, and refusing the whole callback would lose the record of it."""
        resp = self._callback(
            f'code=c&setup_action=request&state={self._state()}',
            token={'side_effect': RuntimeError('bad_verification_code')},
        )
        self.assertIn('github=pending', resp['Location'])
        acct = GitHubAccount.objects.get(user=self.user)
        self.assertEqual(acct.status, GitHubAccount.Status.PENDING)
        self.assertEqual(acct.token, '')

    def test_org_request_does_not_revoke_an_identity_already_connected(self):
        """Asking an admin for an org install is not a revocation of the personal grant the
        user already made. It cannot even reach that row now: GitHub names nobody in this
        redirect, so the wait lands on the ONE unnamed grant and `@octocat` is a different
        record entirely — the separation the multi-account key buys for free."""
        self._callback(f'code=c&state={self._state()}')
        resp = self._callback(f'setup_action=request&state={self._state(connect_id="c2")}')
        self.assertIn('github=pending', resp['Location'])
        named = GitHubAccount.objects.get(user=self.user, account_login='octocat')
        self.assertEqual(named.status, GitHubAccount.Status.CONNECTED)
        self.assertEqual(named.token, 'ghu_new')
        waiting = GitHubAccount.objects.get(user=self.user, account_login='')
        self.assertEqual(waiting.status, GitHubAccount.Status.PENDING)
        self.assertEqual(waiting.connect_id, 'c2')

    # --- the desktop bounce (plan §6 slice 5, risk C-5) --------------------------

    def test_a_desktop_flow_lands_in_the_APP_not_on_the_web_page(self):
        """The defect this exists for: connecting FROM THE DESKTOP APP, approving in the
        system browser, and the callback dropping the user on the web app — the app never
        came forward and never learned the grant happened.

        A GitHub App callback cannot target an ephemeral localhost port, so the cloud
        completes it and hands the browser to /open, which fires `varic://open`. The
        interstitial is the only hand-off there is; forwarding the scheme from here would
        put a second copy of it in a second place."""
        state = self._state(project_id=7, desktop=True)
        resp = self._callback(f'code=c&installation_id=77&state={state}')
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp['Location'], 'https://uat.varic.ai/open')
        self.assertEqual(GitHubAccount.objects.get(user=self.user).token, 'ghu_new')

    def test_the_desktop_bounce_names_NO_project_even_when_the_flow_has_one(self):
        """It used to say `twin=7`, and that was the bug: a named return reloads or dismisses
        the app's cloud view, which is the page holding this trip's `connect_id` — so the grant
        landed and the surface that asked for it was gone. A bare `varic://open` only brings the
        window forward, and the page's own poll reads the grant.

        Neither spelling may come back. `project_id` was never right either: it is a CLOUD id,
        and the desktop's local ids count from 1 too (apps/desktop/lib/deeplink.js)."""
        resp = self._callback(
            f'code=c&installation_id=77&state={self._state(project_id=7, desktop=True)}'
        )
        self.assertNotIn('twin', resp['Location'])
        self.assertNotIn('project_id', resp['Location'])

    def test_the_wizard_case_has_no_project_so_it_only_brings_the_app_FORWARD(self):
        """The create wizard connects before any project exists. There is nothing to name,
        and `twin=None` would be a link to a project that is not there — so /open is asked
        for bare, and a bare `varic://open` still surfaces the window.

        WHICH LEG THIS IS MATTERS HERE MORE THAN ANYWHERE, because this is the create-wizard
        journey R396 is written about. The bounce happens on the SETTLED leg, and a wizard user
        who has the App already settles on the first one — which is the state below. A wizard
        user who does NOT have it settles on the second, after the chained install page: the app
        stays back until that leg comes home, and abandoning the install page means it never
        does. That is a real state, named in R396, and it is the deadline read's job, not this
        callback's.

        For one day this assertion silently pinned the second leg, because the shared `_state`
        defaulted `chained=True` — the journey moved and nothing went red."""
        resp = self._callback(f'code=c&installation_id=77&state={self._state(desktop=True)}')
        self.assertEqual(resp['Location'], 'https://uat.varic.ai/open')

    def test_a_pending_org_request_bounces_too_because_it_is_a_settled_answer(self):
        """An admin-approval wait is the END of this round trip, not a failure of it. The
        app has to come forward to say so — leaving the user in the browser is the same
        "did anything happen?" the bounce exists to end."""
        resp = self._callback(
            f'setup_action=request&state={self._state(project_id=7, desktop=True)}'
        )
        self.assertEqual(resp['Location'], 'https://uat.varic.ai/open')
        self.assertEqual(
            GitHubAccount.objects.get(user=self.user).status, GitHubAccount.Status.PENDING
        )

    def test_a_desktop_FAILURE_stays_in_the_browser_where_the_reason_can_be_read(self):
        """`?github=error&reason=` is the web page's vocabulary and the deep-link parser
        drops both keys (they are not on its allowlist), so bouncing a failure into the app
        would surface a window that says nothing while the browser sits on "Opening varic…".
        The reason is worth more than the hand-off here.

        ON `/github/return`, NOT THE PROJECTS PAGE. This browser is the SYSTEM one, and
        `/devtools/projects` sits behind the desktop gate there: it folds into `/get-varic`
        and the reason is dropped on the way, which is an error nobody gets to read."""
        resp = self._callback(
            f'code=c&state={self._state(project_id=7, desktop=True)}',
            token={'side_effect': RuntimeError('boom')},
        )
        self.assertEqual(
            resp['Location'],
            'https://uat.varic.ai/github/return?github=error&reason=exchange_failed',
        )

    def test_the_web_flow_is_untouched_by_THE_DESKTOP_BOUNCE(self):
        """The "any of this" is the desktop hand-off above — no `/open`, no `twin`, just the web
        app's own success URL. RENAMED because the wider claim stopped being true on
        2026-09-21: the chain touches the web flow and the desktop flow identically, and a name
        promising otherwise is the kind a reader trusts instead of checking.

        Both legs are asserted, so nobody has to guess which one this is. A web grant that
        reaches an installation lands on the web page; one that reaches nothing goes on to
        github.com first and lands there on the way back."""
        resp = self._callback(f'code=c&installation_id=77&state={self._state(project_id=7)}')
        self.assertEqual(
            resp['Location'],
            'https://uat.varic.ai/devtools/projects?github=connected&project_id=7',
        )
        onward = self._callback(f'code=c&state={self._state(project_id=7)}')
        self.assertIn('github.com/apps/varic-dev/installations/select_target', onward['Location'])
        self.assertNotIn('/open', onward['Location'])

    # --- the refusals ------------------------------------------------------------

    def test_a_tampered_state_is_rejected(self):
        forged = self._state()[:-4] + 'aaaa'
        resp = self._callback(f'code=c&state={forged}')
        self.assertIn('github=error', resp['Location'])
        self.assertIn('reason=bad_state', resp['Location'])
        self.assertFalse(GitHubAccount.objects.exists())

    def test_an_expired_state_is_rejected(self):
        resp = self._callback(f'code=c&state={self._state(age=1000)}')  # window is 900s
        self.assertIn('reason=expired_state', resp['Location'])
        self.assertFalse(GitHubAccount.objects.exists())

    def test_another_logged_in_user_cannot_complete_someone_elses_flow(self):
        state = self._state()  # minted for self.user
        self.client.force_login(self.mallory)
        resp = self._callback(f'code=c&state={state}')
        self.assertIn('reason=not_the_initiator', resp['Location'])
        self.assertFalse(GitHubAccount.objects.exists())

    def test_an_anonymous_callback_cannot_complete_a_flow(self):
        state = self._state()
        self.client.logout()
        resp = self._callback(f'code=c&state={state}')
        self.assertIn('reason=not_the_initiator', resp['Location'])
        self.assertFalse(GitHubAccount.objects.exists())

    def test_every_refusal_names_a_reason(self):
        cases = {
            'error=access_denied': 'github_denied',
            'code=c': 'missing_state',
            f'state={self._state()}': 'missing_code',
        }
        for query, reason in cases.items():
            with self.subTest(reason=reason):
                resp = self.client.get(f'{BASE}/github/oauth/callback/?{query}')
                self.assertEqual(resp.status_code, 302)
                self.assertIn(f'reason={reason}', resp['Location'])
        self.assertFalse(GitHubAccount.objects.exists())

    def test_an_exchange_failure_redirects_rather_than_500s(self):
        resp = self._callback(
            f'code=c&state={self._state()}', token={'side_effect': RuntimeError('bad_verification')}
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn('reason=exchange_failed', resp['Location'])
        self.assertFalse(GitHubAccount.objects.exists())

    def test_a_network_error_redirects_rather_than_500s(self):
        import requests

        resp = self._callback(
            f'code=c&state={self._state()}', token={'side_effect': requests.ConnectionError('boom')}
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn('reason=exchange_failed', resp['Location'])

    def test_a_junk_installation_id_does_not_500(self):
        """A non-numeric id is not an id, so it falls through to the probe like an absent one
        — which here finds nothing (the helper's default). Connected, listing nothing, which
        `_granted` serves as `incomplete`.

        SECOND LEG, named: the claim is "junk in, no 500", and on a first leg that same empty
        probe would chain to the install page — a destination this test has nothing to say
        about."""
        resp = self._callback(f'code=c&installation_id=abc&state={self._state(chained=True)}')
        self.assertIn('github=connected', resp['Location'])
        self.assertIsNone(GitHubAccount.objects.get(user=self.user).installation_id)


def _use_grant(case, connect_id):
    """What use-grant answers for the grant a round trip produced: 409 names what it waits on."""
    from devtools.factories import workspace_for

    ws = workspace_for(case.user)
    resp = case.client.post(
        f'{BASE}/code-hosts/github/use-grant/',
        {'workspace_id': ws.id, 'connect_id': connect_id},
        content_type='application/json',
    )
    case.assertEqual(resp.status_code, 409)
    return resp.json()
