"""What an API-key chat turn is recorded as having spent: every round, cached tokens too.

A turn that reads a file is two or more requests, and with the system prompt cached the
vendor reports most of the prompt as `cache_read_input_tokens`, not `input_tokens`. The
row used to carry the FINAL response's two plain counts alone: a turn that sent ~8k tokens
showed "in 430" and a cost a twentieth of the invoice.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_usage_rounds
"""

import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.test import tag

from ..models import DevToolsMessage
from .test_chat_vendor_rounds import _Base

_MODEL = 'claude-haiku-5-5'


def _usage(inp, out, read, write):
    return SimpleNamespace(
        input_tokens=inp,
        output_tokens=out,
        cache_read_input_tokens=read,
        cache_creation_input_tokens=write,
    )


class _Round:
    def __init__(self, blocks, text, stop, usage):
        self.content, self.text_stream, self.stop_reason, self.usage = blocks, [text], stop, usage

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self


class _Messages:
    """Round 1 writes the cache and asks for a file; round 2 reads the cache and answers."""

    def __init__(self):
        self.calls = 0

    def _next(self, **_kw):
        self.calls += 1
        if self.calls == 1:
            read = SimpleNamespace(type='tool_use', id='t1', name='read_file', input={'path': 'a'})
            return _Round([read], 'let me look', 'tool_use', _usage(400, 30, 0, 5000))
        text = SimpleNamespace(type='text', text='It adds.')
        return _Round([text], 'It adds.', 'end_turn', _usage(430, 28, 5000, 100))

    stream = create = _next


@tag('desktop')
class EveryRoundIsCountedTests(_Base):
    def setUp(self):
        super().setUp()
        self.project.provider_pin = ''
        self.project.save(update_fields=['provider_pin'])

    def _turn(self, path):
        client = SimpleNamespace(messages=_Messages())
        with (
            patch('devtools.api._resolve_anthropic_key', return_value='test-key'),
            patch('llm_core.vendor_http.anthropic_client', return_value=client),
            patch('devtools.api._execute_tool', return_value='def add(a, b): return a + b'),
        ):
            resp = self.client.post(
                f'/api/devtools/{path}?project_id={self.project.id}',
                data=json.dumps({'message': 'what does a do?', 'model': _MODEL}),
                content_type='application/json',
            )
            self.assertEqual(
                resp.status_code, 200, resp.content[:300] if not resp.streaming else b''
            )
            if resp.streaming:
                b''.join(resp.streaming_content)
        self.assertEqual(client.messages.calls, 2)
        return DevToolsMessage.objects.get(role='assistant')

    def _assert_whole_turn(self, row):
        # in = plain + cache read + cache write, both rounds; out = both rounds.
        self.assertEqual(row.tokens_input, 400 + 5000 + 430 + 5000 + 100)
        self.assertEqual(row.tokens_output, 58)
        # haiku 5.5: $0.10/MTok in, $0.50 out, read 0.1x, write 1.25x.
        rate = Decimal('0.10')
        want = (Decimal(830) + Decimal(5000) / 10 + Decimal(5100) * Decimal('1.25')) * rate / 10**6
        want += Decimal(58) * rate * 5 / 10**6
        self.assertAlmostEqual(Decimal(row.cost_usd), want, places=6)

    def test_the_streamed_turn_records_every_round_and_the_cache(self):
        self._assert_whole_turn(self._turn('chat/stream/'))
