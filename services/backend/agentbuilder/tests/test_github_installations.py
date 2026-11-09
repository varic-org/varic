"""Connect GitHub: a grant reaches MORE THAN ONE installation, and a link replaces the row.

    infra/scripts/backend_tests.sh agentbuilder.tests.test_github_installations

Its own file, split at the domain seam `docs/CONTRIBUTING.md` §3b asks for rather than grown
onto `test_github_repos.py` (the read half) or `test_github_link_repo.py` (the write half):
the subject here is a grant that spans installations, which is a fact about neither route in
particular and about both of them together.

TWO DEFECTS, BOTH FOUND ON A LIVE INSTANCE.

1. **A second organisation was invisible.** A GitHub App is installed per ACCOUNT — the
   user's own, plus one per org. We stored a single `installation_id` and listed from it,
   so connecting a second org while one was already connected had no answer: the App gets
   installed on github.com, nothing pushes the news here, and the row
   went on listing the one installation it was born with.
2. **A stale pasted PAT outlived a connect.** Two of his projects read *"GitHub rejected the
   token (HTTP 401)"* beside an account that was healthily connected. Their `Connection` rows
   held a `ghp_` PAT from before this feature, and the link path MERGED `public_config` — so
   `validation_error` and `token_scopes`, which are a verdict about that dead secret, rode
   across onto the grant's token and the row read refused forever.
"""

from unittest.mock import patch

from agentbuilder.models import Connection
from credentials_core import GITHUB, GITHUB_PAT, row_for
from devtools.credresolve import github_token_for, write_secret
from devtools.factories import mkproject
from devtools.models import GitHubAccount

from .test_github_repos import BASE, Base

_SECRET_KEY = row_for(GITHUB, GITHUB_PAT).secret_key

#: One personal installation and two organisations — the shape a single stored id could not
#: describe. Keyed by installation id, exactly as `installation_repositories` answers.
_BY_INSTALL = {
    11: [{'full_name': 'octocat/varic', 'private': True}],
    22: [{'full_name': 'acme/api', 'private': True}],
    33: [{'full_name': 'contoso/site', 'private': False}],
}


class Fan(Base):
    """What `GET /github/repos/` lists once a grant reaches several installations."""

    def _across(self, installations, by_install=None, query='?connect_id=c1'):
        table = _BY_INSTALL if by_install is None else by_install
        with (
            patch(
                'agentbuilder.github_app.user_installation_ids',
                return_value=list(installations),
            ) as probe,
            patch(
                'agentbuilder.github_app.installation_repositories',
                side_effect=lambda _t, iid: table[iid],
            ) as listing,
        ):
            return self.client.get(f'{BASE}/github/repos/{query}'), probe, listing

    # --- the acceptance ----------------------------------------------------------

    def test_every_installation_the_grant_reaches_is_listed(self):
        """THE QUESTION. One grant, three installations — personal and two orgs —
        and one flat list covering all three. Listing from the stored `installation_id` alone
        served the first of these and nothing else."""
        self._account(installation=11)
        resp, _probe, listing = self._across([11, 22, 33])
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            [r['full_name'] for r in resp.json()['repos']],
            ['octocat/varic', 'acme/api', 'contoso/site'],
        )
        self.assertEqual([c.args[1] for c in listing.call_args_list], [11, 22, 33])

    def test_an_org_added_AFTER_connecting_shows_up_on_the_next_read(self):
        """Adding an org needs no new connection and no new state: install the App on it,
        and its repositories join this grant's listing. Nothing pushes that to us — there is
        no `installation` webhook — so the read is where it is noticed."""
        self._account(installation=11)
        first, _p, _l = self._across([11])
        self.assertEqual([r['full_name'] for r in first.json()['repos']], ['octocat/varic'])
        later, _p, _l = self._across([11, 22])
        self.assertEqual(
            [r['full_name'] for r in later.json()['repos']], ['octocat/varic', 'acme/api']
        )

    def test_the_org_is_on_every_row_so_no_org_selector_is_needed(self):
        """`owner/name` already says which account each repository belongs to. A selector
        would make the user choose a scope before searching for a name they know."""
        self._account(installation=11)
        resp, _p, _l = self._across([11, 22, 33])
        self.assertTrue(all('/' in r['full_name'] for r in resp.json()['repos']))

    # --- the bound ----------------------------------------------------------------

    def test_the_installation_walk_is_bounded(self):
        """Each installation costs up to `REPOS_MAX_PAGES` requests, so an unbounded fan-out
        turns one page load into hundreds of calls on a third party's rate limit."""
        from agentbuilder.github_app import INSTALLATIONS_MAX

        self._account(installation=1)
        many = list(range(1, INSTALLATIONS_MAX + 5))
        table = {i: [{'full_name': f'o{i}/r', 'private': False}] for i in many}
        resp, _probe, listing = self._across(many, by_install=table)
        self.assertEqual(listing.call_count, INSTALLATIONS_MAX)
        self.assertEqual(len(resp.json()['repos']), INSTALLATIONS_MAX)

    def test_a_repository_reachable_twice_is_listed_once(self):
        """The picker keys on `full_name`. Two installations cannot grant the same one today,
        which is exactly why a duplicate would first appear inside somebody else's org."""
        self._account(installation=11)
        same = [{'full_name': 'acme/api', 'private': True}]
        resp, _p, _l = self._across([11, 22], by_install={11: same, 22: list(same)})
        self.assertEqual([r['full_name'] for r in resp.json()['repos']], ['acme/api'])

    # --- what the row records -----------------------------------------------------

    def test_the_stored_installation_id_is_a_MARKER_not_the_listing_key(self):
        """It still separates `connected` from `incomplete` and it is still what a pending row
        is waiting for — but the listing no longer comes from it, so a row whose stored id is
        not even the first one GitHub names still lists everything."""
        acct = self._account(installation=999)
        resp, _p, _l = self._across([11, 22])
        self.assertEqual(resp.json()['status'], 'connected')
        self.assertEqual(len(resp.json()['repos']), 2)
        acct.refresh_from_db()
        self.assertEqual(acct.installation_id, 11)

    def test_uninstalling_everywhere_clears_the_marker_and_reads_incomplete(self):
        """A working token with nothing to list is `incomplete`, whether the user never
        installed the App or removed it. Leaving a stale id behind would make the NEXT
        transient probe failure a 502 about a listing that no longer exists."""
        acct = self._account(installation=11)
        resp, _p, _l = self._across([])
        self.assertEqual(resp.json()['status'], 'incomplete')
        self.assertEqual(resp.json()['repos'], [])
        acct.refresh_from_db()
        self.assertIsNone(acct.installation_id)

    def test_a_revoked_probe_marks_the_grant_revoked(self):
        """The 401 now lands on `GET /user/installations` as readily as on the listing, and it
        means the same thing at either end: the grant is gone on GitHub's side."""
        from agentbuilder.github_app import GitHubTokenRevoked

        self._account(installation=11)
        with patch(
            'agentbuilder.github_app.user_installation_ids',
            side_effect=GitHubTokenRevoked('installations_401'),
        ):
            resp = self.client.get(f'{BASE}/github/repos/?connect_id=c1')
        self.assertEqual(resp.json()['status'], 'revoked')
        self.assertEqual(
            GitHubAccount.objects.get(user=self.user).status, GitHubAccount.Status.REVOKED
        )


