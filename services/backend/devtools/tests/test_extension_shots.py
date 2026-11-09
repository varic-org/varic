"""The designer's screenshot reaching the agent that looks for the code.

WHAT THESE TESTS ARE WORTH. They prove the PLUMBING: that the bytes come off the volume,
that a stale delivery flag no longer hides a crop that arrived, that a still-uploading crop
is waited for rather than missed, and that the picture leaves as a real Anthropic image
block. None of it is evidence that seeing the page helps the agent find the right line —
`docs/BUILDING_SMART_FEATURES.md` R1, and only `resolver_core/tests/test_real_model.py` can
answer that.

THE ONE THAT MATTERS MOST is `test_a_delivered_crop_is_found_although_the_packet_still_says
_pending`. The packet is submitted BEFORE its crops upload (the ingest cap is 1 MiB), the
client flips `delivery` on its own in-page copy when the PUT succeeds, and nothing ever
rewrites `ExtensionBuild.packet`. So the stored packet says `pending_upload` for a crop
sitting perfectly well in storage, and every reader that believed that field treated a
delivered screenshot as an absent one.

DB-GATED: Django TestCases needing the Postgres `db` host (docker compose).

Run:
    cd services/backend && DJANGO_SETTINGS_MODULE=config.settings \\
        python -m unittest devtools.tests.test_extension_shots -v
"""

import base64
import os
import shutil
import tempfile
from unittest import mock

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase
from resolver_core.seams import Shot, Turn

from devtools.extension import asset_store as extension_asset_store
from devtools.extension import model as extension_model
from devtools.extension import resolve as extension_resolve
from devtools.extension import shots as extension_shots
from devtools.models import (
    ExtensionAsset,
    ExtensionBuild,
    Project,
    Workspace,
    WorkspaceMembership,
)

ORIGIN = 'https://app.customer.com'
BUILD_ID = 'bld_01J8XW9K3M2Q7R'
WEBP = b'RIFF' + b'\x00\x00\x00\x00' + b'WEBPVP8 ' + b'\x44' * 64


def packet(**over):
    body = {
        'schema': {'envelope': 1, 'client': '0.3.2'},
        'build_id': BUILD_ID,
        'site': {'origin': ORIGIN},
        'page': {'url': f'{ORIGIN}/pricing', 'path': '/pricing'},
        'assets': [{'asset_id': 'as_1', 'role': 'crop', 'media_type': 'image/webp'}],
        'entries': [
            {
                'entry_id': 'e_1',
                'mode': 'region',
                'intent': {
                    'kind': 'region',
                    # PENDING, as a real stored packet always says — see the module note.
                    'image': {'available': True, 'asset_id': 'as_1', 'delivery': 'pending_upload'},
                },
            }
        ],
    }
    body.update(over)
    return body


