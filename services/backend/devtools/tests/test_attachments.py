"""Chat attachments on the cloud plane (parity §5.2).

The feature existed on the desktop only: ten files in services/orchestrator/, zero
occurrences in services/backend/devtools/. A user who moved from desktop to web
silently lost the ability to attach an image or a log to a conversation.

What these tests hold onto — in the order that matters:

  1. The bytes reach THE MODEL on the attach turn (an attachment the model never
     sees is a file-upload feature, not a chat feature), and only on that turn.
  2. The bytes come back out through a route that goes through Project.access_q,
     so a non-member of the project's workspace gets a 404 and not an image.
  3. A cap breach writes NOTHING — two-phase validation, mirroring
     services/orchestrator/chat.py::_prepare_attachments.
  4. Deleting the project claims the bytes: unreachable at the (soft) delete, gone at
     the purge. They live in a bytea column precisely so the purge is an FK CASCADE
     rather than a filesystem sweep nobody runs.
"""

import base64
import json
import shutil
import tempfile
from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from ..chat_turn_harness import send
from ..factories import mkproject
from ..models import DevToolsAttachment, DevToolsConversation, DevToolsMessage, Project
from ..tasks import purge_deleted_projects

PNG = base64.b64encode(b'\x89PNG\r\n\x1a\n-not-a-real-png-but-real-bytes').decode()
LOG = base64.b64encode(b'boot ok\ncrash: NullPointer\n').decode()


class _Usage:
    input_tokens = 11
    output_tokens = 7


class _TextBlock:
    type = 'text'

    def __init__(self, text):
        self.text = text


class _FakeStream:
    """Enough of the anthropic streaming context manager for the SSE route."""

    stop_reason = 'end_turn'
    usage = _Usage()
    content = [_TextBlock('ok')]
    text_stream = ['ok']

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self


class _FakeStreamMessages:
    def __init__(self, sink):
        self._sink = sink

    def stream(self, **kwargs):
        self._sink.append(kwargs)
        return _FakeStream()


class _FakeStreamClient:
    def __init__(self, sink):
        self.messages = _FakeStreamMessages(sink)


class AttachmentChatBase(TestCase):
    def setUp(self):
        # A WRITABLE STORE ROOT for every attachment test (Phase 4). The bytes a turn
        # writes go to disk under `settings.CHAT_ATTACHMENTS_ROOT`, whose default is the
        # deploy's volume (`/opt/chat-attachments`) — unwritable on a developer's machine
        # and on CI, so the root moves here rather than every suite remembering to.
        root = tempfile.mkdtemp(prefix='chat-att-')
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        settings_patch = override_settings(CHAT_ATTACHMENTS_ROOT=root)
        settings_patch.enable()
        self.addCleanup(settings_patch.disable)
        self.attachments_root = root
        self.user = User.objects.create_user('att-owner', 'att-owner@example.com', 'pw')
        self.project = mkproject(name='Att', github_repo='o/r', owner=self.user)
        self.client = Client()
        self.client.force_login(self.user)
        self.sent = []

    def _chat(self, attachments, message='look at this', conversation_id=None):
        # The model the person picked; the project has no account a default could come from.
        body = {
            'message': message,
            'model': 'claude-haiku-4-5-20251001',
            'attachments': attachments,
        }
        if conversation_id:
            body['conversation_id'] = conversation_id
        with (
            patch('devtools.api._resolve_anthropic_key', return_value='test-key'),
            patch('anthropic.Anthropic', return_value=_FakeStreamClient(self.sent)),
        ):
            return send(self.client, self.project, body)

    @staticmethod
    def _image(data=PNG, name='screenshot.png'):
        return {'kind': 'image', 'media_type': 'image/png', 'name': name, 'data_b64': data}

    @staticmethod
    def _file(data=LOG, name='app.log'):
        return {'kind': 'file', 'media_type': 'text/plain', 'name': name, 'data_b64': data}


