"""A chat Review on a project on this computer: it reads the workstream's real changes.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_review_route
    infra/scripts/backend_tests.sh devtools.tests.test_chat_review_route

A REAL git folder (`local_folder_harness`), the real `/chat/stream/` route, the real box
agent and the real `get_diff`. Only the model is scripted. Pinned:

  * what the model is handed is what the Changes pane shows for that workstream: the same
    files, the committed patch, never the uncommitted edit in the folder;
  * the review card lands only when the turn READ the diff and ended in a usable block;
  * a branch that moves mid-review stops the reading;
  * arming Review moves nothing in the request but its tail and one tool.
"""

import os
import subprocess
import sys
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase, override_settings, tag

from .. import chat_review
from ..chat_review_harness import (
    MODEL,
    REVIEW_MODE_INSTRUCTIONS,
    fence,
    frames,
    on_a_key,
    review,
)
from ..local_folder_harness import WORK, _Folder, _git

PRICING = 'app/pricing.py'


def listed(summary: str) -> list:
    """The paths a `get_diff` summary names, in its order."""
    return [line.split()[1] for line in summary.splitlines() if line.startswith('  ')]


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class AReviewReadsTheRealDiff(_Folder):
    def test_a_review_reads_what_the_changes_pane_shows_and_lands_its_card(self):
        model = on_a_key(
            self,
            self.project,
            ('get_diff', {}),
            ('get_diff', {'path': PRICING}),
            fence(1, [PRICING]),
        )
        res = review(self)
        self.assertEqual(res.status_code, 200, getattr(res, 'content', b''))
        done = frames(res)[-1]
        summary, patch = model.results()
        self.assertEqual(listed(summary), [f['path'] for f in self.changes().json()['files']])
        self.assertIn('+TAX = 5', patch)
        self.assertNotIn('TAX = 99', patch)
        self.assertTrue(model.prompt().endswith(REVIEW_MODE_INSTRUCTIONS))
        self.assertEqual(
            done.get('review'),
            {'review_id': done['message_id'], 'findings': 1, 'files_reviewed': [PRICING]},
        )
        self.assertNotIn('shape_miss', done)

    def test_a_review_that_never_read_the_diff_is_prose_with_no_card(self):
        model = on_a_key(self, self.project, fence(1, [PRICING]))
        done = frames(review(self))[-1]
        self.assertEqual(len(model.asked), 1)
        self.assertTrue(done['done'])
        self.assertNotIn('review', done)
        self.assertNotIn('shape_miss', done)

    def test_a_review_with_no_usable_block_says_the_shape_was_missed(self):
        model = on_a_key(self, self.project)
        bad_count = fence(1, [PRICING]).replace('"findings": 1', '"findings": true')
        for answer, reason in (('It looks fine to me.', 'absent'), (bad_count, 'bad_findings')):
            with self.subTest(reason=reason):
                model.script(('get_diff', {}), answer)
                done = frames(review(self))[-1]
                self.assertEqual(
                    done.get('shape_miss'), {'mode': 'review', 'reason': reason, 'model': MODEL}
                )
                self.assertEqual(list(done)[-2:], ['shape_miss', 'context'])
                self.assertNotIn('review', done)

    def test_a_branch_that_moves_mid_review_stops_the_reading(self):
        def the_branch_moves():
            _git(self.repo, 'branch', '-f', WORK, 'main')
            return ('get_diff', {'path': PRICING})

        model = on_a_key(
            self, self.project, ('get_diff', {}), the_branch_moves, ('get_diff', {}), 'I stopped.'
        )
        frames(review(self))
        _summary, patch, again = model.results()
        moved_to = _git(self.repo, 'rev-parse', 'main')[:12]
        for result in (patch, again):
            self.assertTrue(result.startswith('[stale]'), result)
            self.assertIn(moved_to, result)
            self.assertNotIn('TAX', result)

    def test_nothing_but_the_tail_and_one_tool_changes_when_review_is_armed(self):
        model = on_a_key(self, self.project, 'plain answer')
        frames(review(self, mode=''))
        (plain,) = model.asked
        model.script(fence(0, []))
        frames(review(self))
        (armed,) = model.asked
        self.assertEqual(armed['system'], plain['system'])
        self.assertEqual(armed['messages'][:-1], plain['messages'][:-1])
        self.assertEqual(
            armed['messages'][-1]['content'],
            f'{plain["messages"][-1]["content"]}\n\n{REVIEW_MODE_INSTRUCTIONS}',
        )
        self.assertEqual(armed['tools'][:-1], plain['tools'])
        self.assertEqual(armed['tools'][-1]['name'], 'get_diff')

    def test_a_file_outside_the_diff_is_empty_not_evidence(self):
        model = on_a_key(
            self,
            self.project,
            ('get_diff', {'path': 'later_on_main.txt'}),
            ('get_diff', {'path': 'logo.bin'}),
            fence(1, ['logo.bin']),
        )
        done = frames(review(self))[-1]
        outside, binary = model.results()
        self.assertEqual(outside, chat_review.NOT_LISTED.format(path='later_on_main.txt'))
        self.assertTrue(binary.startswith('[empty]'), binary)
        self.assertNotIn('review', done)
        self.assertNotIn('shape_miss', done)

    def test_reading_only_the_file_list_is_not_a_review(self):
        model = on_a_key(
            self, self.project, ('get_diff', {}), fence(3, ['not/in/diff.py', PRICING])
        )
        done = frames(review(self))[-1]
        self.assertIn(PRICING, model.results()[0])
        self.assertNotIn('review', done)
        self.assertNotIn('shape_miss', done)

    def test_the_card_names_only_the_files_whose_patch_was_read(self):
        claimed = ['not/in/diff.py', f'`./{PRICING}`', 'app/new.py', f'b/{PRICING}']
        on_a_key(self, self.project, ('get_diff', {'path': f'./{PRICING}'}), fence(2, claimed))
        done = frames(review(self))[-1]
        self.assertEqual(
            done.get('review'),
            {'review_id': done['message_id'], 'findings': 2, 'files_reviewed': [PRICING]},
        )

    def test_a_folder_or_a_path_that_is_not_text_reads_nothing(self):
        long = 'x/' * 400
        model = on_a_key(
            self,
            self.project,
            ('get_diff', {'path': 'app'}),
            ('get_diff', {'path': ['app/pricing.py']}),
            ('get_diff', {'path': long}),
            fence(1, [PRICING]),
        )
        with patch.object(chat_review.stream_diff, 'file_patch') as reader:
            done = frames(review(self))[-1]
        reader.assert_not_called()
        folder, not_text, too_long = model.results()
        self.assertEqual(folder, chat_review.NOT_LISTED.format(path='app'))
        for result in (not_text, too_long):
            self.assertTrue(result.startswith('[error] '), result)
            self.assertLess(len(result), 400)
        self.assertNotIn('TAX', folder + not_text + too_long)
        self.assertNotIn('review', done)


@tag('desktop')
class TheDiffReaderImportsFirst(SimpleTestCase):
    def test_either_module_is_importable_before_anything_else_of_the_app(self):
        for module in ('devtools.stream_diff', 'devtools.chat_review'):
            with self.subTest(module=module):
                done = subprocess.run(
                    [sys.executable, '-c', f'import django; django.setup(); import {module}'],
                    cwd=settings.BASE_DIR,
                    env=os.environ,
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                self.assertEqual(done.returncode, 0, done.stderr[-800:])
