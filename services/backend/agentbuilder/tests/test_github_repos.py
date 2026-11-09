"""Connect GitHub, slice 2: what a grant SHOWS — the status, the login, the repositories.

    infra/scripts/backend_tests.sh agentbuilder.tests.test_github_repos

Hermetic — github.com is patched at the `github_app` seam, at whichever depth the case
needs: route behaviour patches `installation_repositories`, while pagination and the 401
drive the real function through a patched `requests.get`, because those two ARE the
function.

EVERY CALL HERE NAMES A GRANT, because since D2 (2026-09-09) no route answers for "the
caller's account" — a user may hold several. This file scopes by `connect_id`, which is the
surface saying *the grant my consent screen just produced*; the OTHER way of naming one, a
project's own connection row, is `test_github_scope.py`, because that is where the
reported bug lived (a project reading "Connected" over a credential it was never given).

THE STATUS IS THE SUBJECT, not the list. An empty `repos` means four different things and a
bare `[]` renders the worst of them for all four, so `pending`, `revoked` and `incomplete`
are each asserted under their own name — and the two that CANNOT ANSWER FOR THEMSELVES
(`pending`, waiting on an org admin, and `incomplete`, waiting on an install) are re-probed
on every read, because nothing pushes either answer to this product.

The WRITE half — linking one repo to one project, and the acceptance test that the runner's
own resolver sees the token — is `test_github_link_repo.py`, which imports this file's `Base`.
"""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from devtools.models import GitHubAccount

BASE = '/api/agent/workflow'
_REPOS = [
    {'full_name': 'octocat/varic', 'private': True},
    {'full_name': 'octocat/blog', 'private': False},
]


def _vendor(full_name, private=False, description=None):
    """A GitHub repository object, thinned to the keys the reader touches.

    `description` is still SENT — GitHub sends it whether or not we want it, and the point of
    the assertions below is that it stops at this seam instead of reaching the picker."""
    return {'full_name': full_name, 'private': private, 'description': description, 'id': 1}


class _Resp:
    def __init__(self, status, payload=None):
        self.status_code = status
        self._payload = payload or {}

    def json(self):
        return self._payload


class Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.client = Client()
        self.client.force_login(self.user)

    def _account(
        self,
        status=GitHubAccount.Status.CONNECTED,
        token='ghu_tok',
        installation=77,
        login='octocat',
        connect_id='c1',
    ):
        # `connect_id` is how a surface says WHICH grant. Every account here gets one so the
        # reads below can name it — the same handle the create wizard holds across its
        # browser trip.
        acct = GitHubAccount(
            user=self.user,
            status=status,
            installation_id=installation,
            account_login=login,
            connect_id=connect_id,
        )
        acct.token = token
        acct.save()
        return acct

    def _get(self, connect='c1'):
        return self.client.get(f'{BASE}/github/repos/?connect_id={connect}')

    def _list(self, repos=None, installations=(77,), **kw):
        """A grant that lists. BOTH halves are patched because a listing is now two questions:
        which installations does this grant reach, and what does each of them grant. The
        default names the one `_account` creates, so a case that does not care about the
        fan-out reads exactly as it did before it existed."""
        with (
            patch(
                'agentbuilder.github_app.user_installation_ids',
                return_value=list(installations),
            ),
            patch(
                'agentbuilder.github_app.installation_repositories',
                **(kw or {'return_value': repos if repos is not None else _REPOS}),
            ),
        ):
            return self._get()


