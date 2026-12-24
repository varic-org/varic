"""A chat turn on the user's own THINKING server never ends as an empty message.

Measured 2026-10-20: Qwen3.6 on mlx_lm read files for three rounds, then thought and stopped
before a word, and chat saved an empty reply — a conversation that looked stuck. Now a turn
that writes nothing is asked once for its answer; written nothing twice, it is the error card
(with Retry), and nothing is saved.

The server is `credentials_core/checks/fake_servers_harness.FakeServer` on a real loopback
port, the project a real folder on this computer.

    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_thinking_server
"""

from django.test import override_settings, tag

from credentials_core.checks.fake_servers_harness import FakeServer, OverHttp
from llm_core import budget

from ..factories import vendor_model
from ..models import DevToolsMessage, Project
from .test_chat_all_models import SERVED, _Chat, frames, shipped
from .test_local_box import _Create

WIRES = ('chat-completions', 'messages')


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class AThinkerThatStopsBeforeAWord(_Chat, _Create):
    def setUp(self):
        super().setUp()
        (self.repo / 'README.md').write_text('The deploy uses port 7431.\n')
        res = self.create(
            repo_path=str(self.repo), model=vendor_model('openai'), model_access='api_key'
        )
        self.project = Project.objects.get(pk=res.json()['id'])

    def chat(self, fake, wire, measured=None):
        with OverHttp(fake) as server, shipped():
            compat = {'wire': wire, 'models': measured or {}}
            self.connect(self.project, server.url, compat=compat)
            return frames(self.send(self.project, SERVED))

    def fake(self, **traits):
        return FakeServer(models=('stub-model',), key='tok-my-box', window=None,
                          answer='The deploy uses port 7431.', **traits)  # fmt: skip

    def saved(self):
        return list(
            DevToolsMessage.objects.filter(role='assistant').values_list('content', flat=True)
        )

    def test_after_a_tool_round_it_is_asked_once_and_its_answer_is_saved(self):
        for wire in WIRES:
            with self.subTest(wire=wire):
                DevToolsMessage.objects.all().delete()
                fake = self.fake(blank=1)
                got = self.chat(fake, wire)
                self.assertIn('done', got[-1], got)
                answer = ''.join(f.get('delta', '') for f in got)
                self.assertTrue(answer.startswith('The deploy uses port 7431.'), answer)
                self.assertEqual(len(fake.bodies), 3)  # the read, the blank, the asked-again
                self.assertIn(budget.NUDGE_ANSWER, str(fake.bodies[-1]['messages'][-1]))
                self.assertEqual(len(self.saved()), 1)
                self.assertTrue(self.saved()[0].startswith('The deploy uses port 7431.'))

    def test_nothing_written_twice_is_the_error_card_and_nothing_is_saved(self):
        for wire in WIRES:
            with self.subTest(wire=wire):
                DevToolsMessage.objects.all().delete()
                fake = self.fake(blank=2)
                got = self.chat(fake, wire)
                self.assertIn('returned nothing', got[-1].get('error', ''), got)
                self.assertNotIn('done', got[-1])
                self.assertEqual(len(fake.bodies), 3)
                self.assertEqual(self.saved(), [])

    def test_its_rounds_are_never_budgeted_below_what_it_was_measured_to_think(self):
        # The window unsaid: every round may spend the whole ceiling, so a model measured to
        # think 20,000 before it answers is never cut short (the utility calls' `asked +
        # spend` is below this by construction).
        measured = {'stub-model': {'needs': 'fits', 'needs_tokens': 20_000}}
        fake = self.fake()
        got = self.chat(fake, 'chat-completions', measured)
        self.assertIn('done', got[-1], got)
        sent = [b.get('max_tokens') or b.get('max_completion_tokens') for b in fake.bodies]
        self.assertEqual(sent, [budget.CEILING] * 2)
        self.assertGreaterEqual(budget.CEILING, 20_000 + budget.ANSWER_FLOOR)