class ShotStoreTests(TestCase):
    def setUp(self):
        self.store_root = tempfile.mkdtemp(prefix='extshots-')
        self.addCleanup(shutil.rmtree, self.store_root, True)
        patcher = mock.patch.dict(os.environ, {extension_asset_store.ROOT_ENV: self.store_root})
        patcher.start()
        self.addCleanup(patcher.stop)

        self.user = User.objects.create(username='shots-designer')
        self.workspace = Workspace.objects.create(
            name='shots-w', slug='shots-w', created_by=self.user
        )
        WorkspaceMembership.objects.create(
            workspace=self.workspace, user=self.user, status=WorkspaceMembership.Status.ACTIVE
        )
        self.project = Project.objects.create(
            owner=self.user, name='shots-p', github_repo='octo/hello', workspace=self.workspace
        )
        self.build = ExtensionBuild.objects.create(
            project=self.project,
            created_by=self.user,
            build_id=BUILD_ID,
            idempotency_key=BUILD_ID,
            origin=ORIGIN,
            packet=packet(),
            routes=[],
        )

    def _upload(self, asset_id='as_1', data=WEBP, media_type='image/webp'):
        key = extension_asset_store.key_for(self.user.id, asset_id, media_type)
        extension_asset_store.put(key, data)
        return ExtensionAsset.objects.create(
            build=self.build,
            project=self.project,
            owner=self.user,
            asset_id=asset_id,
            storage_key=key,
            media_type=media_type,
            size=len(data),
            verified=True,
        )

    # -- the bug the seam exists for ------------------------------------------------

    def test_a_delivered_crop_is_found_although_the_packet_still_says_pending(self):
        self._upload()
        got = extension_shots.BuildShotStore(self.build, grace=0).fetch('as_1')
        assert got is not None
        assert got.data == WEBP
        assert got.media_type == 'image/webp'
        # And the packet it was found in spite of still says otherwise:
        assert self.build.packet['entries'][0]['intent']['image']['delivery'] == 'pending_upload'

    def test_the_media_type_comes_from_the_row_not_the_packet(self):
        # The row holds the SNIFFED type; the packet holds the client's claim. A picture
        # sent to an API under the wrong type is a 400 that fails the whole turn.
        self._upload(media_type='image/png', data=b'\x89PNG\r\n\x1a\n' + b'\x11' * 40)
        got = extension_shots.BuildShotStore(self.build, grace=0).fetch('as_1')
        assert got.media_type == 'image/png'

    # -- absence, in each of its several flavours ------------------------------------

    def test_a_crop_that_never_uploaded_is_no_picture_not_an_error(self):
        assert extension_shots.BuildShotStore(self.build, grace=0).fetch('as_1') is None

    def test_a_row_whose_file_is_gone_is_no_picture_not_an_error(self):
        row = self._upload()
        os.unlink(os.path.join(self.store_root, row.storage_key))
        assert extension_shots.BuildShotStore(self.build, grace=0).fetch('as_1') is None

    def test_a_crop_over_the_cap_is_refused_rather_than_paid_for_every_turn(self):
        self._upload(data=b'RIFF' + b'\x00' * 8 + b'x' * (extension_shots.MAX_SHOT_BYTES + 1))
        assert extension_shots.BuildShotStore(self.build, grace=0).fetch('as_1') is None

    def test_an_empty_id_asks_the_database_nothing(self):
        assert extension_shots.BuildShotStore(self.build, grace=0).fetch('') is None

    def test_a_crop_belonging_to_another_build_is_not_reachable(self):
        other = ExtensionBuild.objects.create(
            project=self.project,
            created_by=self.user,
            build_id='bld_other',
            idempotency_key='bld_other',
            origin=ORIGIN,
            packet=packet(build_id='bld_other'),
            routes=[],
        )
        self._upload()  # uploaded against self.build
        assert extension_shots.BuildShotStore(other, grace=0).fetch('as_1') is None

    # -- the race with the upload ----------------------------------------------------

    def test_a_crop_still_uploading_is_waited_for(self):
        """The submit enqueues the resolver and the crops are PUT afterwards, so the two
        race by design. The wait is what turns "usually wins" into "wins"."""
        slept: list = []

        def land(seconds):
            slept.append(seconds)
            if len(slept) == 2:  # arrives mid-wait, as a real upload would
                self._upload()

        store = extension_shots.BuildShotStore(self.build, grace=5, sleep=land)
        got = store.fetch('as_1')
        assert got is not None
        assert len(slept) == 2

    def test_the_wait_is_spent_once_per_build_not_once_per_mark(self):
        slept: list = []
        store = extension_shots.BuildShotStore(self.build, grace=1, sleep=slept.append)
        assert store.fetch('as_1') is None
        spent = len(slept)
        assert spent > 0
        assert store.fetch('as_1') is None
        assert len(slept) == spent  # the budget was already gone; no second wait

    def test_an_old_build_is_not_waited_for_at_all(self):
        # A re-run, or a build whose captures failed months ago. The uploads start the
        # instant the submit returns, so there is nothing left in flight to wait for.
        from datetime import timedelta

        from django.utils import timezone

        old = timezone.now() - timedelta(seconds=extension_shots.UPLOAD_WINDOW_SECONDS + 60)
        ExtensionBuild.objects.filter(pk=self.build.pk).update(created_at=old)
        self.build.refresh_from_db()

        slept: list = []
        store = extension_shots.BuildShotStore(self.build, grace=5, sleep=slept.append)
        assert store.fetch('as_1') is None
        assert slept == []

    def test_an_id_the_packet_never_declared_is_not_waited_for(self):
        # The upload endpoint refuses an undeclared id, so waiting for one is pure delay
        # against a question already answered.
        slept: list = []
        store = extension_shots.BuildShotStore(self.build, grace=5, sleep=slept.append)
        assert store.fetch('as_never_declared') is None
        assert slept == []


class StepSettingTests(TestCase):
    """`screenshots: off` is a COST dial. There is nothing to make safe — the band is
    computed from repo facts either way — so the only thing to pin is that the default is
    to look, and that an unconfigured step gets the default."""

    def test_looking_is_the_default_for_a_step_nobody_opened(self):
        assert extension_resolve.wants_shots(None) is True
        assert extension_resolve.wants_shots({}) is True
        assert extension_resolve.wants_shots({'screenshots': ''}) is True

    def test_off_means_off_however_it_is_cased(self):
        assert extension_resolve.wants_shots({'screenshots': 'off'}) is False
        assert extension_resolve.wants_shots({'screenshots': ' OFF '}) is False

    def test_opting_out_hands_the_loop_no_store_at_all(self):
        # None, not an empty store: `resolve_entry(shots=None)` is the same code path every
        # host without pictures already runs.
        assert extension_resolve.shot_store_for(object(), {'screenshots': 'off'}) is None


class WireFormatTests(TestCase):
    """The picture has to leave as something Anthropic accepts. `_messages` is where a
    `Turn` becomes an API message, and it is the last place the shape can be wrong."""

    def test_a_shot_becomes_a_base64_image_block_before_the_text(self):
        turn = Turn(role='user', text='find this', images=(Shot('as_1', 'image/webp', WEBP),))
        [message] = extension_model._messages([turn])
        kinds = [block['type'] for block in message['content']]
        # IMAGE FIRST: the brief says "attached to this message", which reads as a forward
        # reference if the picture trails the words.
        assert kinds == ['image', 'text']
        source = message['content'][0]['source']
        assert source['media_type'] == 'image/webp'
        assert base64.standard_b64decode(source['data']) == WEBP

    def test_a_turn_with_no_picture_is_the_plain_string_it_always_was(self):
        [message] = extension_model._messages([Turn(role='user', text='find this')])
        assert message['content'] == 'find this'

    def test_a_picture_does_not_disturb_the_tool_result_pairing(self):
        # Tool results are paired POSITIONALLY with the preceding assistant turn's calls.
        # An image turn taking the wrong branch here would be a 400 from the API.
        from resolver_core.seams import ToolCall

        transcript = [
            Turn(role='user', text='brief', images=(Shot('as_1', 'image/webp', WEBP),)),
            Turn(role='assistant', calls=(ToolCall(name='grep', args={}, call_id='c1'),)),
            Turn(role='tool', tool_name='grep', tool_result='hit'),
        ]
        messages = extension_model._messages(transcript)
        assert [m['role'] for m in messages] == ['user', 'assistant', 'user']
        assert messages[-1]['content'][0]['tool_use_id'] == 'c1'
