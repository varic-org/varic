"""Being SEEN: the 👀 that lands on a mention before anything is classified.

Split from `test_slack_answers.py` at the 500-line ceiling, and at a real seam — that file
is about what varic SAYS and this one is about the second before it says anything. Two
real mentions both went quiet for ~40 seconds before answering: `ackdebug` and `ackfix`
both `skipped`, because both sat behind the classifier and belonged to other lanes.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_slack_ack
"""

from unittest.mock import patch

from django.test import SimpleTestCase

from .. import slack, slack_seed
from ..models import Connection
from .test_slack_answers import _NODES, _SlackActionBase

_EDGES = slack_seed._SLACK_EDGES


class TheMentionIsAcknowledgedBeforeAnythingIsClassified(SimpleTestCase):
    def test_the_ack_is_the_first_step_and_every_lane_passes_through_it(self):
        """Not per-lane and not after the classifier. Both of those were true before, and
        between them two of the five lanes acknowledged nothing at all."""
        self.assertEqual([e['target'] for e in _EDGES if e['source'] == 'start'], ['ack'])
        self.assertEqual([e['source'] for e in _EDGES if e['target'] == 'classify'], ['ack', 'ack'])

    def test_it_declares_its_onward_edge_twice(self):
        """`on_failure: 'continue'` continues nothing on its own — an unlabelled edge out
        of a node that emitted a branch is not followed. On THIS node that would stall
        every lane, because it is the one step all five pass through."""
        cfg = _NODES['ack']['config']['cfg']
        self.assertEqual(cfg['on_failure'], 'continue')
        labels = {
            e.get('branch') for e in _EDGES if e['source'] == 'ack' and e['target'] == 'classify'
        }
        self.assertEqual(labels, {None, 'failure'})

    def test_it_reacts_to_the_message_that_asked_not_to_the_thread_root(self):
        """`thread_ts` in a long thread is the root — someone else's message from hours
        ago. Marking that answers the wrong person."""
        cfg = _NODES['ack']['config']['cfg']
        self.assertEqual(cfg['capability'], 'react')
        self.assertEqual(cfg['ts'], '{{ start.ts }}')
        self.assertEqual(cfg['emoji'], 'eyes')

    def test_the_lane_acks_are_still_there_and_still_say_what_a_reaction_cannot(self):
        """A 👀 says "seen". It cannot say "I will draft a change for you to approve",
        which is the sentence that sets the expectation that nothing gets written without
        a human. One does not replace the other."""
        self.assertIn('draft a change', _NODES['ackfix']['config']['cfg']['body'])
        self.assertIn('come back with what I find', _NODES['ackdebug']['config']['cfg']['body'])
        self.assertIn('ask', _NODES['ack']['config']['cfg']['fallback_body'])

    def test_the_scope_it_needs_is_the_scope_we_request(self):
        """A permission the code uses and the install never asks for is a feature that
        fails in the field and nowhere else."""
        from django.conf import settings

        self.assertIn('reactions:write', settings.SLACK_BOT_SCOPES.split(','))
        self.assertIn('files:write', settings.SLACK_BOT_SCOPES.split(','))


class TheReactionDegradesRatherThanBreaking(_SlackActionBase):
    def test_a_workspace_with_the_scope_gets_the_reaction_and_no_message(self):
        with patch('agentbuilder.slack.SlackClient') as C:
            out = self.exec.run(self._ctx('ack', self._ack_cfg()))
        C.return_value.add_reaction.assert_called_once_with('C1', '9', 'eyes')
        C.return_value.post_message.assert_not_called()
        self.assertTrue(out['reacted'])

    def test_a_workspace_without_the_scope_says_it_in_words_instead(self):
        """The whole point of the fallback: an install that predates the scope keeps
        acknowledging, with no flag, no migration and no silent regression."""
        with patch('agentbuilder.slack.SlackClient') as C:
            C.return_value.add_reaction.side_effect = slack.SlackError('missing_scope')
            ctx = self._ctx('ack', self._ack_cfg(thread_ts='9'))
            out = self.exec.run(ctx)
        C.return_value.post_message.assert_called_once()
        self.assertIn('Looking into this', C.return_value.post_message.call_args[0][1])
        self.assertFalse(out['reacted'])
        self.assertTrue(out['posted'])
        note = next(e for e in ctx._trace if e.get('capability') == 'react')['note']
        self.assertIn('reactions:write', note)

    def test_the_fallback_fires_ONCE_and_only_for_the_missing_scope(self):
        """Any other Slack error is the failure it is. Degrading on all of them would turn
        a dead token into a cheerful message nobody could act on."""
        with patch('agentbuilder.slack.SlackClient') as C:
            C.return_value.add_reaction.side_effect = slack.SlackError('invalid_auth')
            with self.assertRaises(RuntimeError):
                self.exec.run(self._ctx('ack', self._ack_cfg()))
            C.return_value.post_message.assert_not_called()

    def test_a_second_delivery_does_not_become_a_second_message(self):
        """Slack answers `already_reacted` on a redelivery. The client counts that as
        success precisely so it never reaches the fallback."""
        with patch('agentbuilder.slack.requests.post') as post:
            post.return_value.json.return_value = {'ok': False, 'error': 'already_reacted'}
            slack.SlackClient('t').add_reaction('C1', '9', 'eyes')  # does not raise

    def test_it_never_blocks_the_lane(self):
        """A project with no Slack connection, or a payload with no `ts`, skips — it does
        not fail. The graph continues on failure too, so neither can stall a run."""
        Connection.objects.all().delete()
        out = self.exec.run(self._ctx('ack', self._ack_cfg()))
        self.assertFalse(out['reacted'])
        self.assertIn('no slack connection', out['note'])
