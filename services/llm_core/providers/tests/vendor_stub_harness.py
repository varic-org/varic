"""A scripted model vendor at loopback, speaking the three wires this repo dials:

  * OpenAI Chat Completions  `POST /v1/chat/completions`   (openai; a server on that wire)
  * Anthropic Messages       `POST /v1/messages`           (a server on that wire)
  * Gemini                   `POST /v1beta/models/<id>:generateContent`

One turn, the same on every wire: asked with tools and no tool result yet, it calls
`read_file` on `read` (`README.md`); given the result (or asked with no tools) it answers
`ANSWER` followed by the first line it was handed. So a test reads the answer to know the
file was really opened, and `seen` to know which key, model and tools reached the wire.

Stdlib only: the backend's tests and `infra/scripts/e2e_desktop_chat_vendors.py` both use it.
"""

import http.server
import json
import threading

ANSWER = 'STUB ANSWER. The file starts: '
PLAIN = 'STUB ANSWER with no tools.'
USAGE = (11, 7)  # tokens in, tokens out — of EACH round


def _result_text(body):
    """The tool result this request carries, on whichever wire it came in; None when none."""
    for m in body.get('messages') or []:
        if m.get('role') == 'tool':
            return str(m.get('content') or '')
        for b in m.get('content') if isinstance(m.get('content'), list) else []:
            if isinstance(b, dict) and b.get('type') == 'tool_result':
                return str(b.get('content') or '')
    for c in body.get('contents') or []:
        for p in c.get('parts') or []:
            if 'functionResponse' in p:
                return str(p['functionResponse']['response'].get('content') or '')
    return None


def _tool_names(body):
    names = []
    for t in body.get('tools') or []:
        if 'functionDeclarations' in t:
            names += [d['name'] for d in t['functionDeclarations']]
        else:
            names.append((t.get('function') or t).get('name'))
    return names


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def _json(self, body, status=200):
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802 -- the connect probe's listing
        if self.path.rstrip('/') == '/v1/models':
            return self._json({'data': [{'id': m} for m in self.server.models]})
        self._json({'error': {'message': 'no such route'}}, 404)

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
        wire = next((w for w in self.server.wires if _ROUTES[w](self.path)), None)
        if wire is None:
            return self._json({'error': {'message': 'no such route'}}, 404)
        tools, result = _tool_names(body), _result_text(body)
        self.server.seen.append(
            {
                'wire': wire,
                'path': self.path,
                'model': body.get('model') or self.path.rsplit('/', 1)[-1].split(':')[0],
                'key': self.headers.get('x-goog-api-key')
                or (self.headers.get('Authorization') or '').removeprefix('Bearer ')
                or self.headers.get('x-api-key'),
                'tools': tools,
                'effort': body.get('reasoning_effort'),
            }
        )
        if self.server.refuse:
            status, refusal = self.server.refuse
            return self._json(refusal, status)
        if result is not None:
            text, call = ANSWER + result.strip().splitlines()[0], None
        elif tools:
            text, call = '', {'path': self.server.read}
        else:
            text, call = PLAIN, None
        reply = _REPLIES[wire](body, text, call)
        if wire == 'chat-completions' and self.server.cost is not None:
            reply['usage']['cost'] = self.server.cost
        self._json(reply)


def _chat_reply(body, text, call):
    message = {'role': 'assistant', 'content': text or None}
    if call:
        message['tool_calls'] = [
            {
                'id': 'call_1',
                'type': 'function',
                'function': {'name': 'read_file', 'arguments': json.dumps(call)},
            }
        ]
    return {
        'model': body.get('model'),
        'choices': [{'message': message, 'finish_reason': 'tool_calls' if call else 'stop'}],
        'usage': {'prompt_tokens': USAGE[0], 'completion_tokens': USAGE[1]},
    }


def _messages_reply(body, text, call):
    content = [{'type': 'text', 'text': text}] if text else []
    if call:
        content.append({'type': 'tool_use', 'id': 'toolu_1', 'name': 'read_file', 'input': call})
    return {
        'type': 'message',
        'role': 'assistant',
        'model': body.get('model'),
        'content': content,
        'stop_reason': 'tool_use' if call else 'end_turn',
        'usage': {'input_tokens': USAGE[0], 'output_tokens': USAGE[1]},
    }


def _gemini_reply(_body, text, call):
    parts = [{'text': text}] if text else []
    if call:
        parts.append({'functionCall': {'name': 'read_file', 'args': call}})
    return {
        'candidates': [{'content': {'role': 'model', 'parts': parts}, 'finishReason': 'STOP'}],
        'usageMetadata': {'promptTokenCount': USAGE[0], 'candidatesTokenCount': USAGE[1]},
    }


_ROUTES = {
    'chat-completions': lambda p: p == '/v1/chat/completions',
    'messages': lambda p: p == '/v1/messages',
    'gemini': lambda p: p.startswith('/v1beta/models/') and p.endswith(':generateContent'),
}
_REPLIES = {'chat-completions': _chat_reply, 'messages': _messages_reply, 'gemini': _gemini_reply}


class VendorStub:
    """`with VendorStub() as stub:` — `stub.url` to dial, `stub.seen` for what arrived.

    `wires` is which of the three it serves; a route outside them is a 404, which is what a
    real server on the other wire answers. `refuse=(status, body)` answers every model turn
    with that error instead — a vendor that denies the account, or has no quota for it.
    `cost` is the USD each chat-completions round reports it billed (OpenRouter's `usage.cost`)."""

    def __init__(
        self,
        wires=tuple(_ROUTES),
        models=('stub-model',),
        port=0,
        read='README.md',
        refuse=None,
        cost=None,
    ):
        self._server = http.server.ThreadingHTTPServer(('127.0.0.1', port), _Handler)
        self._server.wires, self._server.models, self._server.seen = wires, models, []
        self._server.read, self._server.refuse, self._server.cost = read, refuse, cost
        self.seen = self._server.seen
        self.url = f'http://127.0.0.1:{self._server.server_address[1]}'

    def __enter__(self):
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_exc):
        self._server.shutdown()
        self._server.server_close()

    def turns(self, wire=None):
        """The requests that were model turns (on `wire`, when named)."""
        return [s for s in self.seen if wire in (None, s['wire'])]
