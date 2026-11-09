"""A step's model call against the REAL Anthropic SDK client, and what a step that could
not run is allowed to publish.

Found by a real run of the seeded "Review PR" on an Anthropic API key: the `group` step
(tools + a declared `groups[]` shape) died inside the SDK before any request left
("Streaming is required for operations that may take longer than 10 minutes"), was settled
DONE as a stub that passed its input through, and the run then failed one step later on
"no field 'groups' in 'group.groups'" — the real sentence nowhere on the run.

Every other suite scripts a fake client, which accepts any `max_tokens`. This one drives
the SDK itself against a loopback stub, so the SDK's own request checks run.

    infra/scripts/backend_tests_sqlite.sh agentbuilder.tests.test_step_vendor_errors
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

import anthropic
from django.test import tag

from .. import run_builder
from ..workflow.executor import NodeFailure
from .test_agent_tools import _Base, _FakeAnthropic, _reply, _text

_ANSWER = {
    'id': 'msg_1',
    'type': 'message',
    'role': 'assistant',
    'model': 'claude-haiku-4-5-20251001',
    'content': [{'type': 'text', 'text': 'grouped'}],
    'stop_reason': 'end_turn',
    'stop_sequence': None,
    'usage': {'input_tokens': 10, 'output_tokens': 5},
}


class _Vendor(BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        type(self).seen.append(body)
        raw = json.dumps(_ANSWER).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_a):
        pass


@tag('desktop')
class TheToolLoopOnTheRealClientTests(_Base):
    def setUp(self):
        super().setUp()
        _Vendor.seen = []
        self.server = HTTPServer(('127.0.0.1', 0), _Vendor)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def test_a_step_with_tools_reaches_the_vendor_with_its_derived_budget(self):
        """The loop's output budget is derived (up to `budget.CEILING`); the SDK refuses a
        non-streaming request that large unless the call says how long it may take."""
        real = anthropic.Anthropic
        url = f'http://127.0.0.1:{self.server.server_port}'
        ctx = self._ctx(
            {'tools': json.dumps(['read_file']), 'input': {'value': 1}, 'model': _ANSWER['model']}
        )
        with patch(
            'anthropic.Anthropic', side_effect=lambda **kw: real(base_url=url, max_retries=0, **kw)
        ):
            out = run_builder.AgentExec(self.project, lambda cid=None: None).run(ctx)
        self.assertFalse(out.get('stub'), out.get('note'))
        self.assertEqual(out['output'], 'grouped')
        self.assertEqual(len(_Vendor.seen), 1)
        self.assertGreater(_Vendor.seen[0]['max_tokens'], 21_333, 'the budget was cut instead')


@tag('desktop')
class AStepThatCouldNotRunTests(_Base):
    """A degrade publishes `output` (and a diagnosis's own fields). A step whose skill
    declares any other shape has nothing honest to publish under those names, so it fails
    with the model's sentence instead of settling DONE and breaking the step after it."""

    def _shaped(self, declared, replies):
        ctx = self._ctx({'input': {'value': 1}, 'skills': '["1"]'})
        with (
            patch('agentbuilder.run_builder._skill_returns', return_value=declared),
            patch('anthropic.Anthropic', return_value=_FakeAnthropic(replies)),
        ):
            return run_builder.AgentExec(self.project, lambda cid=None: None).run(ctx), ctx

    def test_a_model_error_on_a_list_shaped_step_fails_it_with_the_sentence(self):
        with self.assertRaises(NodeFailure) as raised:
            self._shaped(
                ['groups[]', 'name', 'files:text[]'], [RuntimeError('Streaming is required')]
            )
        self.assertIn('Streaming is required', str(raised.exception))

    def test_a_model_error_on_a_diagnosis_step_still_degrades_into_its_fields(self):
        out, _ = self._shaped(['diagnosis', 'confidence'], [RuntimeError('overloaded')])
        self.assertTrue(out['stub'])
        self.assertIn('overloaded', out['report'])

    def test_a_list_shaped_step_that_answers_is_untouched(self):
        out, _ = self._shaped(
            ['groups[]', 'name'], [_reply([_text('{"groups": [{"name": "core"}]}')])]
        )
        self.assertEqual(out['groups'], [{'name': 'core'}])
