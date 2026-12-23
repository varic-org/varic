"""Deleting a project that runs on this computer leaves the folder it was created from alone.

A deleted cloud project's code is removed from every box that holds a copy
(`box_move.purge_everywhere`). "This computer" holds no copy: what it has is the person's own
folder. So nothing is ever queued for that box -- not by the delete, not by anything else --
and the delete and the purge behind it never open the folder.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_local_box_2
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_local_box_2
"""

import os
from datetime import timedelta

from django.test import override_settings, tag
from django.utils import timezone

from .. import box_move, boxes, host_work, local_box
from ..factories import mkproject
from ..models import HostWork, Project, ProjectCredential, WorkerHost
from ..tasks import purge_deleted_projects
from .test_box_inproc import _git
from .test_local_box import _Create

Kind, State = HostWork.Kind, HostWork.State


def snapshot(repo):
    """Every file under the folder with its bytes and mtime, `.git` included, and what git
    says about it."""
    files = {}
    for here, _dirs, names in os.walk(repo):
        for name in names:
            path = os.path.join(here, name)
            with open(path, 'rb') as f:
                files[path] = (f.read(), os.stat(path).st_mtime_ns)
    # `--no-optional-locks`: a plain `git status` rewrites `.git/index`, and then it is
    # this check that touched the folder.
    status = _git(repo, '--no-optional-locks', 'status', '--porcelain')
    return files, status, _git(repo, 'rev-parse', 'HEAD')


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class DeletingALocalProject(_Create):
    def setUp(self):
        super().setUp()
        self.local = Project.objects.get(pk=self.create(repo_path=str(self.repo)).json()['id'])
        self.here = self.local.box
        self.assertTrue(local_box.runs_here(self.local))

    def delete(self, project):
        res = self.client.delete(f'/api/devtools/projects/{project.id}/')
        self.assertEqual(res.status_code, 204, res.content)

    def ran_on(self, project, box, kind=Kind.CLONE):
        """History that makes a server box owe a purge: a copy that landed on it."""
        return HostWork.objects.create(
            project=project,
            workspace_id=project.workspace_id,
            kind=kind,
            state=State.DONE,
            host=box,
            pinned_to=box if kind == Kind.CLONE else None,
        )

    def test_nothing_is_queued_for_this_computer_and_the_folder_is_as_it_was(self):
        before = snapshot(self.repo)
        self.delete(self.local)
        self.assertFalse(HostWork.objects.filter(project=self.local).exists())
        # Both stages of the purge behind the delete: revoke, then the hard delete.
        ProjectCredential.objects.get_or_create(project=self.local)
        purge_deleted_projects()
        self.assertFalse(ProjectCredential.objects.filter(project=self.local).exists())
        self.assertEqual(snapshot(self.repo), before)
        Project.objects.filter(pk=self.local.pk).update(
            deleted_at=timezone.now() - timedelta(days=365)
        )
        purge_deleted_projects()
        self.assertFalse(Project.objects.filter(pk=self.local.pk).exists())
        self.assertEqual(snapshot(self.repo), before)
        self.assertEqual((self.repo / 'notes.txt').read_text(), 'edited, not committed\n')

    def test_not_even_with_the_history_that_makes_a_server_owe_a_purge(self):
        self.ran_on(self.local, self.here)
        self.ran_on(self.local, self.here, kind=Kind.SETUP)
        self.assertTrue(box_move._may_hold_code(self.local, self.here.id))
        before = snapshot(self.repo)
        self.assertEqual(box_move.purge_everywhere(self.local), [])
        self.delete(self.local)
        self.assertFalse(HostWork.objects.filter(kind=Kind.PURGE).exists())
        self.assertFalse(HostWork.objects.filter(state__in=box_move.ACTIVE).exists())
        self.assertEqual(snapshot(self.repo), before)

    def test_a_server_in_the_same_workspace_still_gets_its_purge_and_this_computer_none(self):
        server = boxes.create_box(self.local.workspace)
        cloud = mkproject(
            name='Cloud',
            owner=self.local.owner,
            workspace=self.local.workspace,
            github_repo='https://github.com/o/r',
        )
        boxes.set_project_box(cloud, server)
        HostWork.objects.filter(project=cloud).delete()
        self.ran_on(cloud, server)
        self.ran_on(cloud, self.here, kind=Kind.SETUP)
        self.delete(cloud)
        purges = HostWork.objects.filter(project=cloud, kind=Kind.PURGE)
        self.assertEqual([p.pinned_to_id for p in purges], [server.id])

    def test_no_unit_of_any_kind_can_be_pinned_to_this_computer(self):
        for kind in (Kind.PURGE, Kind.CLONE):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                host_work.enqueue(self.local, kind=kind, pinned_to=self.here)
        self.assertFalse(HostWork.objects.exists())

    def test_no_copy_is_ever_queued_onto_it_even_for_a_project_with_a_repository(self):
        Project.objects.filter(pk=self.local.pk).update(github_repo='https://github.com/o/r')
        self.assertIsNone(box_move.ensure_code(self.local))
        self.assertIsNone(box_move.ensure_code(self.local, missing=True))
        self.assertEqual(box_move.heal(self.here.id, [self.local.id]), [])
        self.assertFalse(HostWork.objects.exists())
        self.assertEqual(WorkerHost.objects.filter(this_computer=True).count(), 1)
