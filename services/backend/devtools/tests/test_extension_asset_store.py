"""The store and the byte checks, with no HTTP in sight.

Split out of `test_extension_assets.py` at the 500-line ceiling, along the seam the two
halves already had: those tests drive the ROUTES (auth, binding, sweeping, reading back),
these drive the pure functions underneath them — where the key comes from, what the magic
bytes say, and which ceilings hold. `extension_asset_store` and the check helpers are
deliberately ORM-free and request-free, which is what lets these run with no fixtures.

Run from services/:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_asset_store
"""

import hashlib
import os
import shutil
import tempfile
from unittest import mock

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.test import TestCase

from devtools.extension import asset_store as extension_asset_store
from devtools.extension import assets as extension_assets

# Real containers, byte for byte — the sniff is the thing under test, so a stand-in
# would test the stand-in.
WEBP = b'RIFF' + b'\x00\x00\x00\x00' + b'WEBPVP8 ' + b'\x11' * 64
PNG = b'\x89PNG\r\n\x1a\n' + b'\x22' * 64
JPEG = b'\xff\xd8\xff\xe0' + b'\x33' * 64


class StoreUnitTests(TestCase):
    """The seam itself — no database, no HTTP. These are the assertions the S3
    implementation will have to keep passing unchanged."""

    def test_the_root_is_one_env_settable_constant(self):
        with mock.patch.dict(os.environ, {extension_asset_store.ROOT_ENV: '/mnt/elsewhere'}):
            self.assertEqual(extension_asset_store.root(), '/mnt/elsewhere')
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(extension_asset_store.root(), extension_asset_store.DEFAULT_ROOT)

    def test_the_key_is_relative_owner_sharded_and_named_by_the_sniffed_type(self):
        key = extension_asset_store.key_for(7, 'as_1', 'image/png')
        self.assertFalse(os.path.isabs(key))
        # SHARDED BY OWNER, because neither project nor build is knowable when the bytes
        # arrive — the packet that answers both has not been sent yet.
        self.assertEqual(key, 'u7/as_1.png')

    def test_the_minted_id_is_unguessable_and_carries_no_nonce(self):
        # The old key carried a nonce because the CLIENT minted a predictable id. The store
        # mints it now, so the id is already the unguessable part.
        a, b = extension_asset_store.mint_asset_id(), extension_asset_store.mint_asset_id()
        self.assertNotEqual(a, b)
        self.assertTrue(a.startswith('as_'))
        self.assertEqual(extension_asset_store.key_for(7, a, 'image/png'), f'u7/{a}.png')

    def test_a_traversing_id_cannot_escape_the_root(self):
        key = extension_asset_store.key_for(7, 'as/../../1', 'image/webp')
        self.assertNotIn('..', key)
        self.assertEqual(len(key.split('/')), 2)
        self.assertEqual(key.split('/')[0], 'u7')

    def test_put_open_exists_delete_round_trip(self):
        d = tempfile.mkdtemp(prefix='extassets-')
        self.addCleanup(shutil.rmtree, d, True)
        with mock.patch.dict(os.environ, {extension_asset_store.ROOT_ENV: d}):
            key = extension_asset_store.key_for(1, 'a', 'image/webp')
            self.assertFalse(extension_asset_store.exists(key))
            extension_asset_store.put(key, WEBP)
            self.assertTrue(extension_asset_store.exists(key))
            with extension_asset_store.open_stream(key) as fh:
                self.assertEqual(fh.read(), WEBP)
            # No `.part` left behind: the write is a rename-over, not an in-place write.
            self.assertEqual([n for _d, _s, f in os.walk(d) for n in f if n.endswith('.part')], [])
            extension_asset_store.delete(key)
            self.assertFalse(extension_asset_store.exists(key))
            extension_asset_store.delete(key)  # deleting twice is not an error

    def test_a_malformed_key_is_refused_rather_than_resolved(self):
        for bad in ('/etc/passwd', '../secrets', 'a/../../b', ''):
            with self.assertRaises(extension_asset_store.AssetStoreError):
                extension_asset_store.put(bad, b'x')


class SniffAndDigestUnitTests(TestCase):
    """The pure half — every branch, no database, no HTTP."""

    def test_sniff_recognises_the_three_accepted_containers(self):
        self.assertEqual(extension_assets.sniff(WEBP), 'image/webp')
        self.assertEqual(extension_assets.sniff(PNG), 'image/png')
        self.assertEqual(extension_assets.sniff(JPEG), 'image/jpeg')

    def test_sniff_refuses_svg_and_truncated_riff_headers(self):
        # SVG is a script container and this route's read half answers on our own origin.
        self.assertIsNone(extension_assets.sniff(b'<svg xmlns="http://www.w3.org/2000/svg">'))
        # Short RIFF: must fall through, not IndexError.
        self.assertIsNone(extension_assets.sniff(b'RIFF\x00\x00\x00'))
        self.assertIsNone(extension_assets.sniff(b''))

    def test_verify_digest_distinguishes_absent_from_wrong(self):
        good = hashlib.sha256(WEBP).hexdigest()
        self.assertTrue(extension_assets.verify_digest(WEBP, good))
        # Absent, sentinel, and not-64-hex are all "not provided" — never a mismatch.
        self.assertFalse(extension_assets.verify_digest(WEBP, ''))
        self.assertFalse(extension_assets.verify_digest(WEBP, extension_assets.NO_DIGEST))
        self.assertFalse(extension_assets.verify_digest(WEBP, 'ABC'))
        with self.assertRaises(extension_assets.AssetError):
            extension_assets.verify_digest(WEBP, 'a' * 64)

    def test_check_room_holds_both_build_ceilings(self):
        extension_assets.check_room(0, 0, 1024)
        with self.assertRaises(extension_assets.AssetError):
            extension_assets.check_room(extension_assets.MAX_ASSETS_PER_BUILD, 0, 1)
        with self.assertRaises(extension_assets.AssetError):
            extension_assets.check_room(1, extension_assets.MAX_BUILD_ASSET_BYTES, 1)

    def test_check_unclaimed_room_holds_both_per_user_ceilings(self):
        # The wall an upload hits before any packet exists to check it against.
        extension_assets.check_unclaimed_room(0, 0, 1024)
        with self.assertRaises(extension_assets.AssetError):
            extension_assets.check_unclaimed_room(extension_assets.MAX_UNCLAIMED_ASSETS, 0, 1)
        with self.assertRaises(extension_assets.AssetError):
            extension_assets.check_unclaimed_room(1, extension_assets.MAX_UNCLAIMED_BYTES, 1)
