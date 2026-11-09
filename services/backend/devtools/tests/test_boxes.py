"""A workspace's boxes: auto-minted with the first cloud project, connected by a single-use
install command, authenticated by a token stored only as a hash.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_boxes
"""

import os
from datetime import timedelta

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from devtools import boxes
from devtools import host_work as hw
from devtools.factories import give_anthropic, mint_host, mkproject, workspace_for
from devtools.models import (
    BoxInstallToken,
    HostWork,
    Project,
    WorkerHost,
    Workspace,
    WorkspaceMembership,
)

URL = 'https://uat.varic.ai'


def _bearer(token):
    return {'HTTP_AUTHORIZATION': f'Bearer {token}'}


@override_settings(PUBLIC_APP_URL=URL)
class BoxesTestCase(TestCase):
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

    def _create(self, name='acme', mode='cloud', user=None):
        self.client.force_login(user or self.owner)
        r = self.client.post(
            '/api/devtools/projects/',
            data={
                'name': name,
                'github_repo': f'o/{name}',
                'execution_mode': mode,
                'workspace_id': self.ws.id,
            },
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content)
        return Project.objects.get(pk=r.json()['id'])

    def _command(self, box_id, user=None, fresh=False):
        self.client.force_login(user or self.owner)
        return self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/boxes/{box_id}/install-command/'
            + ('?fresh=true' if fresh else '')
        )

    def _enroll(self, command, hostname='web-03', os_name='Ubuntu 22.04'):
        token = command.rsplit('--token ', 1)[1]
        return self.client.post(
            '/api/devtools/host/enroll/',
            data={'install_token': token, 'hostname': hostname, 'os': os_name},
            content_type='application/json',
        )


