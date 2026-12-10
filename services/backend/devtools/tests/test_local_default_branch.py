"""A local project records the folder's own default branch, not `main` (R1).

`POST /projects/` for a project that runs on this computer asks the folder -- through the
read-only box transport, with the real `host_agent` git executor on a real repository --
which branch new work starts from, and stores it on `Project.default_branch`: the field the
runner is handed as `default_branch` on `GET /runner/credentials/` (C4) and forks from.

  * origin's recorded HEAD wins; else the branch checked out -- never a guessed `master` or
    `main` (setup then confirms what is checked out: `setup_branch`);
  * a repository with no commit yet stores the branch its first commit will land on;
  * a detached HEAD with no origin HEAD names nothing: the branch stays unlearned ('' on the
    wire, the column's placeholder untouched), and create does not fail;
  * a `default_branch` sent with the create wins over what the folder says;
  * the folder is not changed by being asked;
  * hosted never opens a path, and keeps `main`.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_local_default_branch
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_local_default_branch
"""

import os
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from .. import branch_truth
from ..models import DevToolsTicket, Project, RunnerToken
from .test_box_inproc import _git


class _Folder(TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix='branch-'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        home = Path(self.tmp, 'home')
        home.mkdir()
        env = patch.dict(os.environ, {'HOME': str(home)})
        env.start()
        self.addCleanup(env.stop)
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(self.user)

    def repo(self, branch, *, commit=True):
        path = Path(self.tmp, f'repo-{branch}')
        path.mkdir()
        (path / 'notes.txt').write_text('harmless\n')
        _git(path, 'init', '-q', '-b', branch)
        if commit:
            _git(path, 'add', '-A')
            _git(path, 'commit', '-q', '-m', 'first')
        return path

    def create(self, path, **fields):
        body = {
            'name': 'Mine',
            'execution_mode': 'local',
            'rulebook_enabled': False,
            'repo_path': str(path),
            'harness_id': 'claude',
            **fields,
        }
        res = self.client.post('/api/devtools/projects/', body, content_type='application/json')
        self.assertEqual(res.status_code, 200, res.content)
        project = Project.objects.get(pk=res.json()['id'])
        self.assertEqual(res.json()['default_branch'], branch_truth.known(project))
        return project


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class TheFoldersDefaultBranchIsRecorded(_Folder):
    def test_a_repository_on_master_is_recorded_as_master(self):
        self.assertEqual(self.create(self.repo('master')).default_branch, 'master')

    def test_a_repository_on_its_own_branch_name_is_recorded_as_that(self):
        self.assertEqual(self.create(self.repo('trunk')).default_branch, 'trunk')

    def test_origins_recorded_head_wins_over_what_is_checked_out(self):
        repo = self.repo('master')
        _git(repo, 'update-ref', 'refs/remotes/origin/develop', 'HEAD')
        _git(repo, 'symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/develop')
        self.assertEqual(self.create(repo).default_branch, 'develop')

    def test_with_no_origin_head_the_checked_out_branch_is_recorded_never_a_guessed_main(self):
        repo = self.repo('main')
        _git(repo, 'checkout', '-q', '-b', 'feat/wip')
        project = self.create(repo)
        self.assertEqual((project.default_branch, project.branch_from), ('feat/wip', 'folder'))
        self.assertIsNone(project.branch_confirmed_at)  # setup asks before it runs

    def test_a_repository_with_no_commit_records_its_unborn_branch(self):
        self.assertEqual(self.create(self.repo('fresh', commit=False)).default_branch, 'fresh')

    def test_a_detached_head_names_nothing_and_create_succeeds(self):
        repo = self.repo('trunk')
        _git(repo, 'checkout', '-q', '--detach')
        _git(repo, 'branch', '-q', '-D', 'trunk')
        self.assertEqual(branch_truth.known(self.create(repo)), '')

    def test_a_branch_named_in_the_create_wins_over_the_folder(self):
        project = self.create(self.repo('master'), default_branch='release')
        self.assertEqual(project.default_branch, 'release')

    def test_asking_leaves_the_folder_as_it_was(self):
        repo = self.repo('master')
        (repo / 'notes.txt').write_text('edited, not committed\n')
        before = (_git(repo, 'status', '--porcelain'), _git(repo, 'rev-parse', 'HEAD'))
        self.create(repo)
        self.assertEqual(
            (_git(repo, 'status', '--porcelain'), _git(repo, 'rev-parse', 'HEAD')), before
        )
        self.assertEqual((repo / 'notes.txt').read_text(), 'edited, not committed\n')

    def test_the_runner_is_handed_master_as_the_branch_to_start_from(self):
        project = self.create(self.repo('master'))
        saved = self.client.put(
            f'/api/devtools/projects/{project.id}/credentials/',
            {'claude_oauth_token': 'sk-ant-oat-FAKE-not-a-real-token'},
            content_type='application/json',
        )
        self.assertEqual(saved.status_code, 200, saved.content)
        DevToolsTicket.objects.create(
            id='T-1',
            agent='a',
            type='feature',
            status='queued',
            prerequisites=[],
            what_to_do='say hello',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=project,
        )
        auth = {'HTTP_AUTHORIZATION': f'Bearer {RunnerToken.objects.create(project=project).token}'}
        claim = self.client.get('/api/devtools/runner/next-job-v2/', **auth)
        self.assertEqual(claim.status_code, 200, claim.content)
        # No delivery base of its own, so the runner forks from the credentials' branch.
        self.assertEqual(claim.json()['delivery_base_branch'], '')
        creds = self.client.get('/api/devtools/runner/credentials/', **auth)
        self.assertEqual(creds.status_code, 200, creds.content)
        self.assertEqual(creds.json()['default_branch'], 'master')


class HostedNeverAsksAFolder(_Folder):
    def test_a_local_project_is_refused_and_the_path_is_not_opened(self):
        body = {'name': 'Mine', 'execution_mode': 'local', 'repo_path': str(self.repo('master'))}
        with patch('devtools.box_rpc.call', side_effect=AssertionError('hosted asked a folder')):
            res = self.client.post('/api/devtools/projects/', body, content_type='application/json')
        self.assertEqual(res.status_code, 400, res.content)
        self.assertFalse(Project.objects.exists())