class AttachmentReachesTheModelTest(AttachmentChatBase):
    def test_an_image_is_stored_and_sent_as_an_image_block(self):
        resp = self._chat([self._image()])
        self.assertEqual(resp.status_code, 200, resp.content)

        att = DevToolsAttachment.objects.get()
        self.assertEqual(att.project_id, self.project.id)
        self.assertEqual(att.kind, 'image')
        self.assertEqual(att.name, 'screenshot.png')
        # `bytes_out()`, not `.data`: since Phase 5 an upload's bytes live on disk under
        # `chat_store.root()` and the row holds the key. One reader, so a test cannot pin
        # a storage the product has moved off.
        self.assertEqual(att.bytes_out(), base64.b64decode(PNG))
        self.assertTrue(att.storage_key, 'the bytes were not written to the store')
        self.assertEqual(att.size, len(base64.b64decode(PNG)))
        # Stamped to the USER message of this turn — the same shape schema v9 has.
        self.assertEqual(att.message.role, DevToolsMessage.Role.USER)
        self.assertEqual(str(att.conversation_id), resp.json()['conversation_id'])

        content = self.sent[0]['messages'][-1]['content']
        self.assertEqual([b['type'] for b in content], ['text', 'image'])
        self.assertEqual(content[1]['source']['data'], PNG)
        self.assertEqual(content[1]['source']['media_type'], 'image/png')

    def test_a_text_file_is_folded_in_as_a_labelled_text_block(self):
        resp = self._chat([self._file()])
        self.assertEqual(resp.status_code, 200, resp.content)
        blocks = self.sent[0]['messages'][-1]['content']
        self.assertEqual([b['type'] for b in blocks], ['text', 'text'])
        self.assertIn('--- attached file: app.log ---', blocks[1]['text'])
        self.assertIn('crash: NullPointer', blocks[1]['text'])

    def test_the_bytes_are_sent_on_the_attach_turn_only(self):
        """The whole reason the bytes live out-of-line: messages.content keeps the
        typed text, so turn 2 does not re-upload turn 1's screenshot."""
        first = self._chat([self._image()])
        conv_id = first.json()['conversation_id']
        self.sent.clear()
        second = self._chat([], message='and now?', conversation_id=conv_id)
        self.assertEqual(second.status_code, 200, second.content)
        replayed = json.dumps(self.sent[0]['messages'])
        self.assertNotIn(PNG, replayed)
        self.assertIn('and now?', replayed)

    def test_a_turn_with_no_attachments_sends_a_plain_string_content(self):
        """Byte-identical to life before this feature for every existing turn."""
        self._chat([])
        self.assertEqual(self.sent[0]['messages'][-1]['content'], 'look at this')

    def test_transcript_rehydrates_metadata_and_a_working_url(self):
        resp = self._chat([self._image()])
        conv_id = resp.json()['conversation_id']
        msgs = self.client.get(
            f'/api/devtools/conversations/{conv_id}/messages/?project_id={self.project.id}'
        ).json()['messages']
        [att] = [a for m in msgs for a in m['attachments']]
        self.assertEqual(
            (att['kind'], att['name'], att['size']),
            ('image', 'screenshot.png', len(base64.b64decode(PNG))),
        )
        # The url the frontend renders verbatim must actually serve the bytes.
        served = self.client.get(att['url'])
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served.content, base64.b64decode(PNG))
        self.assertEqual(served['Content-Type'], 'image/png')
        # Metadata only — the transcript never carries the bytes.
        self.assertNotIn('data', att)