class TestAutoMint(BoxesTestCase):
    def test_first_cloud_project_mints_one_default_box_and_uses_it(self):
        project = self._create()
        self.assertEqual(WorkerHost.objects.filter(workspace=self.ws).count(), 1)
        box = WorkerHost.objects.get(workspace=self.ws)
        self.ws.refresh_from_db()
        self.assertIsNone(self.ws.default_box_id, 'not the default until a server connects it')
        self.assertEqual(project.box_id, box.id)
        self.assertEqual(box.max_concurrent, 2)
        self.assertEqual(box.work_kinds, ['setup', 'tickets', 'rulebook_scan', 'agents'])
        self.assertIsNone(box.token_hash, 'a minted box opens nothing until a server enrolls')

    def test_second_cloud_project_reuses_the_default_box(self):
        first = self._create('a')
        second = self._create('b')
        self.assertEqual(WorkerHost.objects.filter(workspace=self.ws).count(), 1)
        self.assertEqual(second.box_id, first.box_id)

    @override_settings(BOX_RPC_TRANSPORT='inproc')  # a local project is created on the desktop
    def test_a_local_project_mints_no_box(self):
        self.client.force_login(self.owner)
        r = self.client.post(
            '/api/devtools/projects/',
            data={'name': 'loc', 'execution_mode': 'local', 'workspace_id': self.ws.id},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(WorkerHost.objects.filter(workspace=self.ws).exists())
        self.assertIsNone(Project.objects.get(pk=r.json()['id']).box_id)

    def test_enqueue_falls_back_to_the_workspace_default_box(self):
        box = boxes.ensure_workspace_box(self.ws)
        boxes.rotate(box)  # a server connected it
        boxes.ensure_workspace_box(self.ws)
        project = mkproject(owner=self.owner, name='old', github_repo='o/old')
        self.assertIsNone(project.box_id)
        hw.enqueue(project)
        project.refresh_from_db()
        self.assertEqual(project.box_id, box.id)


class TestAdminSurface(BoxesTestCase):
    def test_member_lists_boxes_but_never_a_token_and_cannot_mint(self):
        box = boxes.ensure_workspace_box(self.ws)
        self.client.force_login(self.member)
        r = self.client.get(f'/api/devtools/workspaces/{self.ws.id}/boxes/')
        self.assertEqual(r.status_code, 200)
        row = r.json()[0]
        self.assertEqual(
            set(row),
            {
                'id',
                'name',
                'os',
                'online',
                'last_seen_at',
                'is_default',
                'enrolled',
                'token_prefix',
                'this_computer',
                'agent_version',
                'server_version',
                'version_state',
            },
        )
        self.assertFalse(row['is_default'], 'a box that never connected is no default')
        self.assertFalse(row['enrolled'])
        self.assertEqual(self._command(box.id, user=self.member).status_code, 403)
        self.assertEqual(self._command(box.id, user=self.member, fresh=True).status_code, 403)
        add = self.client.post(f'/api/devtools/workspaces/{self.ws.id}/boxes/')
        self.assertEqual(add.status_code, 403)
        self.assertEqual(
            self.client.delete(
                f'/api/devtools/workspaces/{self.ws.id}/boxes/{box.id}/'
            ).status_code,
            403,
        )
        self.assertEqual(
            WorkerHost.objects.filter(workspace=self.ws, this_computer=False).count(), 1
        )

    def test_outsider_cannot_list_another_workspaces_boxes(self):
        boxes.ensure_workspace_box(self.ws)
        self.client.force_login(User.objects.create(username='stranger'))
        self.assertEqual(
            self.client.get(f'/api/devtools/workspaces/{self.ws.id}/boxes/').status_code, 403
        )

    def test_admin_gets_a_single_use_install_command_stored_only_as_a_hash(self):
        box = boxes.ensure_workspace_box(self.ws)
        r = self._command(box.id)
        self.assertEqual(r.status_code, 200)
        command = r.json()['install_command']
        self.assertTrue(command.startswith(f'curl -fsSL {URL}/box/install.sh | sudo sh -s -- '))
        token = command.rsplit('--token ', 1)[1]
        self.assertTrue(token.startswith('vbx_'))
        row = BoxInstallToken.objects.get(host=box)
        self.assertEqual(row.token_hash, boxes.hash_token(token))
        self.assertNotEqual(row.token_hash, token)

    def test_admin_gets_the_uninstall_command_with_this_deployments_address(self):
        self.client.force_login(self.owner)
        r = self.client.get(f'/api/devtools/workspaces/{self.ws.id}/boxes/uninstall-command/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(
            r.json(), {'uninstall_command': f'curl -fsSL {URL}/box/uninstall.sh | sudo sh'}
        )

    def test_a_member_and_an_outsider_are_refused_the_uninstall_command(self):
        url = f'/api/devtools/workspaces/{self.ws.id}/boxes/uninstall-command/'
        for user in (self.member, User.objects.create(username='stranger')):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                r = self.client.get(url)
                self.assertEqual(r.status_code, 403)
                self.assertNotIn('uninstall_command', r.json())

    def test_get_a_new_command_voids_the_unused_one_and_says_so(self):
        box = boxes.ensure_workspace_box(self.ws)
        old = self._command(box.id).json()['install_command']
        new = self._command(box.id, fresh=True).json()['install_command']
        self.assertNotEqual(old, new)
        refused = self._enroll(old)
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(refused.json()['detail'], boxes.INSTALL_REPLACED)
        self.assertEqual(refused.json()['code'], 'replaced')
        self.assertEqual(self._enroll(new).status_code, 200)

    def test_every_mount_and_tab_gets_the_same_live_command(self):
        """The checklist asked on every mount, and each ask voided the command already copied
        into a terminal (real box, 2026-09-27: 409 "not one varic issued")."""
        box = boxes.ensure_workspace_box(self.ws)
        first = self._command(box.id).json()['install_command']
        self.assertEqual(self._command(box.id).json()['install_command'], first)
        self.assertEqual(self._enroll(first).status_code, 200)
        # Spent: the next ask is a new command, never the dead one.
        self.assertNotEqual(self._command(box.id).json()['install_command'], first)

    def test_a_command_about_to_expire_is_not_handed_out_again(self):
        box = boxes.ensure_workspace_box(self.ws)
        first = self._command(box.id).json()['install_command']
        BoxInstallToken.objects.filter(host=box).update(
            expires_at=timezone.now() + timedelta(minutes=1)
        )
        self.assertNotEqual(self._command(box.id).json()['install_command'], first)

    def test_add_box_mints_another_that_is_not_the_default(self):
        boxes.ensure_workspace_box(self.ws)
        self.client.force_login(self.owner)
        r = self.client.post(f'/api/devtools/workspaces/{self.ws.id}/boxes/')
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()['box']['is_default'])
        self.assertIn('--token vbx_', r.json()['install_command'])
        self.assertEqual(WorkerHost.objects.filter(workspace=self.ws).count(), 2)

    def test_admin_changes_the_default_box(self):
        boxes.ensure_workspace_box(self.ws)
        other = boxes.create_box(self.ws)
        boxes.rotate(other)
        self.client.force_login(self.owner)
        r = self.client.put(
            f'/api/devtools/workspaces/{self.ws.id}/default-box/',
            data={'box_id': other.id},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Workspace.objects.get(pk=self.ws.id).default_box_id, other.id)


