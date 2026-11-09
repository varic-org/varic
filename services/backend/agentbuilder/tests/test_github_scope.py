"""Connect GitHub, D2: WHOSE grant is a surface looking at?

    infra/scripts/backend_tests.sh agentbuilder.tests.test_github_scope

Its own module rather than more of `test_github_repos.py`, which is at the 500-line ceiling
and is about the LISTING. This one is about the question that came before it and used to have
no answer: a user may hold several grants, so *which* one does this screen mean?

THE BUG IT PINS. `/github/repos/` answered from the caller's single `GitHubAccount`, so a
brand-new project — and the create wizard, which has no project at all — rendered
**"Connected — @octocat"** over a credential nobody had given them. Connect is per-workspace
(integrations have no project rung, agentbuilder 0023), so `a` and `b` sit in two workspaces
here — which is R288's rung one record wider: a project must never resolve a credential
nobody explicitly gave its workspace, and a *badge* claiming one is the same lie one step
earlier.

THE ACCEPTANCE IS `test_a_project_given_nothing_reads_unset_however_many_grants_its_owner_has`.
Everything else is the shape around it.

Hermetic: github.com is patched at the `github_app` seam.
"""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from agentbuilder.models import Connection
from credentials_core import GITHUB
from devtools.credresolve import github_token_for, write_secret
from devtools.factories import mkproject
from devtools.models import GitHubAccount, Workspace, WorkspaceMembership

BASE = '/api/agent/workflow'
_WORK = [{'full_name': 'acme/api', 'private': True}]
_HOME = [{'full_name': 'octocat/blog', 'private': False}]


class Base(TestCase):
    """One person, TWO GitHub accounts — the shape the old model could not represent."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.client = Client()
        self.client.force_login(self.user)
        self.work = self._grant('octocat', 'ghu_work', 11, 'c-work')
        self.home = self._grant('ash-personal', 'ghu_home', 22, 'c-home')
        self.a = mkproject(owner=self.user, name='a', github_repo='')
        work = Workspace.objects.create(name='Work', slug='work', created_by=self.user)
        WorkspaceMembership.objects.create(workspace=work, user=self.user,
                                           status=WorkspaceMembership.Status.ACTIVE)  # fmt: skip
        self.b = mkproject(owner=self.user, name='b', github_repo='', workspace=work)

    def _held(self, project, token):
        """The token on the project's workspace's row: the only rung GitHub has."""
        return write_secret(None, GITHUB, token, workspace=project.workspace, owner=project.owner)

    def _grant(self, login, token, installation, connect_id):
        acct = GitHubAccount(
            user=self.user,
            status=GitHubAccount.Status.CONNECTED,
            installation_id=installation,
            account_login=login,
            connect_id=connect_id,
        )
        acct.token = token
        acct.save()
        return acct

    #: The two grants' installations, keyed by the TOKEN that reaches them — which is what
    #: `GET /user/installations` is actually scoped by, and what keeps the two grants
    #: distinguishable now that the listing walks every installation rather than a stored id.
    _INSTALLS = {'ghu_work': [11], 'ghu_home': [22]}

    def _repos(self, query='', repos=None):
        """`installation_repositories` answers per INSTALLATION, so the fake does too — a
        listing that came back the same for both grants could not tell them apart."""
        by_install = {11: _WORK, 22: _HOME}
        with (
            patch(
                'agentbuilder.github_app.user_installation_ids',
                side_effect=lambda t: self._INSTALLS[t],
            ),
            patch(
                'agentbuilder.github_app.installation_repositories',
                side_effect=lambda _t, iid: repos if repos is not None else by_install[iid],
            ),
        ):
            return self.client.get(f'{BASE}/github/repos/{query}')

    def _link(self, project, full_name, connect_id=None):
        body = {'project_id': project.id, 'full_name': full_name}
        if connect_id is not None:
            body['connect_id'] = connect_id
        by_install = {11: _WORK, 22: _HOME}
        with (
            patch(
                'agentbuilder.github_app.user_installation_ids',
                side_effect=lambda t: self._INSTALLS[t],
            ),
            patch(
                'agentbuilder.github_app.installation_repositories',
                side_effect=lambda _t, iid: by_install[iid],
            ),
            patch('devtools.api._validate_github_token', return_value=(True, ['repo'], '')),
        ):
            return self.client.post(
                f'{BASE}/github/link-repo/', body, content_type='application/json'
            )


class ProjectStatus(Base):
    """A project's status comes from a project's own record. Nothing else."""

    # --- the acceptance ----------------------------------------------------------

    def test_a_project_given_nothing_reads_unset_however_many_grants_its_owner_has(self):
        """THE BUG. This user holds two live GitHub connections, and this project
        holds none: the honest answer is "Not connected", and the old one was
        "Connected — @octocat" over a project that had been given nothing."""
        resp = self._repos(f'?project_id={self.a.id}')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.json(),
            {'status': 'unset', 'repos': [], 'account_login': '', 'linked_projects': 0},
        )

    # --- what a project that WAS given one reads ----------------------------------

    def test_each_project_names_the_grant_ITS_WORKSPACES_row_holds(self):
        """Two workspaces, two different accounts, one user. Neither may borrow the other's —
        which is the same repository and the same person answering differently per project,
        exactly as asked for."""
        self._held(self.a, 'ghu_work')
        self._held(self.b, 'ghu_home')
        self.assertEqual(
            self._repos(f'?project_id={self.a.id}').json(),
            {
                'status': 'connected',
                'account_login': 'octocat',
                'linked_projects': 1,
                'repos': _WORK,
            },
        )
        self.assertEqual(
            self._repos(f'?project_id={self.b.id}').json(),
            {
                'status': 'connected',
                'account_login': 'ash-personal',
                'linked_projects': 1,
                'repos': _HOME,
            },
        )

    def test_a_pasted_token_is_a_credential_and_NOT_a_grant(self):
        """Paste is a peer of connect, and it is also a different record. The project has a
        working credential and no GitHub *connection*, so the grant reads `unset` — and it
        must not resolve to one of the owner's, which is the inheritance being removed."""
        self._held(self.a, 'ghp_typed_by_hand')
        self.assertEqual(
            self._repos(f'?project_id={self.a.id}').json(),
            {'status': 'unset', 'repos': [], 'account_login': '', 'linked_projects': 0},
        )

    def test_another_users_project_is_a_404_not_someone_elses_grant(self):
        other = get_user_model().objects.create_user(username='mallory', password='pw')
        theirs = mkproject(owner=other, name='theirs', github_repo='')
        self.assertEqual(self._repos(f'?project_id={theirs.id}').status_code, 404)


