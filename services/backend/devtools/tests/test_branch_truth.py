"""The branch a project's work runs on is the repository's own default, never a guessed `main`.

A repository whose default was `master` was set up on a stale `main` because
`Project.default_branch` defaulted to 'main' and nothing ever asked GitHub. These pin: GitHub's
answer is stored at create and at claim (`develop`, `trunk` -- neither main nor master); a
person's pick wins and counts as confirmed; a repo change re-arms; a GitHub that cannot say
sends '' (the box checks out the repository's HEAD), never 'main'.

Run: infra/scripts/backend_tests.sh devtools.tests.test_branch_truth
"""

from unittest import mock

from django.contrib.auth.models import User
from django.test import Client, TestCase

from .. import branch_truth, repo_branches
from ..factories import _gh_ok, attach_box, give_anthropic, give_github, mkproject, repos_listed
from ..models import Project, Workspace, WorkspaceMembership


def _github(default):
    """`requests.get` for `GET /repos/{repo}`: `default`, or a 404 when None."""
    resp = mock.Mock(status_code=200 if default else 404)
    resp.json.return_value = {'default_branch': default} if default else {}
    return mock.patch.object(repo_branches.requests, 'get', return_value=resp)


def _token():
    return mock.patch.object(repo_branches, 'github_token_for', return_value='ghp_x')


class DefaultOfTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('o', 'o@example.com', 'pw')
        self.project = mkproject(owner=self.user, name='p', github_repo='acme/app')

    def test_reads_githubs_default_branch(self):
        for name in ('develop', 'trunk'):
            with _token(), _github(name) as get:
                self.assertEqual(repo_branches.default_of(self.project), name)
            self.assertEqual(get.call_args[0][0], 'https://api.github.com/repos/acme/app')

    def test_unknown_is_none_never_main(self):
        with _token(), _github(None):
            self.assertIsNone(repo_branches.default_of(self.project))
        with mock.patch.object(repo_branches, 'github_token_for', return_value=None):
            self.assertIsNone(repo_branches.default_of(self.project))
        with _token(), mock.patch.object(repo_branches.requests, 'get', side_effect=OSError):
            self.assertIsNone(repo_branches.default_of(self.project))


class LearnTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('o', 'o@example.com', 'pw')

    def _project(self, **kw):
        kw = {'branch_from': '', 'branch_confirmed_at': None, **kw}
        return mkproject(owner=self.user, name='p', github_repo='acme/app', **kw)

    def test_stores_github_default(self):
        p = self._project()
        with _token(), _github('trunk'):
            self.assertEqual(branch_truth.learn(p), 'trunk')
        p.refresh_from_db()
        self.assertEqual((p.default_branch, p.branch_from), ('trunk', 'github'))

    def test_a_person_pick_is_never_overwritten(self):
        p = self._project(default_branch='release', branch_from='user')
        with _token(), _github('develop'):
            self.assertEqual(branch_truth.learn(p), 'release')
        p.refresh_from_db()
        self.assertEqual(p.default_branch, 'release')

    def test_github_silent_leaves_it_unknown(self):
        p = self._project()
        with _token(), _github(None):
            self.assertEqual(branch_truth.learn(p), '')
        p.refresh_from_db()
        self.assertEqual(p.branch_from, '')


class CreateAndPatchTest(TestCase):
    def setUp(self):
        repos_listed(self)
        self.user = User.objects.create_user('o', 'o@example.com', 'pw')
        self.ws = Workspace.objects.create(name='w', slug='w', created_by=self.user)
        WorkspaceMembership.objects.create(
            workspace=self.ws, user=self.user, status=WorkspaceMembership.Status.ACTIVE
        )
        self.client = Client()
        self.client.force_login(self.user)

    def _create(self, **extra):
        data = {'name': 'p', 'github_repo': 'acme/app', 'workspace_id': self.ws.id, **extra}
        r = self.client.post('/api/devtools/projects/', data=data, content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        return Project.objects.get(pk=r.json()['id'])

    def test_create_stores_githubs_default_unconfirmed(self):
        with _token(), _github('develop'):
            p = self._create()
        self.assertEqual((p.default_branch, p.branch_from), ('develop', 'github'))
        self.assertIsNone(p.branch_confirmed_at)

    def test_an_explicit_branch_at_create_wins_and_is_confirmed(self):
        with _token(), _github('develop') as get:
            p = self._create(default_branch='trunk')
        self.assertEqual((p.default_branch, p.branch_from), ('trunk', 'user'))
        self.assertIsNotNone(p.branch_confirmed_at)
        get.assert_not_called()

    def test_patch_branch_is_a_confirmed_pick(self):
        with _token(), _github('develop'):
            p = self._create()
        r = self.client.patch(
            f'/api/devtools/projects/{p.id}/',
            data={'default_branch': 'trunk'},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content)
        p.refresh_from_db()
        self.assertEqual((p.default_branch, p.branch_from), ('trunk', 'user'))
        self.assertIsNotNone(p.branch_confirmed_at)

    def test_a_repo_change_rearms_and_learns_the_new_default(self):
        with _token(), _github('develop'):
            p = self._create(default_branch='develop')
        give_github(p)
        listed = [{'full_name': 'acme/other', 'private': True, 'push': True}]
        with (
            _token(),
            _github('trunk'),
            mock.patch('devtools.code_hosts.github.repos', return_value=listed),
            mock.patch('devtools.code_hosts.github.repo_access', return_value=_gh_ok()),
        ):
            r = self.client.put(
                f'/api/devtools/projects/{p.id}/repository/',
                data={'host': 'github', 'full_name': 'acme/other'},
                content_type='application/json',
            )
        self.assertEqual(r.status_code, 200, r.content)
        p.refresh_from_db()
        self.assertEqual((p.default_branch, p.branch_from), ('trunk', 'github'))
        self.assertIsNone(p.branch_confirmed_at)


class ClaimTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('o', 'o@example.com', 'pw')
        self.project = mkproject(
            owner=self.user,
            name='p',
            github_repo='acme/app',
            branch_from='',
            branch_confirmed_at=None,
        )
        give_anthropic(self.project)
        self.box = attach_box(self.project, name='box-1')
        from .. import host_work

        host_work.enqueue_once(self.project, params={})

    def _claim(self):
        r = Client().get(
            '/api/devtools/host/next-work/?kinds=setup',
            HTTP_AUTHORIZATION=f'Bearer {self.box.bearer}',
        )
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_the_claim_learns_and_sends_githubs_default(self):
        with _token(), _github('trunk'):
            self.assertEqual(self._claim()['default_branch'], 'trunk')
        self.project.refresh_from_db()
        self.assertEqual(self.project.branch_from, 'github')

    def test_github_silent_sends_empty_never_main(self):
        with _token(), _github(None):
            self.assertEqual(self._claim()['default_branch'], '')
