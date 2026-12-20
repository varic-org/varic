"""Connect GitHub, slice 1c: the callback CHAINING on to the install page.

    infra/scripts/backend_tests.sh agentbuilder.tests.test_github_oauth_chain

The third sibling of `test_github_oauth.py` (the start) and `test_github_oauth_callback.py`
(what the round trip writes), splitting off for the ceiling rather than for a new subject —
the harness and the fixtures are imported from the callback half, not restated.

ONE SUBJECT: what happens when the token that just landed reaches no installation. That is
the ordinary shape of a first connect now that `Connect GitHub` opens the authorize door,
and it is the difference between one press and a person hunting for a second button.
"""

from unittest.mock import patch

from django.core import signing
from django.test import TestCase, override_settings

from devtools.models import GitHubAccount

from .test_github_oauth import _CFG, BASE, _state_in
from .test_github_oauth_callback import _CallbackHarness


@override_settings(**_CFG)
class InstallChainTests(_CallbackHarness, TestCase):
    """THE SECOND LEG — identity first, the repository grant second, on ONE press.

    `Connect GitHub` opens `login/oauth/authorize` now, because that is the only door that
    always redirects back. It grants no repositories, so a first-time connect lands with a
    working token and no installation: `incomplete`, and a second button to go and find. The
    callback is the first moment a token exists AND it already computes the predicate —
    `_installation_for` is literally *"does this token reach any installation"* — so it chains
    onward to the install page for the cost of one `if` and no extra github.com calls.

    THE TERMINATION IS THE PART TO GET RIGHT, and it takes TWO guards, not one.

      `chained` bounds the LOOP. The install page can honestly end with nothing installed —
      the user closes it, or picks nothing — so an empty probe on the way back must be a final
      answer, not another trip. The flag is signed and spendable once.

      `probe_ok` keeps the FIRST hop from being wrong. `_installation_for` collapses "probed
      and found nothing" with "the probe failed" into one `None` (right for the row it writes,
      wrong for a decision about where to send a browser), so a chain reading that collapsed
      answer would fire on a 429 — and send a user who ALREADY HAS the App to `select_target`
      for an account that already has it, which is github.com's installation settings page and
      no redirect back. That is the dead end this module exists to remove, re-entered through a
      transient outage. Before the chain that outage ended at `incomplete`, which self-heals on
      the next page load; it still does.
    """

    def _onward(self, resp):
        return signing.loads(_state_in(resp['Location']), salt='github-oauth')

    def test_a_token_that_reaches_NOTHING_is_sent_on_to_the_install_page(self):
        resp = self._callback(f'code=c&state={self._state(chained=False)}')
        self.assertEqual(resp.status_code, 302)
        self.assertIn('github.com/apps/varic-dev/installations/select_target', resp['Location'])
        # The grant is already WRITTEN. The chain is a second destination, never a second
        # write — a user who closes the install page keeps the identity they just granted.
        acct = GitHubAccount.objects.get(user=self.user)
        self.assertEqual(acct.status, GitHubAccount.Status.CONNECTED)
        self.assertEqual(acct.token, 'ghu_new')
        self.assertIsNone(acct.installation_id)

    def test_an_installation_that_WAS_found_does_not_chain(self):
        """Nothing to grant: this grant already reaches repositories."""
        resp = self._callback(f'code=c&installation_id=77&state={self._state(chained=False)}')
        self.assertIn('github=connected', resp['Location'])

    def test_the_onward_state_is_RE_SIGNED_and_carries_the_same_grant(self):
        """Same identity, same return trip, same `connect_id` — one grant across both legs. A
        second id would be a second identity to every surface holding one."""
        state = self._state(chained=False, project_id=7, desktop=True, connect_id='c9')
        payload = self._onward(self._callback(f'code=c&state={state}'))
        self.assertEqual(
            payload,
            {
                'user_id': self.user.id,
                'project_id': 7,
                'desktop': True,
                'handoff': False,
                'connect_id': 'c9',
                'chained': True,
            },
        )

    def test_the_onward_state_RESETS_THE_CLOCK_rather_than_reusing_the_old_one(self):
        """`max_age` is 900s from `start`, and the user has already spent part of it on the
        consent screen — `select_target` is exactly where a person stops to read which account
        they are picking. A state minted 14 minutes ago would expire on the way back."""
        resp = self._callback(f'code=c&state={self._state(chained=False, age=800)}')
        # Would raise SignatureExpired if the old timestamp had been carried across.
        signing.loads(_state_in(resp['Location']), salt='github-oauth', max_age=60)

    def test_a_chained_callback_that_probes_EMPTY_AGAIN_does_not_chain_twice(self):
        """The whole of the termination guard. The second leg can honestly end with nothing
        installed — the user closed the page, or picked no repositories — and that answer is
        final, not another trip."""
        resp = self._callback(f'code=c&state={self._state(chained=True)}')
        self.assertIn('github=connected', resp['Location'])
        self.assertNotIn('select_target', resp['Location'])

    def test_a_FAILED_probe_does_not_chain_AT_ALL(self):
        """THE OUTAGE CASE, and the answer is zero hops, not one.

        `_installation_for` answers `None` for a failed probe exactly as it does for an empty
        one, and a predicate reading only that `None` chains on both. The scenario that breaks:
        a user who already has the App on `@acme` presses Connect, authorize returns a code,
        and `GET /user/installations` hits a 429 — this flow makes its own rate pressure, every
        poll tick being up to nine github.com calls. Chained onward, `select_target` is asked to
        install an App on an account that already has it, so github.com renders that
        installation's SETTINGS page and never redirects back. The user is stranded on the exact
        page the third turn of this design was written to stop reaching.

        Only a KNOWN-empty grant has anything to install. A failed probe knows nothing, so it
        takes the pre-chain exit it always had: `incomplete`, holding the token GitHub minted
        seconds ago, re-probed on the next read. The recovery is a page load, not a browser
        trip."""
        state, hops = self._state(chained=False), 0
        while hops < 5:
            resp = self._callback(
                f'code=c&state={state}', installs={'side_effect': RuntimeError('429')}
            )
            if 'github.com' not in resp['Location']:
                break
            state, hops = _state_in(resp['Location']), hops + 1
        self.assertEqual(hops, 0)
        self.assertIn('github=connected', resp['Location'])
        # And the self-healing row is exactly what it was before the chain existed.
        acct = GitHubAccount.objects.get(user=self.user)
        self.assertEqual(acct.status, GitHubAccount.Status.CONNECTED)
        self.assertEqual(acct.token, 'ghu_new')
        self.assertIsNone(acct.installation_id)

    def test_an_EMPTY_probe_chains_exactly_once_and_then_settles(self):
        """The loop guard, asserted by RUNNING it rather than by reading the flag: follow the
        redirects as a browser would, with every probe answering honestly empty, and it must
        settle after exactly one extra leg. This is the case `chained` is for — a user who
        reaches the install page and installs nothing."""
        state, hops = self._state(chained=False), 0
        while hops < 5:
            resp = self._callback(f'code=c&state={state}')
            if 'github.com' not in resp['Location']:
                break
            state, hops = _state_in(resp['Location']), hops + 1
        self.assertEqual(hops, 1)
        self.assertIn('github=connected', resp['Location'])

    def test_an_org_request_on_the_CHAINED_leg_does_not_steal_the_connect_id(self):
        """TWO ROWS UNDER ONE HANDLE, which only the chain made reachable.

        Leg 1 writes the connected identity — `@octocat`, live token — under `c1`. Leg 2 offers
        `select_target`, the user picks an org they do not administer, and GitHub answers
        `setup_action=request`, whose branch writes a blank-login PENDING row. Stamped with `c1`
        too, that row WINS: `_account_by_connect` is `.first()` under
        `Meta.ordering = ['-created_at']`, so the newest answers. The create wizard has no
        project and therefore no other handle, so it would read `pending` with no login while
        the identity it just connected sat invisible beside it — and `link-repo` would resolve
        to the same empty row.

        Asserted THROUGH THE SURFACE, not through the queryset: what is broken is what the
        wizard sees, and a test that only counted rows would pass on the bug."""
        self._callback(f'code=c&state={self._state(chained=False)}')
        resp = self._callback(f'setup_action=request&state={self._state(chained=True)}')
        self.assertIn('github=pending', resp['Location'])

        rows = GitHubAccount.objects.filter(user=self.user).order_by('account_login')
        self.assertEqual([r.account_login for r in rows], ['', 'octocat'])
        self.assertEqual([r.status for r in rows], ['pending', 'connected'])
        # ONE row answers to the trip's id, and it is the one holding the grant.
        self.assertEqual([r.connect_id for r in rows], ['', 'c1'])

        with patch('agentbuilder.github_app.user_installation_ids', return_value=[]):
            body = self.client.get(f'{BASE}/github/repos/?connect_id=c1').json()
        self.assertEqual(body['account_login'], 'octocat')
        # `incomplete` is a connected row with nothing installed — it has a door on it. The bug
        # served `pending` with no login, which has no door and names nobody.
        self.assertEqual(body['status'], 'incomplete')

    def test_an_org_request_that_is_the_WHOLE_trip_still_keeps_its_connect_id(self):
        """The guard above is narrow on purpose. With no connected row under this id, the
        pending row IS what the round trip produced, and the surface has to be able to find it
        — otherwise "an admin has to approve Varic" would have nowhere to be read."""
        resp = self._callback(f'setup_action=request&state={self._state(chained=False)}')
        self.assertIn('github=pending', resp['Location'])
        acct = GitHubAccount.objects.get(user=self.user)
        self.assertEqual(acct.connect_id, 'c1')
        self.assertEqual(acct.status, GitHubAccount.Status.PENDING)

    def test_the_second_legs_callback_still_does_the_desktop_bounce(self):
        """The chain must not cost the desktop its way home. The install's own redirect lands
        on this same callback carrying the same signed `desktop` and `project_id`."""
        state = self._state(chained=True, project_id=7, desktop=True)
        resp = self._callback(f'code=c&installation_id=77&state={state}')
        # BARE, even with a project: naming one reloads the cloud view that holds this trip's
        # `connect_id` (see `_open_in_app_url`).
        self.assertEqual(resp['Location'], 'https://uat.varic.ai/open')
        self.assertNotIn('twin', resp['Location'])
        self.assertNotIn('project_id', resp['Location'])

    def test_the_WIZARDS_second_leg_brings_the_app_forward_with_a_bare_open(self):
        """THE JOURNEY R396 IS ACTUALLY WRITTEN ABOUT, and until now the one case no test ran.

        Its sibling above uses `project_id=7`, and `test_the_wizard_case_…_FORWARD` in the
        callback suite pins the no-project bounce on a SETTLED FIRST leg — a wizard user who
        already had the App. Neither is the reported journey: a person with no project *and* no
        installation, who therefore chains, reads "where should this be installed", installs,
        and only THEN comes home. That is the leg the desktop window is waiting on, and the one
        whose arrival must be a bare `varic://open` so `webui.js` surfaces the window instead of
        reloading the wizard out from under them.

        Same code path as its sibling (`_open_in_app_url()`), which is why the gap was cheap
        to leave and cheap to close. A journey nothing exercises is a journey nothing protects.
        """
        state = self._state(chained=True, project_id=None, desktop=True)
        resp = self._callback(f'code=c&installation_id=77&state={state}')
        self.assertEqual(resp['Location'], 'https://uat.varic.ai/open')
        self.assertNotIn('twin=', resp['Location'])

    @override_settings(GITHUB_APP_SLUG='')
    def test_a_BLANK_SLUG_falls_through_to_incomplete_instead_of_chaining_to_a_404(self):
        """`install_url('')` builds `https://github.com/apps//installations/select_target`,
        which 404s. `incomplete` is the worse-sounding answer and the better one: it has a
        working door on it. `start` refuses a blank slug outright, but this endpoint is
        auth=None and reached by redirect, so it can be completing a state minted before the
        setting was lost."""
        resp = self._callback(f'code=c&state={self._state(chained=False)}')
        self.assertIn('github=connected', resp['Location'])
        self.assertNotIn('/apps//', resp['Location'])