class AttachmentCapsTest(AttachmentChatBase):
    """Two-phase validation: a rejected send writes NOTHING. Any half-write here
    would leave orphan bytes charged to a turn the model never saw."""

    def _assert_rejected(self, attachments, fragment):
        resp = self._chat(attachments)
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn(fragment, resp.json()['detail'])
        self.assertEqual(DevToolsAttachment.objects.count(), 0)
        self.assertEqual(self.sent, [], 'a rejected turn must never reach the model')

    def test_too_many_attachments(self):
        self._assert_rejected([self._image() for _ in range(7)], 'Too many attachments')

    def test_oversized_attachment(self):
        # 5 MiB + 1 since Phase 5: the desktop's number, on both planes.
        big = base64.b64encode(b'x' * (5 * 1024 * 1024 + 1)).decode()
        self._assert_rejected([self._file(data=big)], 'too large')

    def test_aggregate_cap(self):
        four_mib = base64.b64encode(b'x' * (4 * 1024 * 1024)).decode()
        self._assert_rejected(
            [self._file(data=four_mib, name=f'{i}.log') for i in range(4)],
            'too large together',
        )

    def test_djangos_ceiling_sits_above_our_caps_so_the_refusal_is_always_ours(self):
        """The caps used to be LOWER than the desktop's because a turn is one JSON body and
        Django rejects anything over DATA_UPLOAD_MAX_MEMORY_SIZE before ninja parses it —
        a real 400, but Django's, with no cap named in it. Phase 5 moved the CEILING instead
        of the contract, so this pins the direction rather than a number: the biggest turn
        our own caps allow must still fit the body limit, or the person who attaches six
        legal files gets an anonymous middleware refusal instead of ours."""
        from django.conf import settings

        from ..api import chat_input

        biggest = chat_input._MAX_ATTACHMENTS * chat_input._MAX_ATTACHMENT_BYTES
        self.assertGreater(
            settings.DATA_UPLOAD_MAX_MEMORY_SIZE,
            biggest * 4 // 3,
            'a legal turn base64s to more than Django will parse — raise the ceiling',
        )

    def test_unsupported_kind(self):
        self._assert_rejected(
            [
                {
                    'kind': 'executable',
                    'media_type': 'application/x-elf',
                    'name': 'a.out',
                    'data_b64': LOG,
                }
            ],
            'unsupported type',
        )

    def test_empty_attachment(self):
        self._assert_rejected([self._file(data='')], 'is empty')

    def test_the_last_item_failing_rolls_back_the_earlier_ones(self):
        """Phase 1 validates every item before phase 2 writes any — otherwise a
        good first file lands and the user is told the send failed."""
        self._assert_rejected([self._image(), self._file(data='')], 'is empty')


class AttachmentStreamRouteTest(AttachmentChatBase):
    """The streaming route is the one the UI actually calls. Its guards fire BEFORE
    the StreamingHttpResponse, so a cap breach is a real 400 the client can read —
    not an error frame arriving mid-stream after the bubble already rendered."""

    def _stream(self, attachments):
        with (
            patch('devtools.api._resolve_anthropic_key', return_value='test-key'),
            patch('anthropic.Anthropic', return_value=_FakeStreamClient(self.sent)),
        ):
            resp = self.client.post(
                f'/api/devtools/chat/stream/?project_id={self.project.id}',
                data=json.dumps(
                    {
                        'message': 'see this',
                        'model': 'claude-haiku-4-5-20251001',
                        'attachments': attachments,
                    }
                ),
                content_type='application/json',
            )
            if resp.status_code == 200:
                resp.body = b''.join(resp.streaming_content)
            return resp

    def test_a_cap_breach_is_a_pre_stream_400(self):
        resp = self._stream([self._image() for _ in range(7)])
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn('Too many attachments', resp.json()['detail'])
        self.assertEqual(DevToolsAttachment.objects.count(), 0)

    def test_an_accepted_attachment_is_persisted_and_streamed_to_the_model(self):
        resp = self._stream([self._image()])
        self.assertEqual(resp.status_code, 200, getattr(resp, 'body', b''))
        self.assertIn(b'delta', resp.body)
        att = DevToolsAttachment.objects.get()
        self.assertEqual(att.bytes_out(), base64.b64decode(PNG))
        self.assertEqual(att.message.role, DevToolsMessage.Role.USER)
        content = self.sent[0]['messages'][-1]['content']
        self.assertEqual([b['type'] for b in content], ['text', 'image'])
        self.assertEqual(content[1]['source']['data'], PNG)


