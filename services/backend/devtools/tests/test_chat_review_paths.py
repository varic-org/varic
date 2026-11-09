"""A Review is the same review whichever way the turn runs.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_review_paths
    infra/scripts/backend_tests.sh devtools.tests.test_chat_review_paths

`test_chat_review_route` drives a project on its own Anthropic API key. The two other ways
a turn runs are held here: the Claude subscription (the CLI, offered the backend's tools by
proxy) and another vendor's model that can call tools. Each is offered `get_diff`, reads
the same real folder through it, and lands the card.
"""

import threading
from unittest.mock import patch

from django.test import override_settings, tag

from llm_core.providers.vendor_tools import RoundResult

from ..chat_review_harness import fence, frames, review
from ..local_folder_harness import WORK, _Folder, _git
from ..models import DevToolsMessage, ProjectCredential, RunSession
from ..subscription_harness import FakeSession, _OnTheSubscription
from .test_chat_all_models import GPT, shipped

PRICING = 'app/pricing.py'


class OnTheSubscription(_OnTheSubscription):
    def setUp(self):
        super().setUp()
        # The workstream's branch, committed and not what the folder has checked out.
        _git(self.repo, 'stash', '-q')
        _git(self.repo, 'checkout', '-q', '-b', WORK)
        (self.repo / 'notes.txt').write_text('committed\non the branch\n')
        _git(self.repo, 'commit', '-qam', 'the work')
        _git(self.repo, 'checkout', '-q', 'main')
        _git(self.repo, 'stash', 'pop', '-q')
        self.stream = RunSession.objects.create(
            owner=self.project.owner,
            project=self.project,
            name='S',
            auto_close=False,
            status=RunSession.Status.ACTIVE,
            base_branch=WORK,
        )
        self.addCleanup(self.settle)

    def settle(self):
        """A turn's thread left alive holds a database connection past its test."""
        for thread in threading.enumerate():
            if thread.name in ('varic-chat-turn', 'varic-subscription-turn'):
                thread.join(10)

    def test_the_cli_is_offered_get_diff_and_reads_the_same_diff(self):
        read = []

        def the_cli(session):
            read.append([t['name'] for t in session.sources.tools()])
            read.append(session.sources.call('get_diff', {}))
            read.append(session.sources.call('get_diff', {'path': 'notes.txt'}))
            return fence(1, ['notes.txt'])

        FakeSession.script = staticmethod(the_cli)
        got = frames(review(self))
        offered, (summary, _), (patch_text, _) = read
        self.assertEqual(offered[-1], 'get_diff')
        self.assertIn('notes.txt', summary)
        self.assertIn('+on the branch', patch_text)
        self.assertNotIn('edited, not committed', patch_text)
        self.assertEqual(
            [f['status'] for f in got if 'status' in f],
            ["Reading this workstream's changes...", 'Reading the changes to notes.txt...'],
        )
        done = got[-1]
        self.assertEqual(
            done.get('review'),
            {'review_id': done['message_id'], 'findings': 1, 'files_reviewed': ['notes.txt']},
        )
        self.assertEqual(DevToolsMessage.objects.get(pk=done['message_id']).role, 'assistant')


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class OnAVendor(_Folder):
    def test_a_server_that_calls_tools_gets_the_tool(self):
        ProjectCredential.objects.create(
            project=self.project, extra_provider_keys={'openai': 'sk-oai-mine'}
        )
        rounds = [
            RoundResult('', [{'id': 't1', 'name': 'get_diff', 'input': {}}], 'tool_use', GPT, 9, 9),
            RoundResult(
                '',
                [{'id': 't2', 'name': 'get_diff', 'input': {'path': PRICING}}],
                'tool_use',
                GPT,
                9,
                9,
            ),
            RoundResult(fence(1, [PRICING]), [], 'end_turn', GPT, 9, 9),
        ]
        with (
            shipped(),
            patch('llm_core.providers.vendor_tools.tool_round', side_effect=rounds) as asked,
        ):
            res = review(self, model=GPT)
            self.assertEqual(res.status_code, 200, getattr(res, 'content', b''))
            got = frames(res)
        self.assertEqual(asked.call_args_list[0].args[4][-1]['name'], 'get_diff')
        handed_back = str(asked.call_args_list[-1].args[3])
        self.assertIn('+TAX = 5', handed_back)
        self.assertNotIn('TAX = 99', handed_back)
        done = got[-1]
        self.assertEqual(
            done.get('review'),
            {'review_id': done['message_id'], 'findings': 1, 'files_reviewed': [PRICING]},
        )
