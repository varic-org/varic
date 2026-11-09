"""Connect GitHub: the disconnect that actually disconnects.

    infra/scripts/backend_tests.sh agentbuilder.tests.test_github_disconnect

Its own module rather than more of `test_github_repos.py`: that one is the LISTING and the
LINK, this one is the only route that destroys anything, and the file-size ceiling is 500.

WHY IT EXISTS. The Integrations kebab said `Disconnect` and ran
`PUT /credentials/ {clear:['github']}` — which deletes ONE project's `Connection` row. The
`GitHubAccount` was written by the callback, read by `_granted`, and deleted by nobody: after
pressing Disconnect on project A, project B went on pushing under the same identity, and the
encrypted user token stayed on the server with no user-reachable delete at all.

IT IS TOLD WHICH GRANT since D2 (2026-09-09). A person may hold several, so "delete the
caller's GitHub" would revoke a work identity because somebody removed a personal one. The
target is named the way every other route names one — by the project spending it, or by the
`connect_id` of the round trip that made it — and `test_the_other_grant_is_untouched` is the
case that only exists now.

COPIES LIVE ON WORKSPACES. Integrations connect once per workspace (agentbuilder 0023), so a
grant's copies are the workspace rows holding its token; `a` and `b` sit in two workspaces the
user belongs to.

THE ACCEPTANCE IS `test_the_other_project_stops_pushing_too`. Everything else is the shape of
the refusals around it. The second-most important is
`test_a_pasted_token_on_another_project_is_left_alone`: this route revokes the GRANT and the
copies OF the grant, and a pasted PAT is a credential the user typed in themselves — deleting
it here would break the one rule the whole feature is written under (paste is a peer of
connect, never its casualty).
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
_REPOS = [{'full_name': 'octocat/varic', 'private': True, 'description': ''}]


class Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.client = Client()
        self.client.force_login(self.user)
        self.a = mkproject(owner=self.user, name='a', github_repo='octocat/varic')
        work = Workspace.objects.create(name='Work', slug='work', created_by=self.user)
        WorkspaceMembership.objects.create(workspace=work, user=self.user,
                                           status=WorkspaceMembership.Status.ACTIVE)  # fmt: skip
        self.b = mkproject(owner=self.user, name='b', github_repo='octocat/varic', workspace=work)

    def _held(self, project, token):
        """The token on the project's workspace's row: the only rung GitHub has."""
        return write_secret(None, GITHUB, token, workspace=project.workspace, owner=project.owner)

    def _account(
        self,
        token='ghu_shared',
        status=GitHubAccount.Status.CONNECTED,
        installation=77,
        login='octocat',
        connect_id='c1',
    ):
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

    def _disconnect(self, **scope):
        """Named by `connect_id` unless a case says otherwise — the surface saying *the grant
        I am looking at*. Naming NOTHING is its own test, and it removes nothing."""
        body = {'connect_id': 'c1'} if not scope else scope
        return self.client.post(f'{BASE}/github/disconnect/', body, content_type='application/json')


class Disconnect(Base):
    # --- the acceptance ----------------------------------------------------------

    def test_the_other_project_stops_pushing_too(self):
        """The whole defect in one assertion. Two projects hold copies of ONE grant, and the
        grant is what the user is destroying — so both copies go, and `github_token_for` (the
        facade the runner and every backend reader resolve through) answers None for both."""
        self._account()
        self._held(self.a, 'ghu_shared')
        self._held(self.b, 'ghu_shared')
        self.assertEqual(github_token_for(self.a), 'ghu_shared')
        self.assertEqual(github_token_for(self.b), 'ghu_shared')

        resp = self._disconnect()

        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertIsNone(github_token_for(self.a))
        self.assertIsNone(github_token_for(self.b))

    def test_the_account_row_and_its_token_are_gone_from_the_server(self):
        """The other half nothing deleted: the encrypted user token itself. A grant the user
        has revoked in our UI while the ciphertext sits in our database is not revoked."""
        self._account()
        self._disconnect()
        self.assertFalse(GitHubAccount.objects.filter(user=self.user).exists())

    # --- what it says it did ------------------------------------------------------

    def test_it_reports_what_it_destroyed_so_the_surface_can_say_so(self):
        self._account()
        self._held(self.a, 'ghu_shared')
        self._held(self.b, 'ghu_shared')
        resp = self._disconnect()
        self.assertEqual(resp.json(), {'removed_projects': 2, 'account_removed': True})

    def test_the_repo_listing_serves_the_count_the_confirm_dialog_needs(self):
        """The dialog must NAME how many projects lose access, and the number has to come
        from here rather than be guessed client-side: the browser can see this project's own
        connection and knows nothing about the user's other projects."""
        self._account()
        self._held(self.a, 'ghu_shared')
        self._held(self.b, 'ghu_shared')
        with (
            patch('agentbuilder.github_app.user_installation_ids', return_value=[77]),
            patch('agentbuilder.github_app.installation_repositories', return_value=_REPOS),
        ):
            body = self.client.get(f'{BASE}/github/repos/?connect_id=c1').json()
        self.assertEqual(body['linked_projects'], 2)

    def test_the_count_is_what_disconnect_will_actually_remove(self):
        """One number, two readers. A count derived differently from the deletion is a dialog
        that promises 3 and revokes 1."""
        self._account()
        self._held(self.a, 'ghu_shared')
        self._held(self.b, 'ghp_typed_by_hand')
        with (
            patch('agentbuilder.github_app.user_installation_ids', return_value=[77]),
            patch('agentbuilder.github_app.installation_repositories', return_value=_REPOS),
        ):
            counted = self.client.get(f'{BASE}/github/repos/?connect_id=c1').json()[
                'linked_projects'
            ]
        self.assertEqual(counted, 1)
        self.assertEqual(self._disconnect().json()['removed_projects'], counted)

    # --- what it must NOT touch ---------------------------------------------------

    def test_a_pasted_token_on_another_project_is_left_alone(self):
        """`Use a token instead` is a PEER of Connect, not a casualty of disconnecting it.
        A row holding a secret that is not a copy of the grant was typed in by a human, and
        this route was never asked to delete it."""
        self._account()
        self._held(self.a, 'ghu_shared')
        self._held(self.b, 'ghp_typed_by_hand')
        self._disconnect()
        self.assertIsNone(github_token_for(self.a))
        self.assertEqual(github_token_for(self.b), 'ghp_typed_by_hand')

    def test_the_other_grant_is_untouched(self):
        """THE CASE D2 CREATED. One person, a work account and a personal one, a project on
        each. Disconnecting one must not touch the other — and it cannot, because the blast
        radius is the copies of THAT token and a second grant is a different token."""
        work = self._account(token='ghu_work', login='octocat', connect_id='c1')
        personal = self._account(token='ghu_home', login='ash-personal', connect_id='c2')
        self._held(self.a, 'ghu_work')
        self._held(self.b, 'ghu_home')

        resp = self._disconnect()

        self.assertEqual(resp.json(), {'removed_projects': 1, 'account_removed': True})
        self.assertIsNone(github_token_for(self.a))
        self.assertEqual(github_token_for(self.b), 'ghu_home')
        self.assertFalse(GitHubAccount.objects.filter(pk=work.pk).exists())
        self.assertTrue(GitHubAccount.objects.filter(pk=personal.pk).exists())

    def test_a_project_names_the_grant_it_is_actually_spending(self):
        """The other way of naming one, and the way Integrations uses: the grant is whichever
        one THIS project's connection row holds — never whichever the user happens to own."""
        self._account(token='ghu_work', login='octocat', connect_id='c1')
        self._account(token='ghu_home', login='ash-personal', connect_id='c2')
        self._held(self.a, 'ghu_home')

        resp = self._disconnect(project_id=self.a.id)

        self.assertEqual(resp.json(), {'removed_projects': 1, 'account_removed': True})
        self.assertIsNone(github_token_for(self.a))
        self.assertEqual(
            list(
                GitHubAccount.objects.filter(user=self.user).values_list('account_login', flat=True)
            ),
            ['octocat'],
        )

    def test_naming_nothing_removes_nothing(self):
        """An untargeted disconnect used to mean "the user's GitHub", which with two grants is
        a coin toss over somebody's work account. It now resolves to no grant at all."""
        self._account()
        self._held(self.a, 'ghu_shared')
        resp = self._disconnect(connect_id='')
        self.assertEqual(resp.json(), {'removed_projects': 0, 'account_removed': False})
        self.assertEqual(github_token_for(self.a), 'ghu_shared')
        self.assertTrue(GitHubAccount.objects.filter(user=self.user).exists())

    def test_another_users_project_cannot_be_named(self):
        """404, the tenant rule `_get_owned_project` already applies — a caller must not learn
        that a project id exists, least of all through a delete."""
        other = get_user_model().objects.create_user(username='mallory', password='pw')
        theirs = mkproject(owner=other, name='theirs', github_repo='m/r')
        self._account()
        self.assertEqual(self._disconnect(project_id=theirs.id).status_code, 404)
        self.assertTrue(GitHubAccount.objects.filter(user=self.user).exists())

    def test_another_users_account_and_projects_are_untouched(self):
        """`GitHubAccount` is user-scoped and so is this. A disconnect that reached across
        tenants would revoke a colleague's identity from a button labelled with your own."""
        other = get_user_model().objects.create_user(username='mallory', password='pw')
        theirs = mkproject(owner=other, name='theirs', github_repo='m/r')
        acct = GitHubAccount(
            user=other,
            status=GitHubAccount.Status.CONNECTED,
            installation_id=9,
            account_login='m',
            connect_id='c1',  # deliberately the same handle as ours
        )
        acct.token = 'ghu_shared'  # deliberately the SAME string as ours
        acct.save()
        self._held(theirs, 'ghu_shared')
        self._account()
        self._held(self.a, 'ghu_shared')

        self._disconnect()

        self.assertTrue(GitHubAccount.objects.filter(user=other).exists())
        self.assertEqual(github_token_for(theirs), 'ghu_shared')
        self.assertIsNone(github_token_for(self.a))

    def test_a_non_github_credential_is_not_collateral(self):
        from credentials_core import ANTHROPIC

        self._account()
        self._held(self.a, 'ghu_shared')
        write_secret(self.a, ANTHROPIC, 'sk-ant-x')
        self._disconnect()
        self.assertTrue(Connection.objects.filter(project=self.a, integration=ANTHROPIC).exists())

    # --- the boring guarantees ----------------------------------------------------

    def test_disconnecting_nothing_is_a_success_that_removed_nothing(self):
        """Idempotent on purpose: the surface offers this over a grant it could not read, and
        a 404 there would tell a user who wants their token gone that it is not gone."""
        resp = self._disconnect()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json(), {'removed_projects': 0, 'account_removed': False})

    def test_a_pending_grant_can_be_disconnected_too(self):
        """A row waiting on an org admin is still a row about this person, and the wait can
        be abandoned. It holds no copies, so only the account goes."""
        self._account(token='', status=GitHubAccount.Status.PENDING, installation=None)
        resp = self._disconnect()
        self.assertEqual(resp.json(), {'removed_projects': 0, 'account_removed': True})
        self.assertFalse(GitHubAccount.objects.filter(user=self.user).exists())

    def test_disconnect_requires_a_session(self):
        self._account()
        self.client.logout()
        resp = self._disconnect()
        self.assertEqual(resp.status_code, 401)
        self.assertTrue(GitHubAccount.objects.filter(user=self.user).exists())
