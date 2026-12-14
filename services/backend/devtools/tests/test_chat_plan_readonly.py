"""A Plan turn cannot change the project, on any way a chat turn runs (R139).

With Plan armed the turn is offered nothing that writes to the project. That is not an
instruction the model could ignore: the editing tool is absent from the list each runtime is
handed. A project on this computer runs a chat turn three ways, and each is read here at the
last point before the model:

  subscription   the Claude CLI: what the harness registers of its own, and the proxies
                 mounted for the turn (`subscription_llm`).
  vendor key     the tools on the wire to the vendor (`chat_vendor_rounds`), read off the
                 loopback stub.
  Claude key     the `tools=` of the Anthropic client call (`api/chat_stream.py`).

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_plan_readonly
    infra/scripts/backend_tests.sh devtools.tests.test_chat_plan_readonly
"""

from types import SimpleNamespace
from unittest.mock import patch

from llm_core.providers.tests.vendor_stub_harness import VendorStub

from ..api import PLAN_MODE_INSTRUCTIONS
from ..models import Project
from .test_chat_all_models import GPT, _Chat, shipped
from .test_subscription_llm import MODEL, FakeSession, _OnTheSubscription, frames

# Every tool a chat turn is offered. Two read the folder, one runs a read-only query on a
# connected database, and `write_output` hands the person a download: its bytes go to the
# attachments store (`chat_output`), never into the folder. The two web tools read the public
# web, never the folder: a plan turn may search and read pages too.
OFFERED = {'read_file', 'grep_code', 'query_database', 'write_output', 'web_search', 'web_fetch'}


class _Answer:
    """One round of the Anthropic stream: an answer, no tool call."""

    content = [SimpleNamespace(type='text', text='A plan.')]
    text_stream = ['A plan.']
    stop_reason = 'end_turn'
    usage = SimpleNamespace(
        input_tokens=10,
        output_tokens=5,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
    )

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self


class _Recorded:
    """The Anthropic client, keeping what each call was handed."""

    def __init__(self):
        self.calls = []
        self.messages = SimpleNamespace(stream=self._stream, create=self._stream)

    def _stream(self, **kwargs):
        self.calls.append(kwargs)
        return _Answer()


def _text(messages) -> str:
    """Everything the newest user message says, whatever shape its content has."""
    content = messages[-1]['content']
    if isinstance(content, str):
        return content
    return '\n'.join(b.get('text', '') for b in content if isinstance(b, dict))


class APlanTurnCannotEdit(_Chat, _OnTheSubscription):
    def plan(self, model):
        res = self.send(self.project, model, 'Plan a subtract function.', mode='plan')
        self.assertEqual(res.status_code, 200, getattr(res, 'content', b'')[:300])
        got = frames(res)
        self.assertIn('done', got[-1], got)

    def on_an_api_key(self):
        """The same project paying for Claude with a key, so the CLI no longer serves it."""
        Project.objects.filter(pk=self.project.pk).update(model_access=Project.ModelAccess.API_KEY)
        self.project = Project.objects.get(pk=self.project.pk)

    def test_a_plan_turn_is_offered_no_tool_that_edits_the_project(self):
        with self.subTest(runs_on='subscription'):
            self.plan(MODEL)
            (session,) = FakeSession.made
            self.assertEqual(session.kwargs['tools'], [], 'the CLI registered a tool of its own')
            self.assertEqual({t['name'] for t in session.sources.tools()}, OFFERED)
            self.assertIn(PLAN_MODE_INSTRUCTIONS, session.prompt)

        with self.subTest(runs_on='vendor key'):
            self.keys(self.project, openai='sk-oai-mine')
            with VendorStub() as stub, shipped(VARIC_OPENAI_BASE_URL=stub.url):
                self.plan(GPT)
            self.assertTrue(stub.seen, 'nothing reached the vendor')
            for call in stub.seen:
                self.assertEqual(set(call['tools']), OFFERED, call)

        with self.subTest(runs_on='Claude key'):
            self.on_an_api_key()
            client = _Recorded()
            with (
                patch('devtools.api._resolve_anthropic_key', return_value='sk-ant-test'),
                patch('llm_core.vendor_http.anthropic_client', return_value=client),
            ):
                self.plan(MODEL)
            self.assertTrue(client.calls, 'the Anthropic client was never called')
            for call in client.calls:
                self.assertEqual({t['name'] for t in call['tools']}, OFFERED, call['tools'])
                self.assertIn(PLAN_MODE_INSTRUCTIONS, _text(call['messages']))
