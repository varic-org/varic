"""A local project's branch picker lists the folder's branches, not just the default (R9, R132).

`GET /branches/?project_id=` for a project that runs on this computer asks the folder --
through the read-only box transport, with the real `host_agent` git executor on a real
repository -- for its local heads and origin's branches; GitHub is never asked.

  * local heads and `origin/*` are listed once each, by short name, never `origin/HEAD`;
  * the default branch comes first;
  * hosted keeps asking GitHub.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_local_branches
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_local_branches
"""

from unittest.mock import patch

from django.test import override_settings, tag

from ..models import Project
from ..repo_branches import BranchFetch
from .test_box_inproc import _git
from .test_local_default_branch import _Folder


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class TheFoldersBranchesAreListed(_Folder):
    def branches(self, project):
        with patch('devtools.repo_branches.fetch', side_effect=AssertionError('asked GitHub')):
            res = self.client.get('/api/devtools/branches/', {'project_id': project.id})
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def test_local_and_origin_branches_are_listed_once_default_first(self):
        repo = self.repo('main')
        _git(repo, 'branch', '-q', 'feat/wip')
        _git(repo, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        _git(repo, 'update-ref', 'refs/remotes/origin/release', 'HEAD')
        _git(repo, 'symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/main')
        out = self.branches(self.create(repo))
        self.assertEqual(out['default_branch'], 'main')
        self.assertEqual(out['branches'][0], 'main')
        self.assertEqual(sorted(out['branches']), ['feat/wip', 'main', 'release'])


class HostedAsksGitHub(_Folder):
    def test_a_hosted_project_lists_the_repos_branches(self):
        project = Project(id=1, name='Cloud', default_branch='main', branch_from='github')
        with (
            patch('devtools.api.get_project_or_404', return_value=project),
            patch(
                'devtools.repo_branches.fetch',
                return_value=BranchFetch(['dev', 'main'], True, None),
            ),
        ):
            res = self.client.get('/api/devtools/branches/', {'project_id': project.id})
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()['branches'], ['main', 'dev'])