class StalePastedToken(Base):
    """A workspace holding a REJECTED pasted PAT, then a project in it linked to a grant.

    The exact shape found on a live instance: `Connection.secret_config` holding a
    `ghp_`, `public_config` holding `validation_error: 'GitHub rejected the token (HTTP 401)'`
    — and an account row that was connected and working the whole time.
    """

    def setUp(self):
        super().setUp()
        self.project = mkproject(owner=self.user, name='p1', github_repo='')
        self._account(token='ghu_grant', installation=11)
        # The stale row, written the way a paste writes one and then stamped rejected.
        row = write_secret(None, GITHUB, 'ghp_pasted_long_ago', workspace=self.project.workspace,
                           owner=self.user)  # fmt: skip
        row.public_config = {
            'validation_error': 'GitHub rejected the token (HTTP 401)',
            'token_scopes': [],
            'validated_at': None,
            'adopted_from': 'project_credential',
        }
        row.save(update_fields=['public_config'])

    def _link(self, full_name='octocat/varic', validates=True):
        with (
            patch('agentbuilder.github_app.user_installation_ids', return_value=[11]),
            patch(
                'agentbuilder.github_app.installation_repositories',
                side_effect=lambda _t, iid: _BY_INSTALL[iid],
            ),
            patch(
                'devtools.api._validate_github_token',
                return_value=(True, ['repo'], '') if validates else (False, [], 'nope'),
            ),
        ):
            # The grant becomes the workspace's (`use-grant`, R617); the link picks the repo.
            used = self.client.post(
                f'{BASE}/github/use-grant/',
                {'project_id': self.project.id, 'connect_id': 'c1'},
                content_type='application/json',
            )
            self.assertEqual(used.status_code, 200, used.content)
            return self.client.post(
                f'{BASE}/github/link-repo/',
                {'project_id': self.project.id, 'full_name': full_name},
                content_type='application/json',
            )

    # --- the acceptance ----------------------------------------------------------

    def test_a_rejected_pasted_PAT_does_not_survive_the_link(self):
        """THE WHOLE CASE, in one test. The row resolves to the GRANT's token, holds no trace
        of the pasted one, and reads clean — no `validation_error` about a secret that is
        gone, no `token_scopes` measured on it."""
        self.assertEqual(github_token_for(self.project), 'ghp_pasted_long_ago')
        self.assertEqual(self._link().status_code, 200)

        self.assertEqual(github_token_for(self.project), 'ghu_grant')
        row = Connection.objects.get(workspace=self.project.workspace, integration=GITHUB)
        self.assertEqual(row.secret_config[_SECRET_KEY], 'ghu_grant')
        self.assertNotIn('ghp_pasted_long_ago', str(row.secret_config))
        self.assertEqual(row.public_config.get('validation_error'), '')
        self.assertNotIn('repo', row.public_config)  # the project holds the repo
        self.assertNotIn('adopted_from', row.public_config)

    def test_the_stale_verdict_is_gone_even_when_GITHUB_CANNOT_BE_REACHED(self):
        """The load-bearing half, and the reason a merge was wrong rather than merely untidy.
        Revalidation is a live call; if it says nothing useful the row must fall back to
        `unchecked` — a credential nobody has asked about — and never to a rejection inherited
        from a different secret."""
        with patch('devtools.api._revalidate_credential'):
            self.assertEqual(self._link().status_code, 200)
        row = Connection.objects.get(workspace=self.project.workspace, integration=GITHUB)
        self.assertEqual(row.public_config, {})
        self.assertEqual(row.secret_config[_SECRET_KEY], 'ghu_grant')

    def test_no_second_row_is_manufactured(self):
        """R293's conflict state is two rows holding two secrets. Replacing a project's
        credential must not create one."""
        self._link()
        self.assertEqual(
            Connection.objects.filter(workspace=self.project.workspace, integration=GITHUB).count(),
            1,
        )
