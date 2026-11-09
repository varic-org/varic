"""Creating a local project on the desktop profile tells Varic which folder to read.

`POST /projects/` with `execution_mode='local'` and a `repo_path`:

  * desktop (`BOX_RPC_TRANSPORT='inproc'`): the project is pointed at "This computer" and chat
    reads that folder; a path that is relative, missing or not a git repository is a 422 and
    no project is left behind;
  * "This computer" is marked by a column and is never a workspace's default box, never
    handed an install command, and never a move's source or target;
  * hosted: a local project is refused (it lives on the desktop app) and the path is never
    opened, so the answer is the same whether or not that folder exists on the server.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_local_box
"""

import os
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from .. import box_code, boxes, local_box
from ..models import BoxInstallToken, HostWork, Project, WorkerHost, WorkerHostProject, Workspace
from .test_box_inproc import _git


class _Create(TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix='laptop-'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        home = Path(self.tmp, 'home')
        home.mkdir()
        env = patch.dict(os.environ, {'HOME': str(home)})
        env.start()
        self.addCleanup(env.stop)
        self.repo = Path(self.tmp, 'repo')
        self.repo.mkdir()
        (self.repo / 'notes.txt').write_text('committed\n')
        _git(self.repo, 'init', '-q', '-b', 'main')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'first')
        (self.repo / 'notes.txt').write_text('edited, not committed\n')
        self.client.force_login(User.objects.create_user('me', 'me@example.com', 'pw'))

    def create(self, **fields):
        body = {
            'name': 'Mine',
            'execution_mode': 'local',
            'rulebook_enabled': False,
            'harness_id': 'claude',
            **fields,
        }
        return self.client.post('/api/devtools/projects/', body, content_type='application/json')


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class OnTheDesktop(_Create):
    def test_the_project_reads_the_folder_it_was_created_from(self):
        res = self.create(repo_path=str(self.repo))
        self.assertEqual(res.status_code, 200, res.content)
        project = Project.objects.get(pk=res.json()['id'])
        self.assertEqual(project.box.name, local_box.NAME)
        edge = WorkerHostProject.objects.get(host=project.box, project=project)
        self.assertEqual(edge.repo_path, str(self.repo))
        self.assertIn('edited, not committed', box_code.reader_for(project).read('notes.txt'))

    def test_creating_it_queues_nothing_and_leaves_the_workspace_on_the_fleet(self):
        project = Project.objects.get(pk=self.create(repo_path=str(self.repo)).json()['id'])
        self.assertFalse(HostWork.objects.filter(project=project).exists())
        ws = Workspace.objects.get(pk=project.workspace_id)
        self.assertEqual((ws.runs_on, ws.default_box_id), (Workspace.RunsOn.FLEET, None))
        self.assertEqual(res_mode(project), 'local')

    def test_a_path_that_cannot_be_read_is_refused_and_nothing_is_created(self):
        plain = Path(self.tmp, 'plain')
        plain.mkdir()
        for path in ('repo', str(Path(self.tmp, 'gone')), str(plain), str(self.repo / 'notes.txt')):
            res = self.create(repo_path=path)
            self.assertEqual(res.status_code, 422, (path, res.content))
        self.assertFalse(Project.objects.exists())
        self.assertFalse(WorkerHost.objects.exists())

    def test_a_folder_the_runner_would_not_start_on_is_refused_with_what_to_pick(self):
        # The runner starts only where `.git` is a folder holding a repository. A linked
        # worktree and a submodule have a `.git` FILE; an empty `.git` folder is no repository.
        linked = Path(self.tmp, 'linked')
        _git(self.repo, 'worktree', 'add', '-q', '-b', 'side', str(linked))
        empty = Path(self.tmp, 'empty')
        (empty / '.git').mkdir(parents=True)
        for path, says in (
            (linked, 'is a linked git worktree or a submodule'),
            (empty, 'is not the top folder of a git repository'),
        ):
            res = self.create(repo_path=str(path))
            self.assertEqual(res.status_code, 422, (path, res.content))
            self.assertIn(says, res.json()['detail'])
        self.assertIn('Pick the repository’s main folder instead', res_detail(self, linked))
        self.assertFalse(Project.objects.exists())

    def test_no_path_is_a_project_with_no_box(self):
        project = Project.objects.get(pk=self.create().json()['id'])
        self.assertIsNone(project.box_id)
        self.assertIsInstance(box_code.reader_for(project), box_code.NoBoxCodeReader)

    def test_a_cloud_project_is_never_pointed_at_a_folder(self):
        res = self.create(
            execution_mode='cloud', github_repo='https://github.com/o/r', repo_path=str(self.repo)
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(WorkerHostProject.objects.exclude(repo_path='').exists())


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', PUBLIC_APP_URL='https://varic.test')
class ThisComputerIsNotAServer(_Create):
    def setUp(self):
        super().setUp()
        self.local = Project.objects.get(pk=self.create(repo_path=str(self.repo)).json()['id'])
        self.here = self.local.box
        self.ws = Workspace.objects.get(pk=self.local.workspace_id)

    def json(self, method, path, body=None):
        return getattr(self.client, method)(path, data=body, content_type='application/json')

    def test_the_row_is_marked_by_a_column_and_a_rename_does_not_unmark_it(self):
        self.assertTrue(self.here.this_computer)
        WorkerHost.objects.filter(pk=self.here.pk).update(name='web-03')
        again = Project.objects.get(
            pk=self.create(name='Two', repo_path=str(self.repo)).json()['id']
        )
        self.assertEqual(again.box_id, self.here.id)
        self.assertEqual(WorkerHost.objects.filter(this_computer=True).count(), 1)

    def test_a_cloud_project_gets_a_server_box_never_this_computer(self):
        res = self.create(
            name='Cloud', execution_mode='cloud', github_repo='https://github.com/o/r'
        )
        self.assertEqual(res.status_code, 200, res.content)
        cloud = Project.objects.get(pk=res.json()['id'])
        self.assertNotEqual(cloud.box_id, self.here.id)
        self.assertFalse(cloud.box.this_computer)
        self.ws.refresh_from_db()
        self.assertIsNone(
            self.ws.default_box_id, 'its box is no default until a server connects it'
        )
        self.assertFalse(HostWork.objects.filter(pinned_to=self.here).exists())

    def test_it_is_not_picked_when_the_default_goes_away(self):
        server = boxes.create_box(self.ws)
        boxes.remove_box(self.ws, server)
        self.ws.refresh_from_db()
        self.assertIsNone(self.ws.default_box_id)
        boxes.repoint_default(self.ws)
        self.ws.refresh_from_db()
        self.assertIsNone(self.ws.default_box_id)

    def test_it_has_no_install_command_and_cannot_be_made_the_default(self):
        base = f'/api/devtools/workspaces/{self.ws.id}'
        for fresh in ('', '?fresh=true'):
            res = self.json('post', f'{base}/boxes/{self.here.id}/install-command/{fresh}')
            self.assertEqual(res.status_code, 409, res.content)
            self.assertIn('not a server', res.json()['detail'])
        self.assertFalse(BoxInstallToken.objects.exists())
        res = self.json('put', f'{base}/default-box/', {'box_id': self.here.id})
        self.assertEqual(res.status_code, 409, res.content)
        self.ws.refresh_from_db()
        self.assertIsNone(self.ws.default_box_id)

    def test_a_local_project_cannot_move_to_a_box_and_nothing_moves_onto_this_computer(self):
        server = boxes.create_box(self.ws)
        cloud = Project.objects.get(
            pk=self.create(
                name='Cloud', execution_mode='cloud', github_repo='https://github.com/o/r'
            ).json()['id']
        )
        before = HostWork.objects.count()
        for project, target in ((self.local, server), (cloud, self.here)):
            for method, path in (('post', 'move-box'), ('patch', 'box')):
                res = self.json(
                    method, f'/api/devtools/projects/{project.id}/{path}/', {'box_id': target.id}
                )
                self.assertEqual(res.status_code, 409, (path, res.content))
        self.local.refresh_from_db()
        cloud.refresh_from_db()
        self.assertEqual((self.local.box_id, cloud.box_id), (self.here.id, server.id))
        self.assertEqual(HostWork.objects.count(), before)


def res_mode(project):
    project.refresh_from_db()
    return project.execution_mode


@override_settings(BOX_RPC_TRANSPORT='redis')
class OnHosted(_Create):
    def test_a_local_create_is_refused_the_same_whether_or_not_the_path_exists(self):
        answers = {self.create(repo_path=path).content
                   for path in (str(self.repo), str(Path(self.tmp, 'gone')), 'relative')}  # fmt: skip
        self.assertEqual(len(answers), 1, answers)
        self.assertIn(b'create it in the Varic desktop app', answers.pop())
        self.assertFalse(Project.objects.exists())
        self.assertFalse(WorkerHost.objects.exists())
        self.assertFalse(WorkerHostProject.objects.exists())
        self.assertFalse(Project.objects.exclude(box=None).exists())


def res_detail(case, path):
    return case.create(repo_path=str(path)).json()['detail']
