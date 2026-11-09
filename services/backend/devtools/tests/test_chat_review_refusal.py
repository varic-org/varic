"""A Review that cannot read a diff is refused before it starts, and says why.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_review_refusal
    infra/scripts/backend_tests.sh devtools.tests.test_chat_review_refusal

Every case is a real send to the real route on a project on this computer, and every one
must leave the transcript exactly as it was: no conversation, no message, and the model
never asked. A turn that quietly reviewed nothing while the chip said Review is the
failure this file exists to forbid.
"""

from django.test import override_settings, tag

from .. import chat_review
from ..chat_review_harness import MODEL, fence, on_a_key, review
from ..local_folder_harness import _Folder, _git
from ..models import DevToolsConversation, DevToolsMessage, RunSession


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class AReviewThatCannotReadIsRefused(_Folder):
    def setUp(self):
        super().setUp()
        self.model = on_a_key(self, self.project, ('get_diff', {}), fence(0, []))

    def refused(self, res, status, detail, conversations=0):
        self.assertEqual(res.status_code, status, getattr(res, 'content', b''))
        self.assertEqual(res.json()['detail'], detail)
        self.assertEqual(DevToolsConversation.objects.count(), conversations)
        self.assertEqual(DevToolsMessage.objects.count(), 0)
        self.assertEqual(self.model.asked, [])

    def conversation(self, stream=None):
        return DevToolsConversation.objects.create(
            owner=self.user, project=self.project, model=MODEL, stream=stream
        )

    def test_review_in_general_chat_is_refused_before_anything_is_written(self):
        self.refused(review(self, stream_id=None), 400, chat_review.NEEDS_STREAM)

    def test_a_general_conversation_cannot_be_switched_into_review(self):
        general = self.conversation()
        res = review(self, conversation_id=str(general.id), stream_id=self.stream.id)
        self.refused(res, 400, chat_review.NEEDS_STREAM, conversations=1)

    def test_a_conversation_that_is_not_there_is_not_found(self):
        res = review(self, conversation_id='11111111-2222-3333-4444-555555555555')
        self.refused(res, 404, 'Conversation not found')

    def test_a_closed_workstream_keeps_its_own_refusal(self):
        chat = self.conversation(self.stream)
        self.point_at(status=RunSession.Status.CLOSED)
        res = review(self, conversation_id=str(chat.id))
        self.assertEqual(res.status_code, 409, getattr(res, 'content', b''))
        self.assertEqual(DevToolsMessage.objects.count(), 0)
        self.assertEqual(self.model.asked, [])

    def test_a_workstream_with_no_changes_is_refused_by_name(self):
        _git(self.repo, 'branch', 'runner/fresh', 'main')
        self.point_at(base_branch='runner/fresh')
        self.refused(review(self), 400, chat_review.NO_CHANGES)

    def test_a_branch_that_is_not_in_the_folder_is_refused_with_the_panes_own_sentence(self):
        self.point_at(base_branch='runner/not-there-yet')
        pane = self.changes().json()
        self.assertEqual(pane['state'], 'unavailable')
        self.assertIn('runner/not-there-yet', pane['detail'])
        self.refused(review(self), 400, f'{chat_review.UNREADABLE} {pane["detail"]}')

    def test_a_shipped_workstream_is_refused_with_the_panes_own_sentence(self):
        self.point_at(merge_state=RunSession.MergeState.SHIPPED_TO_BRANCH)
        pane = self.changes().json()
        self.assertEqual(pane['state'], 'shipped')
        self.refused(review(self), 400, f'{chat_review.UNREADABLE} {pane["detail"]}')

    def test_an_unknown_mode_names_both_modes(self):
        self.refused(
            review(self, mode='debug'),
            400,
            "Unknown chat mode: 'debug' — this build supports plan, review.",
        )
