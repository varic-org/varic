"""The one route that copies a GitHub grant's token off this box.

    infra/scripts/backend_tests.sh devtools.tests.test_github_token_export

WHY IT EXISTS AT ALL. "Connect GitHub" produces a CLOUD record (`GitHubAccount`, Fernet at
rest) and a LOCAL desktop project's runner resolves credentials from the orchestrator's sqlite
on the user's own machine. So for a local project the grant has to cross once, or the button
can only refuse. `docs/private/CONNECT_GITHUB_PLAN.md` risk R-4 names the shape: the cloud brokers, the
desktop seals, and nothing plaintext lands in the local `connections` table.

WHAT THIS FILE ASSERTS IS THE NARROWING, not the happy path. A route that hands over a live
push credential is only as good as the question it refuses to answer, so every test here is a
refusal except one — and the one is there to prove the refusals are not vacuous.

Its own module rather than more of the `agentbuilder.tests.test_github_*` family: those are about a
grant's LIFECYCLE (start, callback, listing, link, disconnect). This is about who may read the
secret, which is the question a security review comes looking for.
"""

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from devtools.models import GitHubAccount

URL = '/api/devtools/github/token/'
TOKEN = 'ghu_a_real_looking_user_to_server_token'


class GitHubTokenExportTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.other = get_user_model().objects.create_user(username='someone', password='pw')
        self.client = Client()
        self.client.force_login(self.user)
        self.grant = self._grant(self.user, 'octocat', TOKEN, 'c-mine')

    def _grant(self, user, login, token, connect_id, status=GitHubAccount.Status.CONNECTED):
        acct = GitHubAccount(user=user, account_login=login, connect_id=connect_id, status=status)
        acct.token = token
        acct.save()
        return acct

    # ── the one answer it gives ──────────────────────────────────────────────

    def test_the_grant_the_caller_names_comes_back_with_its_login(self):
        """`account_login` rides along so the shell knows WHOSE grant it sealed without a
        second call — a login read from a different request could describe a different
        grant."""
        r = self.client.get(URL, {'connect_id': 'c-mine'})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json(), {'token': TOKEN, 'account_login': 'octocat'})

    def test_the_response_is_never_cached(self):
        """`runner_credentials`' rule, and this is the same kind of route: a proxy or a
        browser keeping a copy of a live push credential is a copy nobody can revoke."""
        r = self.client.get(URL, {'connect_id': 'c-mine'})
        self.assertEqual(r['Cache-Control'], 'no-store')

    # ── every refusal ────────────────────────────────────────────────────────

    def test_another_users_grant_is_a_404_even_with_the_right_id(self):
        """THE ONE THAT MATTERS. `connect_id` travels through a browser, so a guessed or
        leaked one must never name somebody else's identity. 404 rather than 403: the same
        distinguishable-refusal rule every `get_owned_project_or_404` applies."""
        self._grant(self.other, 'stranger', 'ghu_not_yours', 'c-theirs')
        r = self.client.get(URL, {'connect_id': 'c-theirs'})
        self.assertEqual(r.status_code, 404)
        self.assertNotIn(b'ghu_not_yours', r.content)

    def test_naming_no_grant_is_a_404_and_never_the_users_own_account(self):
        """A blank id must NOT resolve to "whatever this user has connected". With several
        grants per person (D2) that is a coin toss, and it would make the route answerable
        by anyone holding only a session — which is exactly what the narrowing removes."""
        for params in ({}, {'connect_id': ''}):
            with self.subTest(params=params):
                r = self.client.get(URL, params)
                self.assertEqual(r.status_code, 404)
                self.assertNotIn(TOKEN.encode(), r.content)

    def test_an_unknown_id_is_a_404(self):
        r = self.client.get(URL, {'connect_id': 'c-nope'})
        self.assertEqual(r.status_code, 404)

    def test_a_grant_with_no_token_yet_is_a_404_rather_than_a_blank_string(self):
        """A `setup_action=request` that carried no code leaves a real row holding nothing.
        A 200 with `token: ''` would have the shell seal a blank, report success, and leave
        the project reading Connected with no credential behind it."""
        self._grant(self.user, 'pending-org', '', 'c-empty', GitHubAccount.Status.PENDING)
        r = self.client.get(URL, {'connect_id': 'c-empty'})
        self.assertEqual(r.status_code, 404)

    def test_a_pending_grant_that_DOES_hold_a_token_is_served(self):
        """Deliberate, and the counterpart to the test above. GitHub mints a user token
        alongside `setup_action=request`, the desktop seals exactly what the cloud would
        spend, and what a grant can DO is decided in one place (`_granted`) rather than
        re-litigated by every reader."""
        self._grant(self.user, 'org-wait', 'ghu_pending', 'c-wait', GitHubAccount.Status.PENDING)
        r = self.client.get(URL, {'connect_id': 'c-wait'})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['token'], 'ghu_pending')

    def test_an_anonymous_caller_gets_nothing(self):
        anon = Client()
        r = anon.get(URL, {'connect_id': 'c-mine'})
        self.assertIn(r.status_code, (401, 403))
        self.assertNotIn(TOKEN.encode(), r.content)
