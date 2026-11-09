"""The seeded "varic in Slack" workflow end-to-end through the real engine (R43):
every lane is acknowledged with a 👀 before anything is classified, the question lane
answers in-thread, the build lane parks at the approval gate and does NOT spend, and a
low-confidence classification defaults to clarify rather than to spend.

Hermetic: only the classifier, the agent and the Slack client are patched
(`_llm_classify`/`_run_agent`/SlackClient), so the only thing exercised for real is the
graph wiring, the routing, and the approval gate that guards spend.

THE ANSWERER IS SHAPED NOW, so the fake returns the two-register JSON its output contract
declares rather than a bare sentence. A fake that answered prose would fail the shape
twice and take the node down — which is the right failure, and the reason the fixture had
to move with the seed."""

import json
from unittest.mock import patch

from devtools.factories import builtin_harness, workspace_for


def _answer(plain, technical='POST /checkout returns 500 on an empty cart (cart.ts:41).'):
    return json.dumps({'answer': plain, 'technical': technical})


from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from devtools.models import Project

from ..models import Connection, WorkflowDefinition, WorkflowRun
from ..run_builder import run_definition


class SeededWorkflowE2ETests(TestCase):
    """The seeded 'varic in Slack' workflow, end-to-end through the real engine.
    Only the classifier, agent and Slack client are patched."""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(
            workspace=workspace_for(self.user),
            name='p',
            owner=self.user,
            harness=builtin_harness('claude'),
        )
        # anthropic key so classify/agent take the real (patched) path, not the stub
        Connection.objects.create(
            project=self.project,
            owner=self.user,
            integration='anthropic',
            name='a',
            secret_config={'api_key': 'k'},
        )
        slack = Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='slack',
            name='ws',
            public_config={'channels': ['C1']},
        )
        slack.secret_config = {'bot_token': 'xoxb-1'}
        slack.save()
        call_command('seed_slack_demo', '--project', str(self.project.id))
        self.d = WorkflowDefinition.objects.get(project=self.project, seed_key='slack_mention')

    def _payload(self):
        return {
            'via': 'slack',
            'channel': 'C1',
            'thread_ts': '9',
            'ts': '9',
            'images': [],
            'text': 'REQUEST: fix the null crash in cart.ts',
            # BOTH RENDERINGS, because the graph binds both: `classify`/`summarize` read the
            # bot-free `text` and the answerer reads `text_with_replies`, which carries
            # varic's own earlier turns. A payload holding one of them fails the other lane
            # at resolve_binding, before the node runs — which is silence in a thread.
            'text_with_replies': 'REQUEST: fix the null crash in cart.ts',
            'user': 'U1',
        }

    def test_question_lane_is_reacted_to_first_then_answered_in_thread(self):
        """The 👀 lands on the message that asked, before the classifier runs — the
        question lane had NO acknowledgement of any kind until this, so it went quiet for
        ~40 seconds and then answered out of nowhere. It costs the thread no line."""
        with (
            patch('agentbuilder.run_builder._llm_classify', return_value='question'),
            patch(
                'agentbuilder.run_builder._run_agent',
                return_value=_answer('Because the cart is empty.'),
            ),
            patch('agentbuilder.slack.SlackClient') as C,
        ):
            run = run_definition(
                self.d, owner=self.user, project=self.project, trigger_payload=self._payload()
            )
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        C.return_value.add_reaction.assert_called_once_with('C1', '9', 'eyes')
        posts = C.return_value.post_message.call_args_list
        self.assertEqual(len(posts), 1, 'a reaction is not a message — the thread gets one')
        self.assertIn('Because the cart is empty.', posts[0][0][1])

    def test_the_answer_posts_plain_with_the_technical_half_on_a_button(self):
        """The thread reads the plain half; the engineering half is never posted, only
        offered. A reader who does not read code must not have to scroll past file names
        to find out whether the answer was for them."""
        with (
            patch('agentbuilder.run_builder._llm_classify', return_value='question'),
            patch(
                'agentbuilder.run_builder._run_agent',
                return_value=_answer('About a quarter of checkouts are failing.'),
            ),
            patch('agentbuilder.slack.SlackClient') as C,
        ):
            run = run_definition(
                self.d, owner=self.user, project=self.project, trigger_payload=self._payload()
            )
        answer = C.return_value.post_message.call_args_list[0]
        self.assertIn('About a quarter of checkouts are failing.', answer[0][1])
        self.assertNotIn('cart.ts:41', answer[0][1])
        button = answer[1]['blocks'][1]['elements'][0]
        self.assertEqual(button['text']['text'], 'Show technical details')
        self.assertEqual(button['value'], f'{run.id}|respondreply')

    def test_build_lane_parks_at_approval_gate_and_does_not_spend(self):
        from devtools.models import DevToolsTicket

        with (
            patch('agentbuilder.run_builder._llm_classify', return_value='build'),
            patch(
                'agentbuilder.run_builder._run_agent',
                return_value='Objective: add a settings page.',
            ),
            patch('agentbuilder.slack.SlackClient') as C,
        ):
            run = run_definition(
                self.d, owner=self.user, project=self.project, trigger_payload=self._payload()
            )
        # parked at the human gate BEFORE any coding run
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        self.assertEqual(DevToolsTicket.objects.count(), 0)  # never spent
        # the ONLY post is the lane's own "on it" ack — never a PR reply (that needs the
        # run). The arrival 👀 is a reaction and adds no message.
        C.return_value.add_reaction.assert_called_once_with('C1', '9', 'eyes')
        C.return_value.post_message.assert_called_once()
        self.assertIn('draft a change', C.return_value.post_message.call_args[0][1])

    def test_low_confidence_defaults_to_clarify_not_spend(self):
        from devtools.models import DevToolsTicket

        # classifier returns junk → _match_label salvages to options[0] = 'clarify'
        with (
            patch(
                'agentbuilder.run_builder._llm_classify',
                side_effect=lambda *a, **k: __import__(
                    'agentbuilder.run_builder', fromlist=['_match_label']
                )._match_label('???', a[3]),
            ),
            patch(
                'agentbuilder.run_builder._run_agent',
                return_value=_answer('Which repo and file?'),
            ),
            patch('agentbuilder.slack.SlackClient') as C,
        ):
            run = run_definition(
                self.d, owner=self.user, project=self.project, trigger_payload=self._payload()
            )
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(DevToolsTicket.objects.count(), 0)  # never spent
        self.assertIn('Which repo', C.return_value.post_message.call_args_list[0][0][1])
