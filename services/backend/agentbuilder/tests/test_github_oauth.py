"""Connect GitHub, slice 1a: the START of the round trip, and the token property.

    infra/scripts/backend_tests.sh agentbuilder.tests.test_github_oauth

WHICH URL `Connect GitHub` OPENS IS THE SUBJECT HERE, and it is a subject because getting
it wrong is silent. Install and authorize are two different github.com endpoints:
`/apps/<slug>/installations/new` installs the App and dead-ends with a `Configure` link
when there is nothing left to install; `login/oauth/authorize` authorizes a USER and always
answers with a code. Connect pointed at the first one, so it dead-ended: pressing it did
nothing at all, with no error anywhere, on either side.

THAT DEAD END HAS NOW BEEN FIXED TWICE, which is why the subject is still here. The second
attempt moved Connect to `installations/select_target`, which strands an already-installed
account on GitHub's settings page in the same silent way. The third splits the two endpoints by
JOB: Connect is the identity door (`login/oauth/authorize`, which always redirects back), and
the repository grant is `install_url`, which the callback chains to on its own when a fresh
token reaches nothing. Read the docstring on the first test before changing any of it.

What the round trip WRITES is `test_github_oauth_callback.py`, which is the other half of
this module and shares its fixtures by importing them.

Hermetic — every github.com call is patched at the `github_app` seam.
"""

from urllib.parse import parse_qs, urlparse

from django.contrib.auth import get_user_model
from django.core import signing
from django.test import Client, TestCase, override_settings

from devtools.models import GitHubAccount

BASE = '/api/agent/workflow'
_CFG = dict(
    GITHUB_APP_SLUG='varic-dev',
    GITHUB_CLIENT_ID='cid',
    GITHUB_CLIENT_SECRET='csec',
    GITHUB_OAUTH_REDIRECT_URI='https://uat.varic.ai/cb/',
    GITHUB_OAUTH_SUCCESS_URL='https://uat.varic.ai/devtools/projects',
)
_TOKEN_RESP = {'access_token': 'ghu_new', 'token_type': 'bearer', 'scope': ''}
_USER_RESP = {'login': 'octocat', 'type': 'User'}


def _state_in(url):
    """The state as GitHub will hand it back — url-decoded out of the consent URL."""
    return parse_qs(urlparse(url).query)['state'][0]


class OAuthStartTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.client = Client()
        self.client.force_login(self.user)

    @override_settings(**_CFG)
    def test_connect_opens_the_door_that_always_answers_and_the_install_url_stays_beside_it(self):
        """THE REGRESSION THIS SUITE EXISTS TO STOP COMING BACK SILENTLY, three times over.

        Three doors have been tried, and the first two failed in the app, to a real user:

        `installations/new` — with the App already installed GitHub has nothing to install,
        so it renders the existing installation with a `Configure` link. No consent screen,
        no `code`, no callback, no error. *"we reach dead end.. on click of it nothing
        happen"*.

        `login/oauth/authorize` — decides only WHO YOU ARE. An already-authorized user is
        shown no screen at all: it round-trips and returns the same identity. Reaching a
        DIFFERENT ORGANISATION through it is impossible — clicking Connect GitHub goes to
        GitHub and comes straight back, correct behaviour for that endpoint and useless
        for the job.

        `installations/select_target` is the one page that lists every account and org the
        user may install on, whether or not one already has it, and — with user
        authorization during installation ON — still answers with a `code`. Assert in both
        directions: the right door, and provably neither of the two that strand a user.

        ── THIRD TURN, 2026-09-21. The paragraph above is kept whole because it is the record
        of what was believed, and the sentence that convicts it is already in it: *"clicking
        Connect GitHub goes to GitHub and comes straight back"* was written as the FAILURE of
        authorize. It is the success path. One press, connected, no browser to wait on.

        `select_target` shipped and failed one step later than `installations/new` did: with
        the App already installed on the account being picked, GitHub renders the
        installation's SETTINGS page and never redirects back either. The poll spends its full
        three minutes and the row reads `abandoned`. The maintainer hit it in the shipped app,
        twice.

        So the doors are split by JOB rather than by capability. Connect is the IDENTITY door
        and must always answer, which only `login/oauth/authorize` does. The repository grant
        is `install_url`, reached by two controls that say so ("Choose repositories", "Add
        another organization…") and — for a first connect — by the callback chaining to it
        automatically once a token exists (`test_github_oauth_callback.py`). What this test now
        pins is that split: the door that answers is the one Connect opens, the door that
        grants is still handed over beside it, and the door that dead-ends on `Configure` is
        still nowhere."""
        resp = self.client.get(f'{BASE}/github/oauth/start/')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        url = body['url']
        self.assertIn('github.com/login/oauth/authorize', url)
        # `installations/new` is still a real regression to guard: it is the door that renders
        # `Configure` and returns nothing, and neither of the two live URLs may become it.
        self.assertNotIn('installations/new', url)
        self.assertNotIn('installations/new', body['install_url'])
        # The repository grant is not gone, it is BESIDE the identity door, under one state.
        self.assertIn('github.com/apps/varic-dev/installations/select_target', body['install_url'])
        self.assertEqual(_state_in(url), _state_in(body['install_url']))
        self.assertIn('state=', url)
        # The `connect_id` HANDED TO THE CALLER is the one signed into the state — that
        # coupling is the whole mechanism: the surface holds it across the browser trip and
        # the callback stamps it on the row, so "which grant did I just make" is answerable.
        self.assertEqual(
            signing.loads(_state_in(url), salt='github-oauth'),
            {
                'user_id': self.user.id,
                'project_id': None,
                'desktop': False,
                'handoff': False,
                'connect_id': body['connect_id'],
                # The first leg, always. Only the callback mints a chained state.
                'chained': False,
            },
        )
        self.assertEqual(len(body['connect_id']), 32)

    @override_settings(**_CFG)
    def test_url_and_authorize_url_are_the_SAME_door_and_that_is_the_point(self):
        """Two names for one thing, and it replaces a worse collision.

        Before this change `url` was byte-identical to `install_url` — two names for two
        DIFFERENT jobs, which is how the authorize door sat in every start response for twelve
        days with no frontend file reading it. `url` and `authorize_url` colliding is the same
        shape with the opposite consequence: the two names now MEAN the same thing.

        `url` is kept rather than dropped because the cloud backend, the web bundle and the
        desktop OTA bundle are three separate deploys. Every already-installed desktop app goes
        on reading `urls['url']` until it takes a new bundle, and that read must be the fixed
        door, not the broken one."""
        body = self.client.get(f'{BASE}/github/oauth/start/').json()
        self.assertEqual(body['url'], body['authorize_url'])
        self.assertNotEqual(body['url'], body['install_url'])
        self.assertEqual(sorted(body), ['authorize_url', 'connect_id', 'install_url', 'url'])

    @override_settings(**_CFG)
    def test_start_also_hands_over_the_INSTALL_url_under_the_same_state(self):
        """The install page is still needed — it is the only place on github.com that grants
        repository access, and therefore the only exit from `incomplete`. It is a SECOND URL
        rather than a fork of the first, and it shares the state and the `connect_id`, so an
        install started from an `incomplete` row completes on the same callback and lands on
        the same grant."""
        body = self.client.get(f'{BASE}/github/oauth/start/').json()
        self.assertIn('github.com/apps/varic-dev/installations/select_target', body['install_url'])
        self.assertEqual(_state_in(body['install_url']), _state_in(body['url']))

    @override_settings(**_CFG)
    def test_every_start_mints_a_NEW_connect_id(self):
        """Two presses are two round trips, and each has to be able to name the grant IT
        produced — a reused id would let a stale surface claim a newer connect's account."""
        first = self.client.get(f'{BASE}/github/oauth/start/').json()['connect_id']
        second = self.client.get(f'{BASE}/github/oauth/start/').json()['connect_id']
        self.assertNotEqual(first, second)

    @override_settings(**_CFG)
    def test_start_never_short_circuits_an_account_that_already_connected(self):
        """D2's second half, and it is a REFUSAL TO OPTIMISE. GitHub's own account picker is
        the only place a person can choose which account they mean, so reusing an existing
        grant because one exists would make a second GitHub account permanently unreachable —
        *"what if user want to connect other github account"*. Every press is a full trip.

        The VEHICLE changed on 2026-09-21 and the CLAIM did not: this route still looks at
        nothing, still mints a fresh `connect_id`, and still returns a URL that goes all the way
        to github.com and back. Only which door it names moved. D2's multi-account half is
        served by the DATA MODEL — `uniq_github_account_per_user` on `GitHubAccount`, which lets
        a second account land beside the first — and never by the door, which is why changing
        the door cannot reopen it."""
        acct = GitHubAccount(
            user=self.user,
            status=GitHubAccount.Status.CONNECTED,
            installation_id=77,
            account_login='octocat',
        )
        acct.token = 'ghu_existing'
        acct.save()
        resp = self.client.get(f'{BASE}/github/oauth/start/')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        # Still the FULL TRIP: a real door on github.com, and a new id for the grant it will
        # produce. An existing grant must not quietly turn Connect into a no-op that re-serves
        # the account this user happens to have.
        self.assertIn('github.com/login/oauth/authorize', body['url'])
        self.assertNotEqual(body['connect_id'], acct.connect_id)
        self.assertEqual(len(body['connect_id']), 32)
        # And the refusal to optimise is structural, not merely unexercised: there is no branch
        # here to take, because the route never reads the table at all.
        import inspect

        from agentbuilder.api_workflow_github_oauth import github_oauth_start

        self.assertNotIn('GitHubAccount', inspect.getsource(github_oauth_start))

    @override_settings(**_CFG)
    def test_start_carries_an_optional_project_id_for_the_return_trip(self):
        resp = self.client.get(f'{BASE}/github/oauth/start/?project_id=42')
        state = _state_in(resp.json()['url'])
        self.assertEqual(signing.loads(state, salt='github-oauth')['project_id'], 42)

    @override_settings(**_CFG)
    def test_the_desktop_flag_is_SIGNED_IN_not_echoed_from_the_browser(self):
        """`desktop=1` is sent by the hosted page inside the desktop app's cloud view, and the
        callback must be able to trust it — so it is signed into the state, alongside the user,
        rather than read off the callback's own query where anyone could put it."""
        body = self.client.get(f'{BASE}/github/oauth/start/?desktop=1&project_id=9').json()
        self.assertEqual(
            signing.loads(_state_in(body['url']), salt='github-oauth'),
            {
                'user_id': self.user.id,
                'project_id': 9,
                'desktop': True,
                'handoff': False,
                'connect_id': body['connect_id'],
                'chained': False,
            },
        )

    @override_settings(GITHUB_CLIENT_ID='', GITHUB_CLIENT_SECRET='')
    def test_unconfigured_is_503(self):
        self.assertEqual(self.client.get(f'{BASE}/github/oauth/start/').status_code, 503)

    @override_settings(GITHUB_CLIENT_ID='cid', GITHUB_CLIENT_SECRET='')
    def test_half_configured_is_also_503(self):
        """A client id with no secret cannot complete an exchange — offering the button
        would send the user to github.com to be bounced back with `exchange_failed`."""
        self.assertEqual(self.client.get(f'{BASE}/github/oauth/start/').status_code, 503)

    @override_settings(**{**_CFG, 'GITHUB_APP_SLUG': ''})
    def test_a_blank_app_slug_is_503_rather_than_a_url_that_404s(self):
        """NOT because the button would 404 — it would not. Connect opens `authorize_url`, which
        needs only `client_id` and works perfectly on a box with no slug at all. The 503 is about
        `install_url`, handed over in this same response: `settings.py` defaults the slug to '',
        which builds `https://github.com/apps//installations/select_target`, a URL that looks
        right in a log line, opens, and 404s. That URL is where the callback chains every first
        connect and the only door out of `incomplete`, so letting the press through would mint
        identities that can never reach a repository — each failing later, somewhere else,
        reading as "GitHub is broken" rather than as "this box is unconfigured".

        It has been wrong in production for a subtler reason than being blank: the slug was once
        checked against the org name BY LENGTH, and `varic-uat` and `varic-org` are both nine
        characters. `.env.example` marks it REQUIRED, because a fresh clone that leaves it as
        shipped lands on exactly this 503."""
        self.assertEqual(self.client.get(f'{BASE}/github/oauth/start/').status_code, 503)

    def test_start_requires_a_session(self):
        self.client.logout()
        self.assertEqual(self.client.get(f'{BASE}/github/oauth/start/').status_code, 401)


class TokenPropertyTests(TestCase):
    """The token follows `Connection.secret_config`: encrypted at rest, decrypted on
    access, never cached in the clear, and a failed decrypt degrades to empty rather
    than raising into a request."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(username='dev', password='pw')

    def test_round_trip_through_the_property(self):
        acct = GitHubAccount.objects.create(user=self.user)
        acct.token = 'ghu_secret'
        acct.save()
        self.assertEqual(GitHubAccount.objects.get(pk=acct.pk).token, 'ghu_secret')

    def test_no_token_reads_empty(self):
        self.assertEqual(GitHubAccount.objects.create(user=self.user).token, '')

    def test_setting_empty_clears_the_ciphertext(self):
        acct = GitHubAccount.objects.create(user=self.user)
        acct.token = 'ghu_secret'
        acct.token = ''
        self.assertIsNone(acct.token_enc)

    def test_undecryptable_bytes_degrade_to_empty(self):
        acct = GitHubAccount.objects.create(user=self.user, token_enc=b'not-a-fernet-token')
        self.assertEqual(acct.token, '')
