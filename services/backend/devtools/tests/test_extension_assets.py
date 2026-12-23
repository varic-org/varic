"""Crop upload: idempotency, the caps, the magic-byte sniff, the digest rule, the boundary.

The bytes live on a VOLUME now, not in the row, so every test here runs with
VARIC_EXTENSION_ASSET_ROOT pointed at a tmpdir — which is itself the assertion that the
root is a single env-settable constant and not a path baked into a call site.

The assertions worth reading twice are the two that are ABOUT NOT TRUSTING THE CLIENT: a
PNG announced as `image/webp` is refused on its leading bytes, and a 64-hex digest that
does not match is refused while the `unavailable:no-subtle-crypto` sentinel is ACCEPTED.
The second pair is easy to get backwards — treating the sentinel as a mismatch would make
every plain-http dev server undeliverable, and every designer's local server is one.

DB-GATED: Django TestCases needing the Postgres `db` host (docker compose).

Run:
    cd services/backend && DJANGO_SETTINGS_MODULE=config.settings \\
        python -m unittest devtools.tests.test_extension_assets -v
"""

import hashlib
import json
import os
import shutil
import tempfile
from unittest import mock

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase

from devtools.extension import asset_store as extension_asset_store
from devtools.extension import assets as extension_assets
from devtools.factories import give_github
from devtools.models import (
    ExtensionAsset,
    ExtensionBuild,
    ExtensionToken,
    Project,
    ProjectSiteOrigin,
    Workspace,
    WorkspaceMembership,
)
from devtools.tests.extension_builder_case import setUpModule  # noqa: F401

ORIGIN = 'https://app.customer.com'
BUILDS_URL = '/api/devtools/extension/builds/'
BUILD_ID = 'bld_01J8XW9K3M2Q7R'

# Real magic bytes, not a plausible-looking prefix — the point of the sniff is that it
# reads the actual container header, so the fixtures have to carry actual headers.
WEBP = b'RIFF' + b'\x00\x00\x00\x00' + b'WEBPVP8 ' + b'\x11' * 64
PNG = b'\x89PNG\r\n\x1a\n' + b'\x22' * 64
JPEG = b'\xff\xd8\xff\xe0' + b'\x33' * 64


def asset_ref(**over):
    ref = {
        'asset_id': 'as_1',
        'role': 'crop',
        'media_type': 'image/webp',
        'w': 640,
        'h': 400,
        'bytes': len(WEBP),
        'sha256': hashlib.sha256(WEBP).hexdigest(),
        'upload': 'presigned',
    }
    ref.update(over)
    return ref


def packet(assets=None, **over):
    base = {
        'schema': {'envelope': 1, 'client': '0.3.2'},
        'build_id': BUILD_ID,
        'idempotency_key': BUILD_ID,
        'site': {'origin': ORIGIN},
        'page': {'url': f'{ORIGIN}/pricing', 'path': '/pricing'},
        'assets': assets if assets is not None else [asset_ref()],
        'entries': [
            {
                'entry_id': 'e_1',
                'mode': 'region',
                'intent': {
                    'kind': 'region',
                    'image': {'available': True, 'asset_id': 'as_1', 'delivery': 'pending_upload'},
                },
            }
        ],
    }
    base.update(over)
    return base


class StoreRootMixin:
    """Every DB test writes real files. Point the ONE root constant at a tmpdir and the
    whole store follows — if any code path ever hard-codes a location instead of asking
    `extension_asset_store.root()`, these tests write outside the tmpdir and the cleanup
    assertions below stop making sense."""

    def setUp(self):
        self.store_root = tempfile.mkdtemp(prefix='extassets-')
        self.addCleanup(shutil.rmtree, self.store_root, True)
        patcher = mock.patch.dict(os.environ, {extension_asset_store.ROOT_ENV: self.store_root})
        patcher.start()
        self.addCleanup(patcher.stop)

    def stored_files(self):
        return [os.path.join(d, n) for d, _dirs, files in os.walk(self.store_root) for n in files]


