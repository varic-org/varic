"""Varic's own short calls finish on a THINKING model on the user's own server, without the user
touching a server setting: a ticket extraction from a plan, against a fake server whose model
reasons N tokens before it writes a word.

The budget is the answer room plus what Test server measured the model thinks; a call that
still spends it all thinking gets ONE larger try; only then the honest refusal, naming the
budget that was really spent. The low-effort switch that turns thinking off is sent on both
wires, and a server that rejects it is asked again without it — once.

Run:
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_thinking_server_utility
"""

import json

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from credentials_core.checks.fake_servers_harness import FakeServer, serving
from llm_core import budget
from llm_core.providers import base

from .. import vendor_matrix_harness as vm
from ..factories import _PRIMARY_KEY
from ..models import DevToolsConversation, DevToolsMessage

_TICKETS = json.dumps(
    [{'what_to_do': 'Add alerts for failed deploys', 'acceptance_criteria': ['a page fires'],
      'prerequisites': [], 'notes': ''}]
)  # fmt: skip
_ON_SERVER = [v for v in vm.VENDORS if v.on_server]
_ASKED = 4096  # what the extract routes ask for: the answer's room


@tag('desktop')
@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class ExtractOnAThinkingServer(TestCase):
    def setUp(self):
        vm.environ(self, {**vm.LIT, **vm.OPERATOR_ENV})
        vm.resolve_dns(self)
        base._SERVER_FACTS.clear()
        self.addCleanup(base._SERVER_FACTS.clear)
        self.user = User.objects.create_user('think', 'think@example.com', 'pw')
        self.client.force_login(self.user)

    def project(self, vendor, measured=None, window=None):
        project = vm.make(self.user, vendor)
        entry = {'window': window, **(measured or {})}
        vm.serve(project, vendor, compat={'wire': vendor.wire, 'models': {vm.SERVER_MODEL: entry}})
        return project

    def extract(self, project, stream=False):
        conv = DevToolsConversation.objects.create(title='plan', owner=self.user, project=project)
        DevToolsMessage.objects.create(conversation=conv, role='user', timestamp=timezone.now(),
                                       content='Plan: alert on failed deploys.')  # fmt: skip
        path = 'extract-tickets/stream/' if stream else 'extract-tickets/'
        return self.client.post(
            f'/api/devtools/chat/{path}?project_id={project.id}',
            data=json.dumps({'conversation_id': str(conv.id)}),
            content_type='application/json',
        )

    def fake(self, **traits):
        return FakeServer(models=(vm.SERVER_MODEL,), key=vm.SERVER_KEY, window=None,
                          answer=_TICKETS, **traits)  # fmt: skip

    def budgets(self, fake):
        return [b.get('max_tokens') for b in fake.bodies]

    def test_a_model_measured_to_think_gets_its_thinking_on_top_of_the_answer(self):
        for v in _ON_SERVER:
            with self.subTest(wire=v.wire):
                base._SERVER_FACTS.clear()
                project = self.project(v, {'needs': 'fits', 'needs_tokens': 2_000})
                fake = self.fake(thinks=5_000, switch=False)
                with serving(fake):
                    res = self.extract(project)
                self.assertEqual(res.status_code, 200, res.content)
                self.assertEqual(res.json()[0]['what_to_do'], 'Add alerts for failed deploys')
                self.assertEqual(self.budgets(fake), [_ASKED + 2_000])

    def test_spent_on_thinking_with_nothing_written_is_tried_once_more_at_four_times(self):
        for v in _ON_SERVER:
            with self.subTest(wire=v.wire):
                base._SERVER_FACTS.clear()
                project = self.project(v)  # never measured: the probe's budget is the guess
                fake = self.fake(thinks=9_000, switch=False)
                with serving(fake):
                    res = self.extract(project)
                self.assertEqual(res.status_code, 200, res.content)
                first = _ASKED + budget.NEEDS_PROBE_TOKENS
                self.assertEqual(self.budgets(fake), [first, first * budget.RETRY_FACTOR])

    def test_the_stream_route_retries_the_same_way(self):
        project = self.project(_ON_SERVER[0])
        fake = self.fake(thinks=9_000, switch=False)
        with serving(fake):
            res = self.extract(project, stream=True)
        body = b''.join(res.streaming_content).decode()
        self.assertEqual(res.status_code, 200)
        self.assertIn('Add alerts for failed deploys', body)
        self.assertNotIn('"error"', body)
        self.assertEqual(len(fake.bodies), 2)

    def test_when_the_retry_is_spent_too_the_refusal_names_the_budget_it_really_spent(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                base._SERVER_FACTS.clear()
                project = self.project(_ON_SERVER[0])
                fake = self.fake(thinks=100_000, switch=False)
                with serving(fake):
                    res = self.extract(project, stream=stream)
                self.assertEqual(res.status_code, 400)
                said = res.json()['detail']
                retry = (_ASKED + budget.NEEDS_PROBE_TOKENS) * budget.RETRY_FACTOR
                self.assertIn(f'({retry})', said)
                self.assertIn('thinking', said)
                self.assertEqual(len(fake.bodies), 2)

    def test_a_model_that_never_finished_the_simple_question_gets_the_ceiling_at_once(self):
        project = self.project(_ON_SERVER[0], {'needs': 'exceeded'})
        fake = self.fake(thinks=20_000, switch=False)
        with serving(fake):
            res = self.extract(project)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self.budgets(fake), [budget.CEILING])

    def test_a_known_window_is_spent_whole_and_not_retried(self):
        project = self.project(_ON_SERVER[0], window=8_192)
        fake = self.fake(thinks=50_000, switch=False)
        with serving(fake):
            res = self.extract(project)
        self.assertEqual(res.status_code, 400)
        self.assertEqual(len(fake.bodies), 1)
        self.assertGreater(fake.bodies[0]['max_tokens'], _ASKED)

    def test_low_effort_turns_thinking_off_on_both_wires_and_the_model_answers_at_once(self):
        switch = {'chat-completions': ('chat_template_kwargs', {'enable_thinking': False}),
                  'messages': ('thinking', {'type': 'disabled'})}  # fmt: skip
        for v in _ON_SERVER:
            with self.subTest(wire=v.wire):
                base._SERVER_FACTS.clear()
                project = self.project(v)
                fake = self.fake(thinks=100_000)
                with serving(fake):
                    res = self.extract(project)
                self.assertEqual(res.status_code, 200, res.content)
                key, value = switch[v.wire]
                self.assertEqual([b.get(key) for b in fake.bodies], [value])

    def test_a_server_that_rejects_the_switch_is_asked_without_it_and_not_asked_again(self):
        for v in _ON_SERVER:
            with self.subTest(wire=v.wire):
                base._SERVER_FACTS.clear()
                project = self.project(v)
                fake = self.fake(strict=True)
                with serving(fake):
                    first = self.extract(project)
                    second = self.extract(project)
                self.assertEqual((first.status_code, second.status_code), (200, 200))
                sent = [('thinking' in b or 'chat_template_kwargs' in b) for b in fake.bodies]
                self.assertEqual(sent, [True, False, False])

    def test_what_the_connect_found_for_this_model_reaches_the_wire(self):
        chat = next(v for v in _ON_SERVER if v.wire == 'chat-completions')
        project = self.project(chat, {'accepts': ['supports_reasoning_effort']})
        fake = self.fake()
        with serving(fake):
            res = self.extract(project)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(fake.bodies[0].get('reasoning_effort'), 'low')