class TestProjectBox(BoxesTestCase):
    def test_picking_another_box_starts_a_move_to_it(self):
        """The switch itself waits for the copy (`test_box_code_copy`)."""
        project = self._create()
        other = boxes.create_box(self.ws)
        r = self.client.patch(
            f'/api/devtools/projects/{project.id}/box/',
            data={'box_id': other.id},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200)
        clone = HostWork.objects.get(project=project, kind='clone', state='queued')
        self.assertEqual(clone.pinned_to_id, other.id)

    def test_another_workspaces_box_is_a_404(self):
        project = self._create()
        stranger = User.objects.create(username='stranger')
        theirs = boxes.ensure_workspace_box(workspace_for(stranger))
        self.client.force_login(self.owner)
        r = self.client.patch(
            f'/api/devtools/projects/{project.id}/box/',
            data={'box_id': theirs.id},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 404)
        default = self.client.put(
            f'/api/devtools/workspaces/{self.ws.id}/default-box/',
            data={'box_id': theirs.id},
            content_type='application/json',
        )
        self.assertEqual(default.status_code, 404)
        project.refresh_from_db()
        self.assertNotEqual(project.box_id, theirs.id)


class TestEnroll(BoxesTestCase):
    def test_install_token_enrolls_once_and_the_box_token_authenticates(self):
        box = boxes.ensure_workspace_box(self.ws)
        command = self._command(box.id).json()['install_command']
        r = self._enroll(command)
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(body['box_name'], 'web-03')
        self.assertTrue(body['token'].startswith('vbh_'))

        again = self._enroll(command)
        self.assertEqual(again.status_code, 409)
        self.assertIn('already used', again.json()['detail'])
        self.assertEqual(again.json()['code'], 'used')

        observed = self.client.post(
            '/api/devtools/host/observed/',
            data={},
            content_type='application/json',
            **_bearer(body['token']),
        )
        self.assertEqual(observed.status_code, 200)
        box.refresh_from_db()
        self.assertEqual(box.token_hash, boxes.hash_token(body['token']))
        self.assertEqual(box.token, '', 'the plaintext is never stored')
        self.assertEqual(box.os, 'Ubuntu 22.04')

        self.client.force_login(self.member)
        row = self.client.get(f'/api/devtools/workspaces/{self.ws.id}/boxes/').json()[0]
        self.assertEqual(row['name'], 'web-03')
        self.assertTrue(row['enrolled'])
        self.assertTrue(row['online'])
        self.assertEqual(row['token_prefix'], body['token'][:12])
        self.assertNotIn(body['token'], str(row))

    def test_an_install_token_older_than_a_day_is_refused(self):
        box = boxes.ensure_workspace_box(self.ws)
        command = self._command(box.id).json()['install_command']
        BoxInstallToken.objects.filter(host=box).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        r = self._enroll(command)
        self.assertEqual(r.status_code, 409)
        self.assertIn('expired', r.json()['detail'])
        self.assertEqual(r.json()['code'], 'expired')

    def test_a_command_from_an_admin_who_left_or_was_demoted_enrolls_nothing(self):
        admin = User.objects.create(username='admin')
        seat = WorkspaceMembership.objects.create(
            workspace=self.ws, user=admin, role=WorkspaceMembership.Role.ADMIN,
            status=WorkspaceMembership.Status.ACTIVE,
        )  # fmt: skip
        box = boxes.ensure_workspace_box(self.ws)
        command = self._command(box.id, user=admin).json()['install_command']
        self.client.force_login(self.owner)
        r = self.client.delete(f'/api/devtools/workspaces/{self.ws.id}/members/{admin.id}/')
        self.assertEqual(r.status_code, 200, r.content)
        r = self._enroll(command)
        self.assertEqual((r.status_code, r.json()['code']), (409, 'revoked'), r.content)
        self.assertNotEqual(self._command(box.id).json()['install_command'], command)
        seat.pk = None
        seat.save()
        command = self._command(box.id, user=admin, fresh=True).json()['install_command']
        WorkspaceMembership.objects.filter(pk=seat.pk).update(role=WorkspaceMembership.Role.MEMBER)
        self.assertEqual(self._enroll(command).json()['code'], 'revoked')
        self.assertFalse(box.__class__.objects.get(pk=box.pk).token_hash)

    def test_an_unknown_install_token_is_refused_by_name(self):
        r = self._enroll('x --token vbx_nope')
        self.assertEqual(r.status_code, 409)
        self.assertIn('not one varic issued', r.json()['detail'])
        self.assertEqual(r.json()['code'], 'unknown')