class WizardStatus(Base):
    """The create wizard has NO project, and that is a state with an honest answer."""

    def test_a_wizard_that_has_not_connected_reads_unset(self):
        """It cannot name a project and it has not run a round trip, so it names nothing —
        and naming nothing is `unset`, never "whatever account this user has". This is the
        create-wizard half of the same bug: it said "Connected — @octocat" before the
        project it was creating existed."""
        self.assertEqual(
            self._repos().json(),
            {'status': 'unset', 'repos': [], 'account_login': '', 'linked_projects': 0},
        )

    def test_a_wizard_sees_the_grant_ITS_OWN_round_trip_produced(self):
        """`connect_id` is the wizard's whole handle on an identity: minted by `start`,
        stamped on the row by the callback, held in the modal's state across the browser
        trip. It names the second account here, not the first, and not "the user's"."""
        self.assertEqual(
            self._repos('?connect_id=c-home').json(),
            {
                'status': 'connected',
                'account_login': 'ash-personal',
                'linked_projects': 0,
                'repos': _HOME,
            },
        )

    def test_a_connect_id_outranks_a_project(self):
        """A surface holding one has just come back from a consent screen, and THAT grant is
        what the user is looking at — including in Integrations, where the project has no
        connection row yet because the repo has not been picked."""
        self._held(self.a, 'ghu_work')
        body = self._repos(f'?project_id={self.a.id}&connect_id=c-home').json()
        self.assertEqual(body['account_login'], 'ash-personal')

    def test_a_connect_id_belonging_to_someone_else_names_nothing(self):
        """It travels through a browser, so it is a caller-scoped lookup, not a global one."""
        other = get_user_model().objects.create_user(username='mallory', password='pw')
        acct = GitHubAccount(
            user=other,
            status=GitHubAccount.Status.CONNECTED,
            installation_id=99,
            account_login='mallory-gh',
            connect_id='c-theirs',
        )
        acct.token = 'ghu_theirs'
        acct.save()
        self.assertEqual(self._repos('?connect_id=c-theirs').json()['status'], 'unset')


class LinkScope(Base):
    """Which grant actually reaches the project — the one write that matters."""

    def _use(self, project, connect_id):
        by_install = {11: _WORK, 22: _HOME}
        with (
            patch(
                'agentbuilder.github_app.user_installation_ids',
                side_effect=lambda t: self._INSTALLS[t],
            ),
            patch(
                'agentbuilder.github_app.installation_repositories',
                side_effect=lambda _t, iid: by_install[iid],
            ),
        ):
            return self.client.post(
                '/api/agent/workflow/github/use-grant/',
                {'connect_id': connect_id, 'project_id': project.id},
                content_type='application/json',
            )

    def test_the_workspace_takes_the_grant_the_caller_NAMED(self):
        """The create wizard's seam: it hands over the account its own consent screen
        authorized, and the workspace gets that token — not the first one the user owns."""
        self.assertEqual(self._use(self.a, 'c-home').status_code, 200)
        self.assertEqual(self._link(self.a, 'octocat/blog').status_code, 200)
        self.assertEqual(github_token_for(self.a), 'ghu_home')

    def test_a_link_naming_no_grant_is_refused_and_writes_nothing(self):
        """With two grants there is no "the user's account" to fall back to, and inventing
        one is precisely the inheritance D2 removed. So it refuses, and the surface reports
        it — a project with `github_repo` set and no credential row is the silent failure
        this replaces."""
        resp = self._link(self.a, 'acme/api')
        self.assertEqual(resp.status_code, 409)
        self.a.refresh_from_db()
        self.assertEqual(self.a.github_repo, '')
        self.assertFalse(Connection.objects.filter(workspace=self.a.workspace).exists())

    def test_a_relink_resolves_through_the_workspaces_EXISTING_row(self):
        """Integrations' "Change repositories…" carries no fresh `connect_id` — the round
        trip happened long ago. The workspace's row is the record that says which identity
        it has been using, so changing repository must not change account underneath it."""
        self._held(self.b, 'ghu_home')
        resp = self._link(self.b, 'octocat/blog')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(github_token_for(self.b), 'ghu_home')

    def test_a_repo_outside_the_NAMED_grant_is_refused(self):
        """The picker's promise, per grant: `acme/api` is real and this user can reach it —
        through the OTHER account. Naming the personal grant must not cover it."""
        self._use(self.a, 'c-home')
        resp = self._link(self.a, 'acme/api', connect_id='c-work')
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(github_token_for(self.a), 'ghu_home')