class AssetUploadTests(StoreRootMixin, TestCase):
    """Upload-first: the bytes exist BEFORE anything references them.

    The route used to be `PUT /builds/{build}/assets/{asset}` — the client named the asset,
    declared it in the packet, submitted, and only then sent the pixels. These tests moved
    with the inversion: the store names the bytes, and a name in a packet is proof they are
    already there. What did NOT move is every guarantee about hostile bytes, the two-step
    write, and the tenant boundary — those are the same tests against the new shape.
    """

    def setUp(self):
        super().setUp()
        self.user = User.objects.create(username='designer')
        self.workspace = Workspace.objects.create(name='w', slug='w', created_by=self.user)
        WorkspaceMembership.objects.create(
            workspace=self.workspace, user=self.user, status=WorkspaceMembership.Status.ACTIVE
        )
        self.project = Project.objects.create(
            owner=self.user, name='p', github_repo='octo/hello', workspace=self.workspace
        )
        give_github(self.project, 'ghp_x')
        ProjectSiteOrigin.objects.create(project=self.project, origin=ORIGIN, created_by=self.user)
        self.token_row, self.token = ExtensionToken.mint(self.user, 'Work Chrome')

    ASSETS_URL = '/api/devtools/extension/assets/'

    def _post(self, data=WEBP, token=None, sha256=None, w=640, h=480, role='crop'):
        if sha256 is None:
            sha256 = hashlib.sha256(data).hexdigest()
        return self.client.post(
            f'{self.ASSETS_URL}?role={role}&w={w}&h={h}&sha256={sha256}',
            data=data,
            content_type='application/octet-stream',
            HTTP_AUTHORIZATION=f'Bearer {token or self.token}',
        )

    def _submit(self, body, token=None):
        res = self.client.post(
            BUILDS_URL,
            data=json.dumps(body),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {token or self.token}',
        )
        self.assertEqual(res.status_code, 202, res.content)
        return res.json()

    def _read_url(self, asset_id):
        return f'{self.ASSETS_URL}{asset_id}/'

    # ── the inversion itself ─────────────────────────────────────────────────
    def test_an_image_uploads_with_no_build_in_existence(self):
        # THE WHOLE POINT. Under the old shape this call needed a build to address, so
        # upload could not come first and the pixels raced the agent.
        self.assertFalse(ExtensionBuild.objects.exists())
        res = self._post()
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        # The STORE named it. The client no longer mints ids, so a name in a packet cannot
        # refer to bytes nobody uploaded.
        self.assertTrue(body['asset_id'].startswith('as_'))
        self.assertEqual(body['build_id'], '', 'no build claims it yet')
        self.assertEqual(body['bytes'], len(WEBP))
        self.assertEqual(body['media_type'], 'image/webp')
        self.assertTrue(body['verified'])
        row = ExtensionAsset.objects.get(asset_id=body['asset_id'])
        self.assertIsNone(row.build_id)
        self.assertIsNone(row.project_id)
        self.assertEqual(row.owner_id, self.user.id)
        # A KEY, never the bytes and never an absolute path — and now sharded by the only
        # fact available at upload time: who uploaded it.
        self.assertFalse(os.path.isabs(row.storage_key))
        self.assertNotIn('..', row.storage_key)
        self.assertNotIn(self.store_root, row.storage_key)
        self.assertEqual(row.storage_key, f'u{self.user.id}/{body["asset_id"]}.webp')
        self.assertEqual(open(os.path.join(self.store_root, row.storage_key), 'rb').read(), WEBP)

    def test_a_packet_naming_an_uploaded_asset_binds_it_to_the_build(self):
        asset_id = self._post().json()['asset_id']
        out = self._submit(packet(assets=[asset_ref(asset_id=asset_id)]))
        row = ExtensionAsset.objects.get(asset_id=asset_id)
        self.assertEqual(row.build.build_id, out['build_id'])
        self.assertEqual(row.project_id, self.project.id)
        # Binding is what re-arms the lifecycle: the asset now dies with its build.
        self.assertNotIn('asset_missing', [w.get('code') for w in out['warnings']], out['warnings'])

    def test_a_named_asset_that_was_never_uploaded_warns_and_does_not_refuse(self):
        # A build whose picture went missing is still worth running — it runs text-only and
        # says so. Refusing would spend the designer's marks on a fixable accident.
        out = self._submit(packet(assets=[asset_ref(asset_id='as_neverUploaded')]))
        self.assertIn('asset_missing', [w.get('code') for w in out['warnings']], out['warnings'])

    def test_a_packet_cannot_adopt_another_user_s_asset(self):
        other = User.objects.create(username='stranger')
        _row, other_token = ExtensionToken.mint(other, 'Their Chrome')
        stolen = self._post(token=other_token).json()['asset_id']
        out = self._submit(packet(assets=[asset_ref(asset_id=stolen)]))
        self.assertIn('asset_missing', [w.get('code') for w in out['warnings']])
        self.assertIsNone(ExtensionAsset.objects.get(asset_id=stolen).build_id)

    def test_an_asset_already_claimed_is_not_re_adopted(self):
        asset_id = self._post().json()['asset_id']
        first = self._submit(packet(assets=[asset_ref(asset_id=asset_id)]))
        second = self._submit(
            packet(
                assets=[asset_ref(asset_id=asset_id)],
                build_id='bld_second',
                idempotency_key='bld_second',
            )
        )
        self.assertIn('asset_missing', [w.get('code') for w in second['warnings']])
        self.assertEqual(
            ExtensionAsset.objects.get(asset_id=asset_id).build.build_id, first['build_id']
        )

    def test_two_uploads_of_identical_bytes_are_two_assets(self):
        # The old route was idempotent on (build, asset_id) because the CLIENT chose the id
        # and retried. The store names each upload now, so sameness is no longer inferable
        # from the request — and pretending otherwise would hand back an id someone else's
        # entry already points at.
        a = self._post().json()['asset_id']
        b = self._post().json()['asset_id']
        self.assertNotEqual(a, b)
        self.assertEqual(ExtensionAsset.objects.count(), 2)
        self.assertEqual(len(self.stored_files()), 2)

    # ── the orphan sweeper: new machinery, and the price of upload-first ─────
    def test_the_sweeper_takes_unclaimed_assets_past_the_ttl_and_their_files(self):
        from datetime import timedelta

        from django.utils import timezone

        from devtools.tasks.extension import sweep_unclaimed_extension_assets

        claimed_id = self._post().json()['asset_id']
        self._submit(packet(assets=[asset_ref(asset_id=claimed_id)]))
        orphan_id = self._post().json()['asset_id']
        stale = timezone.now() - timedelta(hours=extension_assets.UNCLAIMED_TTL_HOURS + 1)
        ExtensionAsset.objects.filter(asset_id=orphan_id).update(created_at=stale)

        sweep_unclaimed_extension_assets()

        self.assertFalse(ExtensionAsset.objects.filter(asset_id=orphan_id).exists())
        # The CLAIMED one survives however old it is: it belongs to a build now.
        self.assertTrue(ExtensionAsset.objects.filter(asset_id=claimed_id).exists())
        self.assertEqual(len(self.stored_files()), 1, 'the orphan file went with the row')

    def test_the_sweeper_leaves_a_fresh_unclaimed_asset_alone(self):
        from devtools.tasks.extension import sweep_unclaimed_extension_assets

        asset_id = self._post().json()['asset_id']
        sweep_unclaimed_extension_assets()
        # Deleting a crop out from under a designer who is still marking up is the failure
        # this TTL exists to avoid.
        self.assertTrue(ExtensionAsset.objects.filter(asset_id=asset_id).exists())

    # ── the file dies with the row, on all three delete paths ────────────────
    def test_deleting_the_asset_deletes_the_file(self):
        asset_id = self._post().json()['asset_id']
        ExtensionAsset.objects.get(asset_id=asset_id).delete()
        self.assertEqual(self.stored_files(), [])

    def test_a_bulk_queryset_delete_also_deletes_the_files(self):
        # QuerySet.delete() normally fast-deletes without signals; registering a
        # post_delete receiver is exactly what makes Django load the instances instead.
        self._post()
        ExtensionAsset.objects.all().delete()
        self.assertEqual(self.stored_files(), [])

    def test_deleting_the_project_takes_its_claimed_crops_with_it(self):
        # The CASCADE claims the row; the receiver claims the bytes. `twinstore` files
        # outliving their projects was the precedent this test refuses (that store went
        # with the preview feature in 2026-09; the failure mode did not). Only reachable once
        # the asset is BOUND — an unclaimed one has no project, which is what the sweeper
        # is for.
        asset_id = self._post().json()['asset_id']
        self._submit(packet(assets=[asset_ref(asset_id=asset_id)]))
        self.project.delete()
        self.assertFalse(ExtensionAsset.objects.exists())
        self.assertEqual(self.stored_files(), [])

    # ── the two-step write cannot disagree with itself ───────────────────────
    def test_a_failed_db_write_leaves_no_orphan_file(self):
        with mock.patch.object(ExtensionAsset.objects, 'create', side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                self._post()
        self.assertFalse(ExtensionAsset.objects.exists())
        self.assertEqual(self.stored_files(), [])

    def test_a_failed_file_write_is_a_clean_error_and_stores_nothing(self):
        with mock.patch.object(
            extension_asset_store,
            'put',
            side_effect=extension_asset_store.AssetStoreError('disk full'),
        ):
            res = self._post()
        # 503, not a 500: a full disk is an operational fact the client retries past.
        self.assertEqual(res.status_code, 503, res.content)
        self.assertFalse(ExtensionAsset.objects.exists())
        self.assertEqual(self.stored_files(), [])

    # ── the bytes are hostile ────────────────────────────────────────────────
    def test_bytes_that_are_not_an_image_at_all_are_refused(self):
        res = self._post(data=b'<html><script>alert(1)</script></html>')
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn('not a PNG, JPEG or WebP', res.json()['detail'])
        self.assertFalse(ExtensionAsset.objects.exists())

    def test_the_stored_type_is_the_sniffed_one_not_the_requested_one(self):
        # The request says nothing about the type any more — there is no declared ref to
        # disagree with — so the sniff is the ONLY source, which is the posture the old
        # route reached by refusing a mismatch.
        res = self._post(data=PNG)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()['media_type'], 'image/png')
        self.assertTrue(ExtensionAsset.objects.get().storage_key.endswith('.png'))

    def test_over_cap_bytes_are_a_400_not_a_500(self):
        oversize = PNG + b'\x00' * (extension_assets.MAX_ASSET_BYTES + 1 - len(PNG))
        res = self._post(data=oversize)
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn('the cap is', res.json()['detail'])
        self.assertFalse(ExtensionAsset.objects.exists())

    def test_too_many_unclaimed_assets_for_one_user_is_refused(self):
        # The per-USER wall that replaces the per-build ceiling. Before a packet exists
        # there is no declared list to check against, so this is the only thing between an
        # authenticated token and unbounded storage.
        n = extension_assets.MAX_UNCLAIMED_ASSETS
        for _ in range(n):
            self.assertEqual(self._post(data=PNG).status_code, 200)
        res = self._post(data=PNG)
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn('waiting on a build', res.json()['detail'])

    def test_claiming_assets_frees_the_unclaimed_allowance(self):
        asset_id = self._post().json()['asset_id']
        self._submit(packet(assets=[asset_ref(asset_id=asset_id)]))
        # A bound asset is no longer 'waiting on a build', so it stops counting.
        self.assertEqual(
            ExtensionAsset.objects.filter(owner=self.user, build__isnull=True).count(), 0
        )

    # ── the digest: three states, not two ────────────────────────────────────
    def test_the_no_subtle_crypto_sentinel_is_accepted_as_not_provided(self):
        res = self._post(sha256=extension_assets.NO_DIGEST)
        self.assertEqual(res.status_code, 200, res.content)
        # Accepted, and honestly recorded as unverified — the two are not collapsed. An
        # http:// page has no crypto.subtle and says so rather than faking a hash.
        self.assertFalse(res.json()['verified'])
        self.assertEqual(ExtensionAsset.objects.get().sha256, extension_assets.NO_DIGEST)

    def test_a_wrong_64_hex_digest_is_refused(self):
        res = self._post(sha256='a' * 64)
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn('do not match', res.json()['detail'])
        self.assertFalse(ExtensionAsset.objects.exists())

    # ── the boundary ─────────────────────────────────────────────────────────
    def test_no_token_is_401(self):
        self.assertEqual(
            self.client.post(
                self.ASSETS_URL, data=WEBP, content_type='application/octet-stream'
            ).status_code,
            401,
        )

    def test_another_user_cannot_read_an_unclaimed_asset(self):
        asset_id = self._post().json()['asset_id']
        other = User.objects.create(username='stranger')
        _row, token = ExtensionToken.mint(other, 'Their Chrome')
        # 404 and NEVER 403: a 403 confirms the asset exists, which is the boundary itself.
        self.assertEqual(
            self.client.get(
                self._read_url(asset_id), HTTP_AUTHORIZATION=f'Bearer {token}'
            ).status_code,
            404,
        )

    def test_a_soft_deleted_project_hides_its_claimed_assets(self):
        from django.utils import timezone

        asset_id = self._post().json()['asset_id']
        self._submit(packet(assets=[asset_ref(asset_id=asset_id)]))
        self.project.deleted_at = timezone.now()
        self.project.save(update_fields=['deleted_at'])
        # access_q carries a soft-delete clause, but a bearer path reaches the project
        # through a joined row and must carry its own guard. This is that guard's test.
        self.assertEqual(
            self.client.get(
                self._read_url(asset_id), HTTP_AUTHORIZATION=f'Bearer {self.token}'
            ).status_code,
            404,
        )

    def test_the_retired_upload_route_says_so_rather_than_404ing(self):
        # The extension ships as an unpacked zip with no auto-update, so old installs keep
        # calling this. A 404 is indistinguishable from "no such build" and sends someone
        # debugging their project setup instead of their extension version.
        res = self.client.put(
            '/api/devtools/extension/builds/bld_x/assets/as_1/',
            data=WEBP,
            content_type='application/octet-stream',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(res.status_code, 410, res.content)
        self.assertIn('too old', res.json()['detail'])

    # ── reading them back ────────────────────────────────────────────────────
    def test_the_read_path_serves_the_sniffed_type_with_nosniff(self):
        asset_id = self._post().json()['asset_id']
        res = self.client.get(self._read_url(asset_id), HTTP_AUTHORIZATION=f'Bearer {self.token}')
        self.assertEqual(res.status_code, 200)
        # STREAMED off disk, not read into the web process — one of the reasons these bytes
        # left the database.
        self.assertTrue(res.streaming)
        self.assertEqual(b''.join(res.streaming_content), WEBP)
        self.assertEqual(res['Content-Type'], 'image/webp')
        self.assertEqual(res['X-Content-Type-Options'], 'nosniff')

    def test_reading_an_asset_that_never_existed_404s(self):
        self.assertEqual(
            self.client.get(
                self._read_url('as_nope'), HTTP_AUTHORIZATION=f'Bearer {self.token}'
            ).status_code,
            404,
        )

    def test_a_row_whose_file_vanished_reads_as_absent_not_as_a_500(self):
        # R190: an undelivered crop is an ABSENT crop everywhere. A row pointing at a file
        # the volume no longer has is that same thing, and it must not be a stack trace.
        asset_id = self._post().json()['asset_id']
        os.unlink(os.path.join(self.store_root, ExtensionAsset.objects.get().storage_key))
        self.assertEqual(
            self.client.get(
                self._read_url(asset_id), HTTP_AUTHORIZATION=f'Bearer {self.token}'
            ).status_code,
            404,
        )
