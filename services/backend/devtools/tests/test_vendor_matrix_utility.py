"""The calls Varic makes for itself — a chat summary, a ticket extraction, a workflow classify,
an agent step, a PR review — run on the AI the project chose, for all five AIs a project can
choose (ANY_MODEL_PLAN slices 4, 5, 10).

Per vendor: each call lands on that vendor at the tier the call needs (the server model
itself on a server, which has no ladder), on the project's OWN credential, and on a server it
goes out on the wire the connect found — asserted at the wire, against a fake server that
answers both, so a wrong first guess shows. A key in this process's environment never pays
for a project that holds none (R577), and nothing chosen is refused by name before any call.

Run:
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_vendor_matrix_utility
"""

import json
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from django.utils import timezone
from ninja.errors import HttpError

from agentbuilder import llm as step_llm
from agentbuilder import model_access, review_claude
from credentials_core.checks.fake_servers_harness import FakeServer, serving
from llm_core import vendor_complete, vendor_http
from llm_core.providers.base import CompletionResult, VendorRefused

from .. import api, utility_llm
from .. import vendor_matrix_harness as vm
from ..api import core_chat
from ..factories import _PRIMARY_KEY
from ..models import DevToolsConversation, DevToolsMessage

_TICKET = json.dumps(
    {'what_to_do': 'add alerts', 'acceptance_criteria': ['works'], 'prerequisites': [],
     'notes': '', 'title': 'Alerts'}
)  # fmt: skip
_REVIEW = json.dumps({'summary': 'fine', 'findings': []})
#: How a call is refused before anything is sent: a route's 400, or the vendor seam's own.
_REFUSED = (HttpError, VendorRefused)
_WIRE_PATH = {'chat-completions': '/v1/chat/completions', 'messages': '/v1/messages'}
#: The tier each call needs: summaries and labels are cheap, extraction mid, a review best.
TIERS = {'summary': 'cheap', 'extract': 'mid', 'classify': 'cheap', 'agent': 'cheap',
         'review': 'best'}  # fmt: skip


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class _Calls(TestCase):
    def setUp(self):
        vm.environ(self, vm.OPERATOR_ENV)
        vm.resolve_dns(self)
        self.calls = []
        real = vendor_complete.complete

        def complete(provider, model, api_key, prompt, **kw):
            self.calls.append({'provider': provider, 'model': model, 'key': api_key})
            if provider == 'endpoint':  # the server answers for real, over its wire
                return real(provider, model, api_key, prompt, **kw)
            return CompletionResult(_REVIEW if 'diff' in prompt.lower() else _TICKET, model, 9, 4)

        for target in (
            patch.object(vendor_complete, 'complete', side_effect=complete),
            patch.object(vendor_http, 'anthropic_client', side_effect=self._anthropic),
        ):
            target.start()
            self.addCleanup(target.stop)
        self.user = User.objects.create_user('calls', 'calls@example.com', 'pw')
        self.client.force_login(self.user)

    def _anthropic(self, key):
        """The Anthropic SDK client a step's ModelCall builds: records what it was asked."""

        def create(model, **kw):
            self.calls.append({'provider': 'anthropic', 'model': model, 'key': key})
            text = _REVIEW if 'diff' in json.dumps(kw).lower() else 'a'
            block = SimpleNamespace(type='text', text=text)
            usage = SimpleNamespace(input_tokens=9, output_tokens=4, cache_read_input_tokens=0,
                                    cache_creation_input_tokens=0)  # fmt: skip
            return SimpleNamespace(
                content=[block], usage=usage, model=model, stop_reason='end_turn'
            )

        return SimpleNamespace(messages=SimpleNamespace(create=create))

    # ── the five calls, each the way its product entry point makes it ─────────────
    def summary(self, project):
        core_chat._summarise(project, 'Summarise.', 'we should add alerts')

    def extract(self, project):
        conv = DevToolsConversation.objects.create(title='c', owner=self.user, project=project)
        DevToolsMessage.objects.create(conversation=conv, role='user', content='add alerts',
                                       timestamp=timezone.now())  # fmt: skip
        return self.client.post(
            f'/api/devtools/chat/extract-ticket/?project_id={project.id}',
            data=json.dumps({'conversation_id': str(conv.id)}),
            content_type='application/json',
        )

    def classify(self, project):
        call, model = model_access.for_call(project, '', 'classify')
        return step_llm._llm_classify(call, 'Is it a bug?', 'it crashes the app', ['bug', 'no'],
                                      model)  # fmt: skip

    def agent(self, project):
        """The election the workflow agent step makes (`exec_agent`), with no model named."""
        return utility_llm.route(project, step_llm._resolve_agent_model('', project=project),
                                 'agent')  # fmt: skip

    def review(self, project):
        reviewer = review_claude.reviewer_for(project)
        try:
            reviewer.review('diff --git a/x b/x\n+1', '')
        except ValueError:
            pass  # the fake server's one-word answer is not a review; the call is the subject
        return reviewer

    def run_all(self, project):
        self.summary(project)
        self.extract(project)
        self.classify(project)
        self.review(project)


