"""The cloud plane's chat-attachment store: bytes on DISK, the row holding the key
(GENERAL_CHAT_SPLIT Phase 4, D3a — R412; the store Phase 5's uploads land in too).

DB-GATED for the model half; the store half needs nothing but a tmpdir.
Run: infra/scripts/backend_tests.sh devtools.tests.test_chat_store

What this holds onto, in the order that matters:

  1. the ROW carries a relative key and never an absolute path — an absolute path in a row
     breaks the day the mount moves, and a relative key is already an S3 object key;
  2. a key out of the database cannot traverse. `read`/`delete` take whatever last wrote
     the row, and a row is only as trustworthy as that;
  3. the FILE DIES WITH THE ROW, on every delete path including a project CASCADE. That is
     the half of the old bytea argument that was real, and the failure `twinstore` had;
  4. a LEGACY bytea row still serves. Nothing migrates the attachments written before this,
     so `bytes_out()` has to read either — a store that silently 404s every old image would
     be a worse regression than the column it replaced.
"""

import os
import shutil
import tempfile

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from .. import chat_store
from ..factories import mkproject
from ..models import DevToolsAttachment, DevToolsConversation, DevToolsMessage, Project

CSV = b'id,name\n1,a\n'


class StoreBase(TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='chat-store-')
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        patch = override_settings(CHAT_ATTACHMENTS_ROOT=self.root)
        patch.enable()
        self.addCleanup(patch.disable)

    def _files(self):
        return [os.path.join(d, f) for d, _, fs in os.walk(self.root) for f in fs]


class TheKeyAndTheBytes(StoreBase):
    def test_a_key_is_relative_sharded_by_project_and_the_write_is_atomic(self):
        key = chat_store.key_for(7, 'abc-123')
        self.assertEqual(key, 'p7/abc-123')
        self.assertFalse(key.startswith('/'), 'an absolute path in a row breaks on remount')
        chat_store.put(key, CSV)
        self.assertEqual(self._files(), [os.path.join(self.root, 'p7', 'abc-123')])
        self.assertEqual(chat_store.read(key), CSV)
        self.assertTrue(chat_store.exists(key))

    def test_a_minted_key_is_unguessable_when_no_id_is_given(self):
        first, second = chat_store.key_for(1), chat_store.key_for(1)
        self.assertNotEqual(first, second)
        self.assertTrue(first.startswith('p1/'))

    def test_a_partial_file_is_never_left_under_a_key_the_database_believes_in(self):
        chat_store.put(chat_store.key_for(1, 'a'), CSV)
        self.assertEqual([os.path.basename(f) for f in self._files()], ['a'], self._files())

    def test_a_malformed_key_out_of_a_row_is_refused_rather_than_followed(self):
        for bad in ('../../etc/passwd', '/etc/passwd', 'p1/../../x', '', '.hidden'):
            with self.subTest(bad):
                with self.assertRaises(chat_store.ChatStoreError):
                    chat_store.read(bad)
                self.assertFalse(chat_store.exists(bad))

    def test_a_missing_file_is_a_store_error_carrying_a_path_free_reason(self):
        with self.assertRaises(chat_store.ChatStoreError) as caught:
            chat_store.read(chat_store.key_for(1, 'gone'))
        # `strerror` is what reaches a person (`llm_core.outputs.store_failure`); the
        # message itself may name the path, and only the log ever sees it.
        self.assertEqual(caught.exception.strerror, 'No such file or directory')

    def test_delete_is_idempotent_because_it_runs_from_a_signal(self):
        key = chat_store.key_for(1, 'a')
        chat_store.put(key, CSV)
        chat_store.delete(key)
        chat_store.delete(key)
        chat_store.delete('')
        self.assertEqual(self._files(), [])


class TheRowOwnsTheFile(StoreBase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user('store-owner', 'store@example.com', 'pw')
        self.project = mkproject(name='Store', github_repo='o/r', owner=self.user)
        self.conversation = DevToolsConversation.objects.create(
            owner=self.user, project=self.project, title='t'
        )
        self.message = DevToolsMessage.objects.create(
            conversation=self.conversation, role=DevToolsMessage.Role.USER, content='hi'
        )

    def _att(self, *, on_disk=True):
        att = DevToolsAttachment(
            project=self.project,
            conversation=self.conversation,
            message=self.message,
            kind=DevToolsAttachment.Kind.FILE,
            media_type='text/csv',
            name='users.csv',
            size=len(CSV),
        )
        if on_disk:
            att.storage_key = chat_store.key_for(self.project.id, att.id)
            chat_store.put(att.storage_key, CSV)
        else:
            att.data = CSV
        att.save()
        return att

    def test_bytes_out_reads_whichever_store_the_row_uses(self):
        self.assertEqual(self._att(on_disk=True).bytes_out(), CSV)
        # THE LEGACY ROW: written before Phase 4, bytes in the column, nothing migrates it.
        self.assertEqual(self._att(on_disk=False).bytes_out(), CSV)

    def test_deleting_the_attachment_takes_its_file(self):
        att = self._att()
        att.delete()
        self.assertEqual(self._files(), [])

    def test_deleting_the_project_takes_every_file_through_the_cascade(self):
        # The `twinstore` failure, and the reason the receiver exists: a DB CASCADE claims
        # ROWS. Registering the receiver is also what stops Django fast-deleting, so the
        # rows are loaded and the unlinks actually happen.
        self._att()
        self._att()
        self.assertEqual(len(self._files()), 2)
        Project.objects.filter(id=self.project.id).delete()
        self.assertEqual(DevToolsAttachment.objects.count(), 0)
        self.assertEqual(self._files(), [])

    def test_a_row_whose_file_is_gone_is_served_as_not_found_never_a_500(self):
        att = self._att()
        os.unlink(os.path.join(self.root, att.storage_key))
        client = Client()
        client.force_login(self.user)
        got = client.get(f'/api/devtools/attachments/{att.id}/?project_id={self.project.id}')
        self.assertEqual(got.status_code, 404)
