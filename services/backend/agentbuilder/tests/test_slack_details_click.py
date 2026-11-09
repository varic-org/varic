"""What the "Show technical details" button does when somebody presses it.

Split from `test_slack_answers.py` at the 500-line ceiling, and at a real seam: that file
is about what gets POSTED, this one is about the round trip after a click — which is where
the authorisation lives, and where every check has to fail closed.

The tenant check here used to fail OPEN. `owner_team` is None whenever a project's Slack
connection is switched off or the run came from DevTools, and the guard read an absent id
as "no objection" — so the engineering half of any such run was readable from any
workspace. Absent proof is not proof.

THE DESTINATION CHANGED. The reveal was ephemeral by design, so pressing the button got a
private "only visible to you" message when what was wanted was the detail in the
conversation. It posts to the THREAD now, at most once, and the
`response_url` is the fallback rather than the path. Every case below is written from the
presser's side: a press must never produce silence, and a post that did not happen must
never buy silence for the next press either.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_slack_details_click
"""

from unittest.mock import patch

from .. import slack
from ..models import Connection, NodeRun
from ..tasks_slack import DETAILS_ALREADY_IN_THREAD, _reveal_details
from .test_slack_answers import _SlackActionBase


class TheClickPutsTheDetailInTheThread(_SlackActionBase):
    DETAIL = 'cart.ts:41 indexes items[0] on an empty cart.'

    def setUp(self):
        super().setUp()
        self.run.spec = {
            'nodes': [{'id': 'start'}, {'id': 'respond'}, {'id': 'respondreply'}],
            'edges': [],
        }
        self.run.save(update_fields=['spec'])
        NodeRun.objects.create(
            run=self.run,
            node_id='start',
            node_type='trigger',
            outputs={'via': 'slack', 'channel': 'C1', 'thread_ts': '9', 'ts': '9'},
        )
        self.reply = NodeRun.objects.create(
            run=self.run,
            node_id='respondreply',
            node_type='action',
            outputs={'posted': True, 'details': self.DETAIL},
        )

    def _reveal(self, **over):
        kw = {
            'run_id': self.run.id,
            'ref': 'respondreply.details',
            'response_url': 'https://u',
            'channel': 'C1',
            'thread_ts': '9',
            'team_id': 'T1',
        }
        kw.update(over)
        return _reveal_details(**kw)

    def _latched(self):
        self.reply.refresh_from_db()
        return bool(self.reply.outputs.get('details_in_thread'))

    # ── it is bound to the run, the workspace, the thread, and the graph ──────
    def test_a_missing_workspace_id_is_REFUSED_rather_than_waved_through(self):
        """The check was `if team_id and owner_team and team_id != owner_team`, which reads
        an ABSENT id as "no objection". `owner_team` is None whenever the project's Slack
        connection is switched off or the run came from DevTools, so the engineering half of
        any such run was readable from any workspace. Absent proof is not proof."""
        with (
            patch('agentbuilder.slack.post_to_response_url') as P,
            patch('agentbuilder.slack.SlackClient') as C,
        ):
            self.assertEqual(self._reveal(team_id=None), 'wrong tenant')
            Connection.objects.all().delete()  # no connection ⇒ no owner_team
            self.assertEqual(self._reveal(), 'wrong tenant')
        P.assert_not_called()
        C.return_value.post_message.assert_not_called()

    def test_another_workspace_cannot_read_this_runs_detail(self):
        with (
            patch('agentbuilder.slack.post_to_response_url') as P,
            patch('agentbuilder.slack.SlackClient') as C,
        ):
            self.assertEqual(self._reveal(team_id='T2'), 'wrong tenant')
        P.assert_not_called()
        C.return_value.post_message.assert_not_called()

    def test_a_click_from_another_channel_or_thread_is_refused(self):
        """One workspace can hold two projects, so the workspace alone is not fine enough.
        The run knows which channel and thread it was triggered from."""
        with (
            patch('agentbuilder.slack.post_to_response_url') as P,
            patch('agentbuilder.slack.SlackClient') as C,
        ):
            self.assertEqual(self._reveal(channel='C-other'), 'wrong channel')
            self.assertEqual(self._reveal(thread_ts='999'), 'wrong thread')
        P.assert_not_called()
        C.return_value.post_message.assert_not_called()

    def test_a_node_that_is_not_in_this_runs_graph_is_refused(self):
        """The button value is the only thing an interaction tells us about which step it
        means, so a value naming somebody else's step must not become a row lookup."""
        NodeRun.objects.create(
            run=self.run, node_id='sneaky', node_type='action', outputs={'details': 'secret'}
        )
        with (
            patch('agentbuilder.slack.post_to_response_url') as P,
            patch('agentbuilder.slack.SlackClient') as C,
        ):
            self.assertEqual(self._reveal(ref='sneaky.details'), 'unknown node')
        P.assert_not_called()
        C.return_value.post_message.assert_not_called()

    def test_a_run_that_does_not_exist_is_not_an_exception(self):
        self.assertEqual(self._reveal(run_id=999999), 'no run')

    # ── where the detail goes ────────────────────────────────────────────────
    def test_a_click_posts_the_technical_text_INTO_THE_THREAD(self):
        """Pressing the button used to get "only visible to you". The person who presses
        it is asking for the detail inside the conversation they are having in."""
        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.slack.post_to_response_url') as P,
        ):
            got = self._reveal()
        self.assertEqual(got, 'thread')
        self.assertIn('cart.ts:41', C.return_value.post_message.call_args[0][1])
        self.assertEqual(C.return_value.post_message.call_args[1]['thread_ts'], '9')
        P.assert_not_called()

    def test_a_second_press_is_told_where_it_is_rather_than_nothing(self):
        """One post total — a channel must not read the same engineering detail twice. But
        a button that answers the second person with silence reads as a broken button."""
        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.slack.post_to_response_url', return_value=True) as P,
        ):
            first, second = self._reveal(), self._reveal()
        self.assertEqual((first, second), ('thread', 'already in thread'))
        C.return_value.post_message.assert_called_once()
        payload = P.call_args[0][1]
        self.assertEqual(payload['response_type'], 'ephemeral')
        self.assertEqual(payload['text'], DETAILS_ALREADY_IN_THREAD)

    def test_a_very_long_detail_is_capped_and_SAYS_it_was(self):
        """Uncapped it 400s on both paths and the person who pressed the button gets
        silence — the one outcome a button must never produce."""
        self.reply.outputs = {'details': 'x' * 9000}
        self.reply.save(update_fields=['outputs'])
        with patch('agentbuilder.slack.SlackClient') as C:
            self._reveal()
        text = C.return_value.post_message.call_args[0][1]
        self.assertLess(len(text), 3100)
        self.assertIn('truncated', text)

    # ── the fallback, and the latch it must not burn ─────────────────────────
    def test_a_refused_thread_post_still_reaches_the_presser(self):
        """`not_in_channel`, a dead token, a timeout: the detail must not evaporate because
        the public path was unavailable. It goes to the one person who asked."""
        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.slack.post_to_response_url', return_value=True) as P,
        ):
            C.return_value.post_message.side_effect = slack.SlackError('not_in_channel')
            got = self._reveal()
        self.assertEqual(got, 'ephemeral')
        self.assertIn('cart.ts:41', P.call_args[0][1]['text'])

    def test_a_thread_post_that_never_happened_does_not_buy_permanent_silence(self):
        """The latch is taken BEFORE the post, so a failure has to give it back. Held, the
        one transient error would mean the detail never reaches the thread again."""
        with (
            patch('agentbuilder.slack.SlackClient') as C,
            patch('agentbuilder.slack.post_to_response_url', return_value=True),
        ):
            C.return_value.post_message.side_effect = slack.SlackError('ratelimited')
            self._reveal()
        self.assertFalse(self._latched(), 'a latch taken for work that failed must be released')
        with patch('agentbuilder.slack.SlackClient') as C:
            self.assertEqual(self._reveal(), 'thread')
        C.return_value.post_message.assert_called_once()

    def test_a_project_with_no_bot_token_falls_back_to_the_presser(self):
        conn = Connection.objects.get(workspace=self.project.workspace, integration='slack')
        conn.secret_config = {}
        conn.save()
        with patch('agentbuilder.slack.post_to_response_url', return_value=True) as P:
            got = self._reveal()
        self.assertEqual(got, 'ephemeral')
        self.assertIn('cart.ts:41', P.call_args[0][1]['text'])
        self.assertFalse(self._latched())

    def test_a_run_whose_outputs_are_gone_answers_in_words_and_PRIVATELY(self):
        """A thread does not need to read that somebody asked for a detail we no longer
        hold — that sentence is for the person who pressed and nobody else."""
        self.reply.outputs = {'posted': True}
        self.reply.save(update_fields=['outputs'])
        with (
            patch('agentbuilder.slack.post_to_response_url', return_value=True) as P,
            patch('agentbuilder.slack.SlackClient') as C,
        ):
            got = self._reveal()
        self.assertEqual(got, 'ephemeral')
        self.assertIn("don't have the technical detail", P.call_args[0][1]['text'])
        C.return_value.post_message.assert_not_called()
        self.assertFalse(self._latched(), 'nothing was posted, so nothing is latched')

    def test_the_response_url_answer_is_believed_rather_than_assumed(self):
        """`post_to_response_url` used to return None on every path, so a caller could not
        tell an accepted post from an expired one. The fallback is only correct because it
        now can."""
        for body, status, expected in (
            ('ok', 200, True),
            ('expired_url', 400, False),
            ('{"ok": false, "error": "expired_url"}', 200, False),
            ('{"ok": true}', 200, True),
        ):
            with patch('agentbuilder.slack.requests.post') as post:
                post.return_value.status_code = status
                post.return_value.text = body
                self.assertIs(slack.post_to_response_url('https://u', {}), expected, body)