class TestRotation(BoxesTestCase):
    """Re-enrolling rotates the box token; the old one may only finish the job in flight."""

    def setUp(self):
        super().setUp()
        self.project = mkproject(owner=self.owner, name='acme', github_repo='o/acme')
        give_anthropic(self.project)
        self.box = boxes.ensure_workspace_box(self.ws)
        boxes.set_project_box(self.project, self.box)
        self.old = self._enroll(self._command(self.box.id).json()['install_command']).json()[
            'token'
        ]

    def _claim(self, token):
        return self.client.get('/api/devtools/host/next-work/?kinds=setup', **_bearer(token))

    def _progress(self, work_id, token):
        return self.client.post(
            f'/api/devtools/host/work/{work_id}/progress/',
            data={'seq': 1, 'frames': []},
            content_type='application/json',
            **_bearer(token),
        )

    def test_reinstall_keeps_the_same_box_and_its_projects(self):
        """Settings › Box › Reinstall: the box's own command re-enrolls THAT record, never a
        second box (real box, 2026-10-03: "Add a box" left the project on a dead one)."""
        before = WorkerHost.objects.get(pk=self.box.id).token_prefix
        command = self._command(self.box.id, fresh=True).json()['install_command']
        r = self._enroll(command, hostname='ubuntu-8gb-hel1-1')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(WorkerHost.objects.filter(workspace=self.ws).count(), 1)
        self.box.refresh_from_db()
        self.project.refresh_from_db()
        self.assertEqual(self.project.box_id, self.box.id)
        self.assertEqual(self.box.name, 'web-03', 'a re-enroll keeps the name')
        self.assertNotEqual(self.box.token_prefix, before, 'the UI sees the reinstall land by this')

    def test_old_token_finishes_only_the_unit_it_claimed_before_rotation(self):
        hw.enqueue(self.project)
        in_flight = self._claim(self.old).json()['work_id']

        new = self._enroll(self._command(self.box.id).json()['install_command']).json()['token']
        self.assertNotEqual(new, self.old)

        self.assertEqual(self._claim(self.old).status_code, 401, 'old token claimed new work')
        self.assertEqual(self._progress(in_flight, self.old).status_code, 200)
        result = self.client.post(
            f'/api/devtools/host/work/{in_flight}/result/',
            data={'ok': False},
            content_type='application/json',
            **_bearer(self.old),
        )
        self.assertEqual(result.status_code, 200, result.content)
        self.assertNotEqual(HostWork.objects.get(pk=in_flight).state, HostWork.State.RUNNING)

        hw.enqueue(self.project)
        fresh = self._claim(new).json()['work_id']
        self.assertEqual(self._progress(fresh, self.old).status_code, 409)
        self.assertEqual(self._progress(fresh, new).status_code, 200)


class TestInstallScript(BoxesTestCase):
    def test_install_script_is_served_with_this_deployments_address(self):
        r = self.client.get('/api/devtools/box/install.sh')
        self.assertEqual(r.status_code, 200)
        script = r.content.decode()
        self.assertIn(f'VARIC_URL="{URL}"', script)
        self.assertIn('/api/devtools/host/enroll/', script)
        self.assertNotIn('__VARIC_URL__', script)

    def test_status_restart_and_uninstall_are_served_the_same_way(self):
        for verb in ('status', 'restart', 'uninstall'):
            with self.subTest(verb=verb):
                r = self.client.get(f'/api/devtools/box/{verb}.sh')
                self.assertEqual(r.status_code, 200)
                script = r.content.decode()
                self.assertIn(f'VARIC_URL="{URL}"', script)
                self.assertIn(f'VERB="{verb}"', script)
                self.assertIn('services/host_agent/varic_box.sh', script)
                self.assertNotIn('__', script)

    def test_no_other_box_script_is_served(self):
        for verb in ('purge', 'install2', 'varic-host'):
            with self.subTest(verb=verb):
                self.assertEqual(self.client.get(f'/api/devtools/box/{verb}.sh').status_code, 404)
        self.assertIn('enroll', self.client.get('/api/devtools/box/install.sh').content.decode())


class TestFactory(TestCase):
    def test_mint_host_returns_a_working_bearer(self):
        host, token = mint_host(None, name='f')
        self.assertEqual(host.token_hash, boxes.hash_token(token))
