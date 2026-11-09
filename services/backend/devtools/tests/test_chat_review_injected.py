"""A model that cannot call tools is handed the workstream's diff as text, and reviews it.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_review_injected
    infra/scripts/backend_tests.sh devtools.tests.test_chat_review_injected

The project's own model server said it cannot call tools (`tool_support: no-tools`), so
there is no `get_diff` to offer. The same diff is read before the turn and rides the end
of the prompt, under a budget. Pinned:

  * the text is the committed patches, with the instructions written for this delivery
    last, and no tool offered;
  * a file the budget cut is NAMED as not included, and naming it in the answer is not a
    review of it;
  * when not one patch fits, the send is refused before the turn and nothing is written.
"""

from unittest.mock import patch

from django.test import override_settings, tag

from llm_core.prompts.chat import REVIEW_MODE_INSTRUCTIONS_INJECTED
from llm_core.providers.vendor_tools import RoundResult

from .. import chat_review
from ..chat_review_harness import fence, frames, review
from ..endpoint_checks_harness import passed
from ..local_folder_harness import _Folder
from ..models import DevToolsConversation, DevToolsMessage, ProjectCredential
from .test_chat_all_models import SERVED, shipped

PRICING, CUT = 'app/pricing.py', 'app/new_name.py'


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class HandedTheDiffAsText(_Folder):
    def setUp(self):
        super().setUp()
        ProjectCredential.objects.create(
            project=self.project,
            endpoint={
                'base_url': 'http://127.0.0.1:9',
                'auth_token': 'tok-my-box',
                'models': ['stub-model'],
                'tool_support': 'no-tools',
                'checks': passed('stub-model'),
            },
        )

    def turn(self, answer, **env):
        """One Review on the server: `(what the server was asked, the done frame)`."""
        said = RoundResult(answer, [], 'end_turn', 'stub-model', 4000, 200)
        with (
            shipped(**env),
            patch('llm_core.providers.vendor_tools.tool_round', return_value=said) as asked,
        ):
            res = review(self, model=SERVED)
            if res.status_code != 200:
                return res, asked
            done = frames(res)[-1]
        (call,) = asked.call_args_list
        return call, done

    def test_a_server_that_cannot_call_tools_is_handed_the_diff_as_text(self):
        call, done = self.turn(fence(1, [PRICING]))
        prompt = call.args[3][-1]['content']
        self.assertEqual(call.args[4], [])
        self.assertIn('## The changes you are reviewing', prompt)
        self.assertIn(f'at commit {self.work_sha[:12]}', prompt)
        self.assertIn('+TAX = 5', prompt)
        self.assertNotIn('TAX = 99', prompt)
        self.assertTrue(prompt.endswith(REVIEW_MODE_INSTRUCTIONS_INJECTED))
        self.assertLess(prompt.index('+TAX = 5'), prompt.index('--- REVIEW MODE ---'))
        # huge.txt is larger than the whole budget: said, never silently dropped.
        self.assertIn('**Not included** (diff budget): `huge.txt`.', prompt)
        self.assertEqual(
            done.get('review'),
            {'review_id': done['message_id'], 'findings': 1, 'files_reviewed': [PRICING]},
        )

    def test_a_file_cut_for_budget_is_named_and_cannot_stand_as_reviewed(self):
        call, done = self.turn(fence(1, [CUT]), VARIC_INJECTED_DIFF_CAP='600')
        prompt = call.args[3][-1]['content']
        self.assertIn('**Not included** (diff budget): `app/new_name.py`, `huge.txt`.', prompt)
        self.assertNotIn('+line 39', prompt)
        self.assertIn('+TAX = 5', prompt)
        self.assertNotIn('review', done)
        self.assertNotIn('shape_miss', done)
        # A file whose patch WAS handed over is still a review.
        _, done = self.turn(fence(0, [PRICING]), VARIC_INJECTED_DIFF_CAP='600')
        self.assertEqual(done['review']['files_reviewed'], [PRICING])

    def test_a_name_written_the_way_a_diff_writes_it_still_counts(self):
        for written in (f'./{PRICING}', f'a/{PRICING}', f'b/{PRICING}', f'`{PRICING}`'):
            with self.subTest(written=written):
                _, done = self.turn(fence(1, [written, 'not/handed/over.py']))
                self.assertEqual(done['review']['files_reviewed'], [PRICING])

    def test_a_patch_with_a_code_fence_in_it_cannot_close_its_own_block(self):
        fenced = {'head_sha': self.work_sha, 'truncated': False}
        fenced['patch'] = '@@ -1 +1,3 @@\n+```python\n+x = 1\n+````'
        with patch.object(chat_review.stream_diff, 'file_patch', return_value=fenced):
            call, _ = self.turn(fence(0, [PRICING]))
        prompt = call.args[3][-1]['content']
        opener = prompt.split(f'### `{PRICING}`\n\n')[1].split('diff\n')[0]
        self.assertGreater(len(opener), 4, opener)
        self.assertIn(f'+````\n{opener}\n', prompt)

    def refused(self, res, asked, detail):
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()['detail'], detail)
        asked.assert_not_called()
        self.assertEqual(DevToolsConversation.objects.count(), 0)
        self.assertEqual(DevToolsMessage.objects.count(), 0)

    def test_a_branch_that_moved_while_it_was_read_is_refused_as_that(self):
        moved = {'head_sha': 'f' * 40, 'patch': '@@ -1 +1 @@\n-a\n+b', 'truncated': False}
        with patch.object(chat_review.stream_diff, 'file_patch', return_value=moved):
            res, asked = self.turn(fence(1, [PRICING]))
        self.refused(res, asked, chat_review.MOVED)

    def test_a_diff_that_could_not_be_read_is_refused_with_the_readers_sentence(self):
        gone = chat_review.stream_diff.Unavailable('The folder went away.')
        with patch.object(chat_review.stream_diff, 'file_patch', side_effect=gone):
            res, asked = self.turn(fence(1, [PRICING]))
        self.refused(res, asked, f'{chat_review.UNREADABLE} The folder went away.')

    def test_what_was_left_out_says_why_it_was_left_out(self):
        real = chat_review.stream_diff.file_patch

        def reader(project, stream, path):
            if path == 'app/new.py':
                raise chat_review.stream_diff.Unavailable('The folder went away.')
            got = real(project, stream, path)
            return {**got, 'head_sha': 'f' * 40} if path == CUT else got

        with patch.object(chat_review.stream_diff, 'file_patch', side_effect=reader):
            call, _ = self.turn(fence(1, [PRICING]))
        prompt = call.args[3][-1]['content']
        self.assertIn('**Not included** (diff budget): `huge.txt`.', prompt)
        self.assertIn('**Not included** (could not be read): `app/new.py`.', prompt)
        self.assertIn(f'**Not included** (the branch moved while it was read): `{CUT}`.', prompt)
        self.assertIn('+TAX = 5', prompt)

    def test_when_no_patch_fits_the_send_is_refused_before_the_turn(self):
        with patch.object(chat_review, '_injected_cap', return_value=10):
            res, asked = self.turn(fence(1, [PRICING]))
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()['detail'], chat_review.NO_FIT)
        asked.assert_not_called()
        self.assertEqual(DevToolsConversation.objects.count(), 0)
        self.assertEqual(DevToolsMessage.objects.count(), 0)