class RepoListing(Base):
    def test_no_account_reads_unset_and_calls_nobody(self):
        with patch('agentbuilder.github_app.installation_repositories') as call:
            resp = self._get()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.json(),
            {'status': 'unset', 'repos': [], 'account_login': '', 'linked_projects': 0},
        )
        call.assert_not_called()

    def test_a_pending_account_lists_nothing_and_says_pending(self):
        """An org install waiting on an admin has no installation and no token. It must
        never read as connected (plan §8 R-1), and it must not read as "no repos" either.

        `account_login` IS EMPTY HERE AND THAT IS THE HONEST ANSWER, not an oversight: the
        `setup_action=request` redirect names nobody (see `GitHubReposOut`), so there is
        nothing stored to serve and the pending sentence stays generic."""
        self._account(status=GitHubAccount.Status.PENDING, token='', installation=None, login='')
        with patch('agentbuilder.github_app.installation_repositories') as call:
            resp = self._get()
        self.assertEqual(
            resp.json(),
            {'status': 'pending', 'repos': [], 'account_login': '', 'linked_projects': 0},
        )
        call.assert_not_called()

    def test_a_revoked_account_stays_revoked_without_asking_github(self):
        self._account(status=GitHubAccount.Status.REVOKED)
        with patch('agentbuilder.github_app.installation_repositories') as call:
            resp = self._get()
        self.assertEqual(
            resp.json(),
            {'status': 'revoked', 'repos': [], 'account_login': 'octocat', 'linked_projects': 0},
        )
        call.assert_not_called()

    def test_connected_serves_the_rows_the_picker_needs(self):
        self._account()
        resp = self._list()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.json(),
            {
                'status': 'connected',
                'account_login': 'octocat',
                'linked_projects': 0,
                'repos': [
                    {'full_name': 'octocat/varic', 'private': True},
                    {'full_name': 'octocat/blog', 'private': False},
                ],
            },
        )

    def test_the_login_is_served_so_the_surface_can_say_WHO_is_connected(self):
        """The designer spec's connected row is `GitHub · @octocat`, and until this
        field existed no surface could render it — `{status, repos}` carried no identity, so
        every sentence degraded to the generic form.

        It is the ROW's stored login, never derived from `repos`: an installation can live on
        an organisation, so the owner of the first repository is a different person from the
        one whose token this is."""
        self._account(login='octocat')
        resp = self._list(repos=[{'full_name': 'acme/api', 'private': True}])
        self.assertEqual(resp.json()['account_login'], 'octocat')

    def test_the_listing_is_asked_for_this_grants_own_token(self):
        """WHICH installations are walked is `test_github_installations.py`'s subject; what
        this pins is that the walk spends THIS grant's token and no other."""
        self._account(token='ghu_mine', installation=4242)
        with (
            patch('agentbuilder.github_app.user_installation_ids', return_value=[4242]) as probe,
            patch('agentbuilder.github_app.installation_repositories', return_value=[]) as call,
        ):
            self._get()
        probe.assert_called_once_with('ghu_mine')
        call.assert_called_once_with('ghu_mine', 4242)

    def test_connected_without_an_installation_id_is_incomplete_not_empty(self):
        """We hold a token and cannot say which installation to list — `connected` with `[]`
        would render as "you granted no repositories", which is false.

        It is the ordinary shape now rather than a junk-id edge: `login/oauth/authorize`
        sends no installation id at all, so any user who authorizes without having installed
        the App anywhere lands exactly here."""
        self._account(installation=None)
        with (
            patch('agentbuilder.github_app.user_installation_ids', return_value=[]),
            patch('agentbuilder.github_app.installation_repositories') as call,
        ):
            resp = self._get()
        self.assertEqual(
            resp.json(),
            {
                'status': 'incomplete',
                'repos': [],
                'account_login': 'octocat',
                'linked_projects': 0,
            },
        )
        call.assert_not_called()

    def test_an_incomplete_grant_RE_ASKS_and_heals_itself_once_the_app_is_installed(self):
        """`incomplete` must not be terminal, for the same reason `pending` must not be: the
        only control it offers sends the user to github.com, and if the install's redirect
        went astray — or the callback's probe hit a rate limit — the row would sit there
        forever under a button that reopens a page with nothing left to install.

        So every read re-asks, exactly as a pending row does, and one page load is the
        recovery instead of a whole new browser trip."""
        acct = self._account(installation=None)
        with (
            patch('agentbuilder.github_app.user_installation_ids', return_value=[4242]),
            patch('agentbuilder.github_app.installation_repositories', return_value=_REPOS),
        ):
            resp = self._get()
        self.assertEqual(resp.json()['status'], 'connected')
        acct.refresh_from_db()
        self.assertEqual(acct.installation_id, 4242)

    def test_a_failed_re_probe_leaves_an_incomplete_row_exactly_as_it_was(self):
        """No verdict is invented. A rate limit is not evidence that the App is uninstalled,
        and downgrading the row on one would throw away a working token."""
        acct = self._account(installation=None)
        with patch(
            'agentbuilder.github_app.user_installation_ids', side_effect=RuntimeError('429')
        ):
            resp = self._get()
        self.assertEqual(resp.json()['status'], 'incomplete')
        acct.refresh_from_db()
        self.assertIsNone(acct.installation_id)
        self.assertEqual(acct.status, GitHubAccount.Status.CONNECTED)

    def test_a_listing_is_scoped_to_the_caller(self):
        """`GitHubAccount` is user-scoped; a listing that leaked across users would hand one
        person a picker of someone else's private repositories. `connect_id` travels through a
        BROWSER, so a guessed one must not name a grant that is not the caller's."""
        other = get_user_model().objects.create_user(username='mallory', password='pw')
        acct = GitHubAccount(
            user=other,
            status=GitHubAccount.Status.CONNECTED,
            installation_id=9,
            account_login='mallory-gh',
            connect_id='theirs',
        )
        acct.token = 'ghu_theirs'
        acct.save()
        resp = self._get(connect='theirs')
        # The LOGIN is scoped too. Serving someone else's handle would name the wrong human
        # on the row, which is the whole thing a per-user identity exists to get right.
        self.assertEqual(
            resp.json(),
            {'status': 'unset', 'repos': [], 'account_login': '', 'linked_projects': 0},
        )

    def test_listing_requires_a_session(self):
        self.client.logout()
        self.assertEqual(self._get().status_code, 401)

    def test_a_transient_github_failure_is_a_502_not_an_empty_list(self):
        """An empty 200 here is indistinguishable from a grant with nothing in it, so a
        5xx would silently render as "you have no repos" — and the stored status must not
        move, because a rate limit is not a revocation."""
        self._account()
        resp = self._list(side_effect=RuntimeError('repos_503'))
        self.assertEqual(resp.status_code, 502)
        self.assertEqual(
            GitHubAccount.objects.get(user=self.user).status, GitHubAccount.Status.CONNECTED
        )