@tag('desktop')
class EveryCallRunsOnTheChosenVendor(_Calls):
    def test_each_call_lands_on_the_vendor_at_its_tier_on_the_projects_own_credential(self):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v)
                fake = FakeServer(models=(vm.SERVER_MODEL,), key=vm.SERVER_KEY)
                with serving(fake):
                    for name in ('summary', 'extract', 'classify', 'review'):
                        self.calls.clear()
                        getattr(self, name)(project)
                        self.assertTrue(self.calls, name)
                        provider = 'anthropic' if v.provider == 'anthropic' else v.provider
                        want = {(provider, v.model(TIERS[name]))}
                        self.assertEqual({(c['provider'], c['model']) for c in self.calls}, want,
                                         name)  # fmt: skip
                        own = vm.SERVER_KEY if v.on_server else vm.PROJECT_KEY[v.provider]
                        self.assertEqual({c['key'] for c in self.calls}, {own}, name)
                    route = self.agent(project)
                    self.assertEqual(route.model, v.model('cheap'))
                    self.assertEqual(
                        route.provider, '' if v.provider == 'anthropic' else v.provider
                    )

    def test_a_server_is_dialled_on_the_wire_its_connect_found_and_only_that_one(self):
        for v in (vm.BY_KEY['endpoint-chat'], vm.BY_KEY['endpoint-messages']):
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v)
                fake = FakeServer(models=(vm.SERVER_MODEL,), key=vm.SERVER_KEY)
                with serving(fake):
                    self.run_all(project)
                posted = {path for method, path in fake.seen if method == 'POST'}
                self.assertEqual(posted, {_WIRE_PATH[v.wire]}, fake.seen)

    def test_a_second_vendors_key_beside_it_never_serves_the_call(self):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v)
                for other in vm.VENDORS:
                    if other.provider != v.provider:
                        vm.give_key(project, other)
                if v.on_server:
                    vm.serve(project, v)
                with serving(FakeServer(models=(vm.SERVER_MODEL,), key=vm.SERVER_KEY)):
                    self.calls.clear()
                    self.run_all(project)
                provider = 'anthropic' if v.provider == 'anthropic' else v.provider
                self.assertEqual({c['provider'] for c in self.calls}, {provider})


@tag('desktop')
class NothingPaysThatWasNotChosen(_Calls):
    def test_an_untested_server_model_is_refused_before_anything_is_sent(self):
        for v in (vm.BY_KEY['endpoint-chat'], vm.BY_KEY['endpoint-messages']):
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v, paid=False)
                vm.serve(project, v, verdict='not_ready')
                fake = FakeServer(models=(vm.SERVER_MODEL,), key=vm.SERVER_KEY)
                with serving(fake):
                    res = self.extract(project)
                    self.assertEqual(res.status_code, 400)
                    self.assertIn('Test server', res.json()['detail'])
                    for name in ('summary', 'classify', 'review'):
                        with self.assertRaisesRegex(_REFUSED, 'Test server', msg=name):
                            getattr(self, name)(project)
                self.assertEqual([s for s in fake.seen if s[0] == 'POST'], [])

    def test_the_environments_key_never_pays_for_a_project_that_holds_none(self):
        """OPENAI_API_KEY, GEMINI_API_KEY and ANTHROPIC_API_KEY are all set in this process."""
        for v in vm.VENDORS:
            if v.on_server:
                continue
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v, paid=False)
                self.calls.clear()
                res = self.extract(project)
                self.assertEqual(res.status_code, 400, res.content)
                for name in ('summary', 'classify', 'review'):
                    try:
                        getattr(self, name)(project)
                    except Exception:  # noqa: BLE001 -- the refusal; what matters is below
                        pass
                spent = {c['key'] for c in self.calls}
                self.assertFalse(spent & set(vm.OPERATOR_ENV.values()), self.calls)
                self.assertFalse([c for c in self.calls if c['key']], self.calls)

    def test_nothing_chosen_is_refused_by_name_on_every_call_and_nothing_is_sent(self):
        """No AI chosen and no credential of its own, with every vendor key in the env."""
        for transport in ('redis', 'inproc'):
            with self.subTest(transport=transport), self.settings(BOX_RPC_TRANSPORT=transport):
                project = vm.make(self.user, None, name=f'none-{transport}')
                self.assertIsNone(api._harness_config(project))
                res = self.extract(project)
                self.assertEqual((res.status_code, res.json()['detail']), (400, utility_llm.NO_AI))
                for name in ('summary', 'classify', 'agent', 'review'):
                    with self.assertRaisesMessage(Exception, utility_llm.NO_AI, msg=name):
                        getattr(self, name)(project)
        self.assertEqual(self.calls, [])


@tag('desktop')
class EveryHostedCallIsPriced(TestCase):
    """A call on a hosted vendor's key is metered in dollars on the run it belongs to (a
    workflow step, a PR review, a chat turn): `pricing.compute_cost_usd` is that price."""

    def test_claude_and_chatgpt_calls_have_a_price_at_every_tier(self):
        from llm_core.catalog import pricing

        for v in (vm.BY_KEY['anthropic'], vm.BY_KEY['openai']):
            for tier in ('cheap', 'mid', 'best'):
                with self.subTest(vendor=v.key, tier=tier):
                    self.assertIsNotNone(pricing.compute_cost_usd(v.model(tier), 1000, 100))

    def test_gemini_calls_have_a_price_at_every_tier(self):
        """A summary, an extraction, a workflow step or a PR review on a Gemini key records
        its cost, at Google's list price (`MODEL_PRICING`, the catalog's `pricing`)."""
        from llm_core.catalog import pricing

        v = vm.BY_KEY['google']
        for tier in ('cheap', 'mid', 'best'):
            with self.subTest(tier=tier):
                self.assertIsNotNone(pricing.compute_cost_usd(v.model(tier), 1000, 100))
