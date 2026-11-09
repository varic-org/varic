"""Connect GitHub: a grant becomes THE workspace's GitHub (`use-grant`), and a project only
picks a repo that grant covers (`link-repo`), never writing a token (R617).

    infra/scripts/backend_tests.sh agentbuilder.tests.test_github_link_repo

THE ACCEPTANCE TEST IS `test_the_existing_resolver_sees_the_workspace_grant`: after a
use-grant, `credresolve.github_token_for(project)` — the facade the runner and every backend
reader already go through — returns the grant's token, with no change to the resolver.

`Base` and the fixtures come from `test_github_repos.py`, whose subject is the READ half of
the same grant.
"""

from unittest.mock import patch

from django.contrib.auth import get_user_model

from agentbuilder.models import Connection
from devtools.credresolve import github_token_for
from devtools.factories import mkproject
from devtools.models import GitHubAccount

from .test_github_repos import _REPOS, BASE, Base


class LinkRepo(Base):
    def setUp(self):
        super().setUp()
        self.project = mkproject(owner=self.user, name='p1', github_repo='')

    def _granted(self):
        return (
            # A listing is two questions since the fan-out (`granted_repositories`): which
            # installations this grant reaches, then what each of them grants.
            patch('agentbuilder.github_app.user_installation_ids', return_value=[77]),
            patch('agentbuilder.github_app.installation_repositories', return_value=_REPOS),
            # `_revalidate_credential` calls the vendor for real; the ~30 sites that patch
            # this symbol are the established seam for it.
            patch('devtools.api._validate_github_token', return_value=(True, ['repo'], '')),
        )

    def _use(self, connect_id='c1', **where):
        a, b, c = self._granted()
        with a, b, c:
            return self.client.post(
                f'{BASE}/github/use-grant/',
                {'connect_id': connect_id, 'project_id': self.project.id, **where},
                content_type='application/json',
            )

    def _link(self, full_name='octocat/varic', project_id=None, repos=None, **kw):
        with (
            patch('agentbuilder.github_app.user_installation_ids', return_value=[77]),
            patch(
                'agentbuilder.github_app.installation_repositories',
                **(kw or {'return_value': repos if repos is not None else _REPOS}),
            ),
            patch('devtools.api._validate_github_token', return_value=(True, ['repo'], '')),
        ):
            return self.client.post(
                f'{BASE}/github/link-repo/',
                {
                    'project_id': project_id or self.project.id,
                    'full_name': full_name,
                    'connect_id': 'c1',
                },
                content_type='application/json',
            )

    def _rows(self):
        return Connection.objects.filter(workspace=self.project.workspace, integration='github')

    # --- the acceptance ----------------------------------------------------------

    def test_the_existing_resolver_sees_the_workspace_grant(self):
        self._account(token='ghu_linked')
        self.assertIsNone(github_token_for(self.project))
        self.assertEqual(self._use().status_code, 200)
        self.assertEqual(github_token_for(self.project), 'ghu_linked')

    # --- use-grant: the workspace's one GitHub --------------------------------------

    def test_use_grant_writes_one_workspace_row_owned_by_the_connector(self):
        self._account(token='ghu_linked')
        resp = self._use()
        row = self._rows().get()
        self.assertEqual(resp.json(), {'connection_id': row.id})
        self.assertIsNone(row.project_id)
        self.assertEqual(row.owner_id, self.user.id)
        self.assertNotIn(b'ghu_linked', bytes(row.secret_config_enc))

    def test_a_new_grant_replaces_the_token_and_the_owner_in_place(self):
        """No stale owner: commits are authored as `row.owner`, so a replaced token that kept
        the previous connector would push as someone else."""
        other = get_user_model().objects.create_user(username='prev', password='pw')
        old = Connection(
            owner=other, workspace=self.project.workspace, integration='github', name='GitHub',
            public_config={'validated_at': 'then', 'token_scopes': ['repo']},
        )  # fmt: skip
        old.secret_config = {'token': 'ghp_old'}
        old.save()
        self._account(token='ghu_new')
        self._use()
        row = self._rows().get()
        self.assertEqual(row.pk, old.pk)
        self.assertEqual(row.secret_config['token'], 'ghu_new')
        self.assertEqual(row.owner_id, self.user.id)
        self.assertNotIn('validated_at', row.public_config)

    def test_use_grant_without_a_grant_is_refused(self):
        self.assertEqual(self._use().status_code, 409)
        self.assertFalse(self._rows().exists())

    # --- link-repo: the repo, and nothing else -------------------------------------

    def test_linking_sets_the_repo_and_writes_no_token(self):
        self._account(token='ghu_linked')
        self._use()
        before = self._rows().get()
        resp = self._link()
        self.assertEqual(resp.status_code, 200)
        self.project.refresh_from_db()
        self.assertEqual(self.project.github_repo, 'octocat/varic')
        row = self._rows().get()
        self.assertEqual(bytes(row.secret_config_enc), bytes(before.secret_config_enc))
        self.assertNotIn('repo', row.public_config)
        self.assertEqual(resp.json(), {'repo': 'octocat/varic', 'connection_id': row.id})

    def test_linking_with_a_connect_id_alone_writes_nothing(self):
        """The grant reaches the workspace through `use-grant` only: a project route that names
        a fresh grant is refused rather than quietly swapping the team's identity."""
        self._account(token='ghu_linked')
        self.assertEqual(self._link().status_code, 409)
        self.assertFalse(self._rows().exists())
        self.project.refresh_from_db()
        self.assertEqual(self.project.github_repo, '')

    def test_the_grants_casing_is_stored_not_the_callers(self):
        self._account()
        self._use()
        resp = self._link('OCTOCAT/VARIC')
        self.project.refresh_from_db()
        self.assertEqual(self.project.github_repo, 'octocat/varic')
        self.assertEqual(resp.json()['repo'], 'octocat/varic')

    # --- the refusals -------------------------------------------------------------

    def test_a_repo_outside_the_grant_is_rejected_and_writes_nothing(self):
        """The picker's promise is that a chosen repo is one you granted. Trusting the
        client's string would make that promise hold only for clients that behave."""
        self._account()
        self._use()
        resp = self._link('someone-else/private')
        self.assertEqual(resp.status_code, 404)
        self.project.refresh_from_db()
        self.assertEqual(self.project.github_repo, '')

    def test_linking_without_an_account_is_refused(self):
        resp = self._link()
        self.assertEqual(resp.status_code, 409)
        self.assertFalse(Connection.objects.filter(workspace=self.project.workspace).exists())

    def test_linking_while_pending_is_refused(self):
        self._account(status=GitHubAccount.Status.PENDING, token='', installation=None)
        resp = self._link()
        self.assertEqual(resp.status_code, 409)
        self.assertFalse(Connection.objects.filter(workspace=self.project.workspace).exists())

    def test_another_users_project_cannot_be_linked(self):
        """404 rather than 403 — the tenant-boundary rule `_get_owned_project` already
        applies. A caller must not learn that a project id exists."""
        other = get_user_model().objects.create_user(username='mallory', password='pw')
        theirs = mkproject(owner=other, name='theirs', github_repo='')
        self._account()
        resp = self._link(project_id=theirs.id)
        self.assertEqual(resp.status_code, 404)
        theirs.refresh_from_db()
        self.assertEqual(theirs.github_repo, '')
        self.assertFalse(Connection.objects.filter(workspace=theirs.workspace).exists())

    def test_linking_requires_a_session(self):
        self.client.logout()
        resp = self.client.post(
            f'{BASE}/github/link-repo/',
            {'project_id': self.project.id, 'full_name': 'octocat/varic', 'connect_id': 'c1'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 401)
        self.assertFalse(Connection.objects.filter(workspace=self.project.workspace).exists())


class DisconnectReachesLeftWorkspaces(LinkRepo):
    def test_a_copy_in_a_workspace_the_user_left_is_removed(self):
        """Leaving deletes the membership, not the row the user saved: the token copy there is
        theirs to destroy all the same."""
        from devtools.models import WorkspaceMembership

        self._account(token='ghu_linked')
        self._use()
        WorkspaceMembership.objects.filter(
            user=self.user, workspace=self.project.workspace
        ).delete()
        resp = self.client.post(
            f'{BASE}/github/disconnect/', {'connect_id': 'c1'}, content_type='application/json'
        )
        self.assertEqual(resp.json()['removed_projects'], 1)
        self.assertFalse(self._rows().exists())