class PendingReprobe(Base):
    """PENDING re-asks GitHub, because nothing else ever will.

    The dead end this closes: the stored status was served back verbatim, there is no
    `installation` webhook, and so an org admin's approval was noticed by nobody. `Check
    again` called this endpoint, which short-circuited — a button that provably could not
    succeed, under copy promising *"We'll pick it up automatically once they do."*

    The probe is `GET /user/installations` on the token the install request minted, which is
    the only question that can be asked: the installation whose id we need is precisely what
    did not exist when the row was written.
    """

    def _probe(self, **kw):
        with (
            patch('agentbuilder.github_app.user_installation_ids', **kw) as probe,
            patch('agentbuilder.github_app.installation_repositories', return_value=_REPOS),
        ):
            return self._get(), probe

    def test_an_approved_install_is_noticed_and_promoted(self):
        """The acceptance for `Check again`. The admin pressed approve on github.com; the
        next read of this endpoint is where we find out."""
        self._account(status=GitHubAccount.Status.PENDING, installation=None, token='ghu_pend')
        resp, probe = self._probe(return_value=[4242])
        probe.assert_called_once_with('ghu_pend')
        self.assertEqual(resp.json()['status'], 'connected')
        self.assertEqual(resp.json()['repos'], _REPOS)
        acct = GitHubAccount.objects.get(user=self.user)
        self.assertEqual(acct.status, GitHubAccount.Status.CONNECTED)
        self.assertEqual(acct.installation_id, 4242)

    def test_still_waiting_stays_pending(self):
        self._account(status=GitHubAccount.Status.PENDING, installation=None, token='ghu_pend')
        resp, _ = self._probe(return_value=[])
        self.assertEqual(
            resp.json(),
            {'status': 'pending', 'repos': [], 'account_login': 'octocat', 'linked_projects': 0},
        )
        self.assertEqual(
            GitHubAccount.objects.get(user=self.user).status, GitHubAccount.Status.PENDING
        )

    def test_a_failed_probe_invents_no_verdict(self):
        """A rate limit or a 5xx is not an approval and not a revocation. The row is left
        exactly as it was, and the surface goes on saying `waiting` — which is still true."""
        self._account(status=GitHubAccount.Status.PENDING, installation=None, token='ghu_pend')
        resp, _ = self._probe(side_effect=RuntimeError('installs_503'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['status'], 'pending')
        self.assertEqual(
            GitHubAccount.objects.get(user=self.user).status, GitHubAccount.Status.PENDING
        )

    def test_a_pending_row_with_no_token_asks_nobody(self):
        """A `setup_action=request` that carried no code leaves us no credential to ask with.
        There is nothing to probe, so nothing is probed — the alternative is an unauthenticated
        call to GitHub on every read of this endpoint."""
        self._account(status=GitHubAccount.Status.PENDING, installation=None, token='')
        resp, probe = self._probe(return_value=[4242])
        probe.assert_not_called()
        self.assertEqual(resp.json()['status'], 'pending')

    def test_a_connected_account_IS_reprobed_so_a_NEW_ORG_APPEARS(self):
        """The probe used to be the pending state's escape hatch and nothing else, and a
        connected row was deliberately never re-asked. That is exactly what made a second
        organisation unreachable: the App gets installed on github.com, nothing pushes the
        news here, and the row went on listing from the one installation it was born with.
        Every read asks now — it is the same question, and the listing spans the answer."""
        self._account()
        resp, probe = self._probe(return_value=[1])
        probe.assert_called_once_with('ghu_tok')
        self.assertEqual(resp.json()['status'], 'connected')

    def test_a_revoked_account_is_not_reprobed_either(self):
        self._account(status=GitHubAccount.Status.REVOKED)
        resp, probe = self._probe(return_value=[1])
        probe.assert_not_called()
        self.assertEqual(resp.json()['status'], 'revoked')


class VendorCall(Base):
    """The parts of `installation_repositories` that only exist inside it.

    `requests.get` is the seam here, so the INSTALLATION PROBE is patched out in the cases
    that drive the real pager — otherwise it eats the first canned response and the pages
    under test arrive one call early. The two cases that assert what a bare status code does
    leave it in on purpose: a 401 or a 500 must mean the same thing whichever of the two
    calls answers with it.
    """

    def _pages(self, **kw):
        return (
            patch('agentbuilder.github_app.user_installation_ids', return_value=[77]),
            patch('agentbuilder.github_app.requests.get', **kw),
        )

    def test_pagination_walks_until_a_short_page(self):
        self._account()
        pages = [
            _Resp(200, {'repositories': [_vendor(f'o/r{i}') for i in range(100)]}),
            _Resp(200, {'repositories': [_vendor('o/last', private=True, description='tail')]}),
        ]
        probe, getter = self._pages(side_effect=pages)
        with probe, getter as get:
            resp = self._get()
        body = resp.json()
        self.assertEqual(len(body['repos']), 101)
        self.assertEqual(body['repos'][-1], {'full_name': 'o/last', 'private': True})
        self.assertEqual([c.kwargs['params']['page'] for c in get.call_args_list], [1, 2])
        self.assertEqual(get.call_args_list[0].kwargs['params']['per_page'], 100)

    def test_the_row_is_a_name_and_a_lock_and_nothing_else(self):
        """A repo dropdown shows no description — the name is enough.

        Asserted at the SEAM rather than in the component, because that is where the field
        stopped existing: `installation_repositories` trims the vendor object, `GitHubRepoRow`
        declares the wire, and a description that got past either would be rendered by a picker
        that no longer asks for it. A repo object carries ~90 fields; every one that survives
        here is one the desktop plane mirrors forever."""
        self._account()
        probe, getter = self._pages(
            return_value=_Resp(200, {'repositories': [_vendor('o/r', description='a paragraph')]})
        )
        with probe, getter:
            resp = self._get()
        self.assertEqual(resp.json()['repos'], [{'full_name': 'o/r', 'private': False}])

    def test_the_page_walk_is_bounded(self):
        """Every page full means GitHub never says stop. A `while True` over a vendor's
        pagination is how one API change becomes an endless loop.

        Each page carries DIFFERENT repositories, because a real one does — the walk is
        deduplicated by `full_name` now, and a fixture repeating one page would prove the
        bound by accident while hiding whether the pages were read at all."""
        self._account()
        from agentbuilder.github_app import REPOS_MAX_PAGES

        pages = [
            _Resp(200, {'repositories': [_vendor(f'o/p{p}r{i}') for i in range(100)]})
            for p in range(REPOS_MAX_PAGES + 2)
        ]
        probe, getter = self._pages(side_effect=pages)
        with probe, getter as get:
            resp = self._get()
        self.assertEqual(get.call_count, REPOS_MAX_PAGES)
        self.assertEqual(len(resp.json()['repos']), REPOS_MAX_PAGES * 100)

    def test_a_401_marks_the_account_revoked_and_says_so(self):
        """The user revoked the grant on github.com. Retrying cannot help, and a row that
        keeps claiming `connected` sends every later reader to a token GitHub refuses."""
        self._account()
        with patch('agentbuilder.github_app.requests.get', return_value=_Resp(401, {})):
            resp = self._get()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.json(),
            {'status': 'revoked', 'repos': [], 'account_login': 'octocat', 'linked_projects': 0},
        )
        self.assertEqual(
            GitHubAccount.objects.get(user=self.user).status, GitHubAccount.Status.REVOKED
        )

    def test_a_500_leaves_the_account_alone(self):
        self._account()
        with patch('agentbuilder.github_app.requests.get', return_value=_Resp(500, {})):
            resp = self._get()
        self.assertEqual(resp.status_code, 502)
        self.assertEqual(
            GitHubAccount.objects.get(user=self.user).status, GitHubAccount.Status.CONNECTED
        )
