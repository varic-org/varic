"""Which screenshots a build sends with its marks: `assets.mark_assets`.

Delivered crops are listed under the mark that names them; one that never uploaded or is
past the size cap is left out; and a packet the parser cannot read lists none."""

import os
import shutil
import tempfile
from unittest import mock

from devtools.extension import asset_store as extension_asset_store
from devtools.extension import assets as extension_assets
from devtools.models import ExtensionAsset
from devtools.tests.test_extension_arc import ArcTestCase, entry, packet

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 32


class MarkAssetsTests(ArcTestCase):
    def setUp(self):
        super().setUp()
        self.store_root = tempfile.mkdtemp(prefix='mark-assets-')
        self.addCleanup(shutil.rmtree, self.store_root, True)
        patcher = mock.patch.dict(os.environ, {extension_asset_store.ROOT_ENV: self.store_root})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _deliver(self, build, asset_id, size=None):
        key = extension_asset_store.key_for(build.created_by_id, asset_id, 'image/png')
        extension_asset_store.put(key, PNG)
        return ExtensionAsset.objects.create(
            build=build,
            project=build.project,
            owner=build.created_by,
            asset_id=asset_id,
            storage_key=key,
            media_type='image/png',
            size=len(PNG) if size is None else size,
            verified=True,
        )

    def test_delivered_assets_are_listed_under_their_marks(self):
        build = self.build_with(
            packet([entry('e_1', ['t_1']), entry('e_2', ['t_2'])], ['t_1', 't_2'])
        )
        self._deliver(build, 'a_t_1')
        self.assertEqual(extension_assets.mark_assets(build), [('e_1', 'a_t_1')])

    def test_an_oversize_asset_is_not_listed(self):
        build = self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))
        self._deliver(build, 'a_t_1', size=extension_assets.MAX_SHOT_BYTES + 1)
        self.assertEqual(extension_assets.mark_assets(build), [])

    def test_a_packet_that_defeats_the_parser_lists_none(self):
        build = self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))
        self._deliver(build, 'a_t_1')
        build.packet = {'entries': 'not-a-list'}
        build.save(update_fields=['packet'])
        self.assertEqual(extension_assets.mark_assets(build), [])
