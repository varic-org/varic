"""A typed model id (`<provider>/<id>`, R602) reaches the vendor's wire as the vendor's own id:
the prefix says whose model it is and is never sent. No network.

Run: cd services && python3 -m pytest llm_core/providers/tests/test_typed_vendor_model.py -q
"""

import json
import unittest

import httpx

from llm_core import vendor_complete as vc
from llm_core import vendor_tools as vt


def _transport(reply, seen):
    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=reply)

    return httpx.MockTransport(handler)


_ANT = {
    'content': [{'type': 'text', 'text': 'a'}],
    'usage': {'input_tokens': 1, 'output_tokens': 1},
    'stop_reason': 'end_turn',
}
_OAI = {
    'choices': [{'message': {'role': 'assistant', 'content': 'a'}, 'finish_reason': 'stop'}],
    'usage': {'prompt_tokens': 1, 'completion_tokens': 1},
}
_GOO = {
    'candidates': [{'content': {'parts': [{'text': 'a'}]}, 'finishReason': 'STOP'}],
    'usageMetadata': {'promptTokenCount': 1, 'candidatesTokenCount': 1},
}


class TypedIdOnTheWire(unittest.TestCase):
    def test_complete_sends_the_vendors_own_id(self):
        seen = []
        vc.complete('openai', 'openai/gpt-5.7', 'k', 'p', transport=_transport(_OAI, seen))
        self.assertEqual(json.loads(seen[0].content)['model'], 'gpt-5.7')
        seen = []
        vc.complete('google', 'google/gemini-9-pro', 'k', 'p', transport=_transport(_GOO, seen))
        self.assertIn('/models/gemini-9-pro:generateContent', str(seen[0].url))

    def test_a_tool_round_sends_the_vendors_own_id(self):
        seen = []
        msgs = [{'role': 'user', 'content': 'hi'}]
        vt.tool_round('anthropic', 'anthropic/claude-opus-9', 'k', msgs, [],
                      transport=_transport(_ANT, seen))  # fmt: skip
        self.assertEqual(json.loads(seen[0].content)['model'], 'claude-opus-9')


if __name__ == '__main__':
    unittest.main()