class AttachmentAccessControlTest(TestCase):
    """Project.access_q is the ONE access predicate; the serve route goes through
    it (via get_project_or_404) rather than trusting the attachment id."""

    def setUp(self):
        self.owner = User.objects.create_user('att-a', 'att-a@example.com', 'pw')
        self.stranger = User.objects.create_user('att-b', 'att-b@example.com', 'pw')
        self.project = mkproject(name='A', github_repo='o/a', owner=self.owner)
        self.other = mkproject(name='B', github_repo='o/b', owner=self.stranger)
        conv = DevToolsConversation.objects.create(
            model='claude-haiku-4-5-20251001', owner=self.owner, project=self.project
        )
        msg = DevToolsMessage.objects.create(
            conversation=conv, role=DevToolsMessage.Role.USER, content='secret'
        )
        self.att = DevToolsAttachment.objects.create(
            project=self.project,
            conversation=conv,
            message=msg,
            kind='image',
            media_type='image/png',
            name='secret.png',
            data=b'\x89PNG-private',
            size=12,
        )
        self.url = f'/api/devtools/attachments/{self.att.id}/?project_id={self.project.id}'

    def test_the_owner_gets_the_bytes(self):
        self.client.force_login(self.owner)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.content, b'\x89PNG-private')

    def test_a_non_member_cannot_fetch_another_projects_attachment(self):
        """The headline of this item: no workspace membership, no bytes — and a
        404, so the boundary does not announce that the id exists."""
        self.client.force_login(self.stranger)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 404)
        self.assertNotIn(b'PNG-private', resp.content)

    def test_a_non_member_cannot_launder_it_through_their_own_project(self):
        """Naming a project you CAN reach must not fetch an attachment belonging to
        one you cannot — the id is scoped to the project, not just authenticated."""
        self.client.force_login(self.stranger)
        resp = self.client.get(
            f'/api/devtools/attachments/{self.att.id}/?project_id={self.other.id}'
        )
        self.assertEqual(resp.status_code, 404)
        self.assertNotIn(b'PNG-private', resp.content)

    def test_anonymous_is_refused(self):
        resp = Client().get(self.url)
        self.assertIn(resp.status_code, (401, 403))
        self.assertNotIn(b'PNG-private', resp.content)

    def test_a_non_image_is_served_as_an_opaque_download(self):
        """The route answers on the app's own origin, so a user-chosen text/html
        must never come back as text/html — that is stored XSS against everyone
        else in the workspace."""
        conv = DevToolsConversation.objects.create(
            model='claude-haiku-4-5-20251001', owner=self.owner, project=self.project
        )
        msg = DevToolsMessage.objects.create(
            conversation=conv, role=DevToolsMessage.Role.USER, content='x'
        )
        evil = DevToolsAttachment.objects.create(
            project=self.project,
            conversation=conv,
            message=msg,
            kind='file',
            media_type='text/html',
            name='r"epo<rt>.html',
            data=b'<script>alert(1)</script>',
            size=25,
        )
        self.client.force_login(self.owner)
        resp = self.client.get(f'/api/devtools/attachments/{evil.id}/?project_id={self.project.id}')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/octet-stream')
        self.assertEqual(resp['X-Content-Type-Options'], 'nosniff')
        self.assertTrue(resp['Content-Disposition'].startswith('attachment;'))
        self.assertNotIn('"', resp['Content-Disposition'].split('filename=')[1][1:-1])

    def test_an_unknown_id_is_a_404_not_a_500(self):
        self.client.force_login(self.owner)
        for bad in ('00000000-0000-0000-0000-000000000000', 'not-a-uuid'):
            resp = self.client.get(f'/api/devtools/attachments/{bad}/?project_id={self.project.id}')
            self.assertEqual(resp.status_code, 404, bad)

    def test_deleting_the_project_claims_its_attachments(self):
        """Bytes in a bytea column so the purge is an FK CASCADE. The `twinstore` files that
        outlived their projects are the failure mode being avoided — that store is gone
        (deleted with preview, 2026-09-20), the way it failed is why this test exists.

        Delete is soft: from that moment nobody is served the bytes, and once the grace period
        has passed the purge takes the project and its attachments with it."""
        self.client.force_login(self.owner)
        resp = self.client.delete(f'/api/devtools/projects/{self.project.id}/')
        self.assertEqual(resp.status_code, 204, resp.content)
        self.project.refresh_from_db()
        self.assertIsNotNone(self.project.deleted_at)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 404)
        self.assertNotIn(b'PNG-private', resp.content)

        Project.objects.filter(id=self.project.id).update(
            deleted_at=timezone.now() - timedelta(days=settings.PROJECT_PURGE_GRACE_DAYS + 1)
        )
        purge_deleted_projects()
        self.assertFalse(Project.objects.filter(id=self.project.id).exists())
        self.assertFalse(DevToolsAttachment.objects.filter(id=self.att.id).exists())
