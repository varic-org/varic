"""Boxes belong to the workspace: an admin adds one with no project at all, connects it and
removes it (R538: a machine that runs the team's work is an admin's call); any member lists them
and makes a connected one the default; the desktop app lists "This computer" with them; a cloud
project changes its box from its own Settings.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_workspace_boxes
"""

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from core import release

from .. import boxes
from ..factories import workspace_for
from ..models import Project, WorkerHost, Workspace, WorkspaceMembership

URL = 'https://uat.varic.ai'


@override_settings(PUBLIC_APP_URL=URL)
class _Members(TestCase):
    def setUp(self):
        self.owner = User.objects.create(username='owner')
        self.ws = workspace_for(self.owner)
        self.member = User.objects.create(username='member')
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=self.member,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        self.base = f'/api/devtools/workspaces/{self.ws.id}/boxes/'
        self.client.force_login(self.member)

    def _enroll(self, command, hostname):
        return self.client.post(
            '/api/devtools/host/enroll/',
            data={
                'install_token': command.rsplit('--token ', 1)[1],
                'hostname': hostname,
                'os': 'Ubuntu 24.04',
            },
            content_type='application/json',
        )


class WorkspaceBoxesTest(_Members):
    def test_an_admin_adds_a_box_with_no_project_and_it_connects(self):
        self.assertFalse(Project.objects.filter(workspace=self.ws).exists())
        self.client.force_login(self.owner)
        added = self.client.post(self.base)
        self.assertEqual(added.status_code, 200, added.content)
        self.assertFalse(added.json()['box']['is_default'], 'not until it has connected')
        self.assertEqual(self._enroll(added.json()['install_command'], 'gpu-01').status_code, 200)
        [row] = self.client.get(self.base).json()
        self.assertEqual(
            (row['name'], row['enrolled'], row['this_computer'], row['is_default']),
            ('gpu-01', True, False, True),
            'the first box to connect becomes the default',
        )

    def test_a_box_that_never_connected_is_never_the_default(self):
        box = boxes.create_box(self.ws)
        r = self.client.put(
            f'/api/devtools/workspaces/{self.ws.id}/default-box/',
            data={'box_id': box.id},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 409, r.content)
        self.assertIsNone(Workspace.objects.get(pk=self.ws.id).default_box_id)
        self.assertEqual(boxes.ensure_workspace_box(self.ws), box, 'still where a project lands')
        self.assertIsNone(Workspace.objects.get(pk=self.ws.id).default_box_id)

    def test_a_member_mints_no_command_and_removes_no_box(self):
        box = boxes.create_box(self.ws)
        self.assertEqual(self.client.post(self.base).status_code, 403)
        self.assertEqual(
            self.client.post(f'{self.base}{box.id}/install-command/?fresh=true').status_code, 403
        )
        self.assertEqual(self.client.get(f'{self.base}uninstall-command/').status_code, 403)
        self.assertEqual(self.client.delete(f'{self.base}{box.id}/').status_code, 403)
        self.assertEqual(WorkerHost.objects.filter(workspace=self.ws).count(), 1)

    def test_a_member_chooses_the_default_and_an_admin_removes_a_box(self):
        first, second = boxes.create_box(self.ws), boxes.create_box(self.ws)
        boxes.rotate(second)  # it has connected
        r = self.client.put(
            f'/api/devtools/workspaces/{self.ws.id}/default-box/',
            data={'box_id': second.id},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Workspace.objects.get(pk=self.ws.id).default_box_id, second.id)
        self.client.force_login(self.owner)
        left = self.client.delete(f'{self.base}{first.id}/')
        self.assertEqual(left.status_code, 200, left.content)
        self.assertEqual([b['id'] for b in left.json()], [second.id])

    def test_an_outsider_manages_nothing(self):
        box = boxes.create_box(self.ws)
        self.client.force_login(User.objects.create(username='stranger'))
        self.assertEqual(self.client.post(self.base).status_code, 403)
        self.assertEqual(self.client.delete(f'{self.base}{box.id}/').status_code, 403)
        r = self.client.put(
            f'/api/devtools/workspaces/{self.ws.id}/default-box/',
            data={'box_id': box.id},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 403)

    def test_box_rows_carry_their_version_verdict(self):
        server = release.version()
        major, minor, patch = (int(p) for p in server.split('.'))
        now = timezone.now()
        for name, reported, observed, want in (
            ('same', server, now, 'match'),
            ('patch', f'{major}.{minor}.{patch + 1}', now, 'differs'),
            ('minor', f'{major}.{minor + 1}.0', now, 'incompatible'),
            ('none', '', now, 'unknown'),
            ('quiet', '0.0.1', None, 'unknown'),
        ):
            WorkerHost.objects.filter(pk=boxes.create_box(self.ws).pk).update(
                name=name, agent_version=reported, observed_at=observed
            )
            for user in (self.member, self.owner):
                self.client.force_login(user)
                row = next(r for r in self.client.get(self.base).json() if r['name'] == name)
                self.assertEqual(
                    (row['agent_version'], row['server_version'], row['version_state']),
                    (reported, server, want),
                    name,
                )
                self.assertNotIn('token', row)

    def test_hosted_lists_servers_only(self):
        boxes.create_box(self.ws)
        self.assertEqual([b['this_computer'] for b in self.client.get(self.base).json()], [False])
        self.assertFalse(WorkerHost.objects.filter(this_computer=True).exists())


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class DesktopListsThisComputerTest(_Members):
    """The desktop app's list: "This computer" first, then the servers."""

    def test_the_desktop_lists_this_computer_first_and_never_offers_it_as_a_server(self):
        server = boxes.create_box(self.ws)
        rows = self.client.get(self.base).json()
        self.assertEqual([r['this_computer'] for r in rows], [True, False])
        self.assertEqual(rows[1]['id'], server.id)
        self.assertEqual(rows[0]['version_state'], 'match', 'one build: server and box')
        here = rows[0]['id']
        self.client.force_login(self.owner)
        self.assertEqual(self.client.delete(f'{self.base}{here}/').status_code, 409)
        r = self.client.put(
            f'/api/devtools/workspaces/{self.ws.id}/default-box/',
            data={'box_id': here},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 409)
        self.assertEqual(len(self.client.get(self.base).json()), 2, 'listed once, not re-made')

    def test_the_desktop_adds_no_server_to_its_own_workspace(self):
        # Its install command would name this computer's own address; servers join cloud workspaces.
        self.client.force_login(self.owner)
        r = self.client.post(self.base)
        self.assertEqual(r.status_code, 409, r.content)
        self.assertFalse(WorkerHost.objects.filter(this_computer=False).exists())
