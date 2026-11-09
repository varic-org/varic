"""The runner-token read path for a build's crops (EVIDENCE_THROUGH_PLAN §7, seam 1).

Before this the only asset GET required `ExtensionTokenAuth` — the designer's token —
and the runner, holding a `RunnerToken`, could not see the screenshots the deleted
resolver used to consume. These tests pin the two new routes: the per-envelope list
(`/runner/extension-assets/?ticket_id=EXT-…`, keys = `entry_ref` mark names, delivered
+ under-cap assets only) and the byte route, which is project-scoped by the token —
another project's runner gets a 404, never a 403, and never the bytes.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_runner_assets
"""

import os
import shutil
import tempfile
from unittest import mock

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User

from devtools.extension import asset_store as extension_asset_store
from devtools.extension import shots as extension_shots
from devtools.models import (
    ExtensionAsset,
    Project,
    RunnerToken,
    Workspace,
    WorkspaceMembership,
)
from devtools.tests.test_extension_arc import ArcTestCase, entry, packet

PNG = b'\x89PNG\r\n\x1a\n' + b'\x11' * 40


class RunnerAssetTestCase(ArcTestCase):
    def setUp(self):
        super().setUp()
        self.store_root = tempfile.mkdtemp(prefix='runner-assets-')
        self.addCleanup(shutil.rmtree, self.store_root, True)
        patcher = mock.patch.dict(os.environ, {extension_asset_store.ROOT_ENV: self.store_root})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.token = RunnerToken.objects.create(project=self.project).token

    def _deliver(self, build, asset_id, data=PNG, media_type='image/png', size=None):
        key = extension_asset_store.key_for(build.created_by_id, asset_id, media_type)
        extension_asset_store.put(key, data)
        return ExtensionAsset.objects.create(
            build=build,
            project=build.project,
            owner=build.created_by,
            asset_id=asset_id,
            storage_key=key,
            media_type=media_type,
            size=len(data) if size is None else size,
            verified=True,
        )

    def _list(self, ticket_id, token=None):
        return self.client.get(
            f'/api/devtools/runner/extension-assets/?ticket_id={ticket_id}',
            HTTP_AUTHORIZATION=f'Bearer {token or self.token}',
        )

    def _bytes(self, asset_id, token=None):
        return self.client.get(
            f'/api/devtools/runner/extension-assets/{asset_id}/',
            HTTP_AUTHORIZATION=f'Bearer {token or self.token}',
        )


class ListRouteTests(RunnerAssetTestCase):
    def test_delivered_assets_are_listed_under_their_marks(self):
        build = self.build_with(
            packet([entry('e_1', ['t_1']), entry('e_2', ['t_2'])], ['t_1', 't_2'])
        )
        self._deliver(build, 'a_t_1')
        resp = self._list(f'EXT-{build.build_id}')
        self.assertEqual(resp.status_code, 200)
        assets = resp.json()['assets']
        # a_t_2 never uploaded → absent; the delivered crop rides under its mark's ref.
        self.assertEqual(len(assets), 1)
        self.assertEqual(assets[0]['key'], 'e_1')
        self.assertEqual(assets[0]['asset_id'], 'a_t_1')
        self.assertEqual(assets[0]['media_type'], 'image/png')
        self.assertEqual(assets[0]['size'], len(PNG))
        self.assertEqual(assets[0]['url'], '/api/devtools/runner/extension-assets/a_t_1/')

    def test_an_oversize_asset_is_not_listed(self):
        build = self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))
        self._deliver(build, 'a_t_1', size=extension_shots.MAX_SHOT_BYTES + 1)
        resp = self._list(f'EXT-{build.build_id}')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['assets'], [])

    def test_an_unknown_ticket_is_404(self):
        self.assertEqual(self._list('EXT-bld_nope').status_code, 404)

    def test_another_projects_envelope_is_404_for_this_token(self):
        build = self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))
        self._deliver(build, 'a_t_1')
        other_user = User.objects.create(username='other-owner')
        other_ws = Workspace.objects.create(name='o', slug='o', created_by=other_user)
        WorkspaceMembership.objects.create(
            workspace=other_ws, user=other_user, status=WorkspaceMembership.Status.ACTIVE
        )
        other_project = Project.objects.create(
            owner=other_user, name='o', github_repo='o/o', workspace=other_ws
        )
        other_token = RunnerToken.objects.create(project=other_project).token
        self.assertEqual(self._list(f'EXT-{build.build_id}', token=other_token).status_code, 404)

    def test_a_packet_that_defeats_the_parser_answers_an_empty_list_not_a_500(self):
        build = self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))
        self._deliver(build, 'a_t_1')
        build.packet = {'entries': 'not-a-list'}
        build.save(update_fields=['packet'])
        resp = self._list(f'EXT-{build.build_id}')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['assets'], [])


class ByteRouteTests(RunnerAssetTestCase):
    def test_the_bytes_come_back_with_the_sniffed_type_and_nosniff(self):
        build = self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))
        self._deliver(build, 'a_t_1')
        resp = self._bytes('a_t_1')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'image/png')
        self.assertEqual(resp['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(b''.join(resp.streaming_content), PNG)

    def test_a_cross_project_fetch_is_404(self):
        build = self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))
        self._deliver(build, 'a_t_1')
        other_user = User.objects.create(username='other-owner-2')
        other_ws = Workspace.objects.create(name='o2', slug='o2', created_by=other_user)
        WorkspaceMembership.objects.create(
            workspace=other_ws, user=other_user, status=WorkspaceMembership.Status.ACTIVE
        )
        other_project = Project.objects.create(
            owner=other_user, name='o2', github_repo='o/o2', workspace=other_ws
        )
        other_token = RunnerToken.objects.create(project=other_project).token
        self.assertEqual(self._bytes('a_t_1', token=other_token).status_code, 404)

    def test_an_asset_that_never_uploaded_is_404(self):
        self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))
        self.assertEqual(self._bytes('a_t_1').status_code, 404)

    def test_an_oversize_row_is_refused(self):
        build = self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))
        self._deliver(build, 'a_t_1', size=extension_shots.MAX_SHOT_BYTES + 1)
        self.assertEqual(self._bytes('a_t_1').status_code, 404)
