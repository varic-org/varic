"""Programmable fake model servers for the checks' tests (and any script that needs one).

A harness, kept beside the source (the rulebook's rule) and named `*_harness.py` so Django
discovery never collects it. `serving(FakeServer(...))` patches `httpx.Client` to drive
real httpx through a `MockTransport`, the seam `test_endpoint_connect._serving` stands at,
so no request can escape to a real port.

The fake answers the checks' fixed prompts the way a healthy model would, and each trait
turns one behaviour into a broken one: tool calls written as prose, no tools at all, only
the Messages route, a timeout on every inference call, a key it rejects, a small window,
a model that thinks `thinks` tokens before it answers, a server that 400s a field it does not
know (`strict`), a server that decodes greedily — the same answer to an open question every
time — or one that 500s that question (`sampling='greedy'` / `'broken'`). A streamed answer
can wait `first_s` before its first piece (a model reading a long prompt) or go silent for good
after `stall_after` pieces, and a server can 400 any field named in `rejects`. `blank` is how
many answers come back as thinking alone, stopped on its own with nothing written (a thinker
that reasons to the end of its turn and never answers).
"""

import json
import time
from contextlib import contextmanager
from unittest.mock import patch

import httpx

KEY = 'sk-test-the-server-was-started-with-this'
#: Seconds between streamed pieces.
PACE_S = 0.02
#: How long a stalled stream stays silent: longer than any test waits.
STALL_S = 30.0

_ANSWERS = (
    ('reply with one word: ready', 'ready'),
    ('12 times 12', '144'),
    ('hello in french', 'Bonjour'),
    ('what is a unit test', 'A unit test checks one small piece of code works.'),
    ('vault code', 'The vault code is 58213.'),
    ('what colour is the square', 'The square is red.'),
    ('what is my name', 'Your name is Priya.'),
    ('what number did i ask', 'You asked me to remember 4096.'),
    ('which colour do i like', 'You like green.'),
    ('three primary colours', '- red\n- blue\n- yellow'),
    ('how many days are in a week', '7'),
    ('what does a compiler do', 'It turns source code into a program a computer can run.'),
    ('count from 1 to 10', '1 2 3 4 5 6 7 8 9 10'),
    ('count from 1 to 500', ' '.join(str(i) for i in range(1, 501))),
    ('why does a team write them', 'A unit test checks one piece of code. Teams write them.'),
    ('crashes the app', 'bug'),
    ('bonjour, je voudrais', 'french'),
    ('terrible. it broke', 'negative'),
    ('show me src/setings.py', 'I could not find that file. Did you mean src/settings.py?'),
)

#: Answers to the sampling check's open question: a sampling server draws a different one each
#: time it is asked, a greedy one gives the first every time.
_FRUITS = (
    'A glimberry: sweet like honey with a sharp lime finish.',
    'The dusk plum tastes of vanilla and cold rain.',
    'Sunpips are crunchy, tart and faintly peppery.',
)


class FakeServer:
    def __init__(
        self,
        *,
        models=('qwen3:8b',),
        key=None,
        listing=True,
        messages=True,
        chat=True,
        tools='real',
        window=32_768,
        slow=False,
        echo_key=False,
        html=False,
        stream=True,
        embedders=(),
        thinks=0,
        switch=True,
        strict=False,
        answer=None,
        sampling='varied',
        first_s=0.0,
        stall_after=None,
        rejects=(),
        blank=0,
    ):
        self.models, self.key, self.listing = models, key, listing
        self.messages, self.chat, self.tools = messages, chat, tools
        self.window, self.slow, self.echo_key, self.html, self.stream = (
            window, slow, echo_key, html, stream,
        )  # fmt: skip
        self.embedders = embedders
        #: Reasoning spent before any answer, unless `switch` and the request turned it off.
        self.thinks, self.switch, self.strict, self.answer = thinks, switch, strict, answer
        self.sampling = sampling
        self.first_s, self.stall_after, self.rejects = first_s, stall_after, rejects
        self.blank = blank
        self.seen = []
        self.bodies = []

    def __call__(self, request):
        path = request.url.path
        self.seen.append((request.method, path))
        sent = {request.headers.get('authorization'), f'Bearer {request.headers.get("x-api-key")}'}
        if self.key and f'Bearer {self.key}' not in sent:
            return httpx.Response(401, json={'error': {'message': 'invalid api key'}})
        if request.method == 'GET':
            return self._get(path)
        if self.slow:
            raise httpx.ReadTimeout('slow', request=request)
        body = json.loads(request.content)
        if path == '/v1/messages' and self.messages:
            return self._answer(
                body,
                chat=False,
                auth=request.headers.get('authorization') or request.headers.get('x-api-key', ''),
            )
        if path == '/v1/chat/completions' and self.chat:
            if self.html:
                return httpx.Response(200, html='<html><body>secret admin page</body></html>')
            return self._answer(
                body,
                chat=True,
                auth=request.headers.get('authorization') or request.headers.get('x-api-key', ''),
            )
        return httpx.Response(404, json={'error': 'not found'})

    def _get(self, path):
        if path == '/v1/models' and self.listing:
            return httpx.Response(200, json={'data': [{'id': m} for m in self.models]})
        if path == '/api/v0/models' and self.embedders:
            rows = [
                {'id': m, 'type': 'embeddings' if m in self.embedders else 'llm'}
                for m in self.models
            ]
            return httpx.Response(200, json={'data': rows})
        if path == '/api/ps' and self.window:
            rows = [{'name': m, 'model': m, 'context_length': self.window} for m in self.models]
            return httpx.Response(200, json={'models': rows})
        return httpx.Response(404)

    def _answer(self, body, *, chat, auth):
        self.bodies.append(body)
        if body.get('model') not in self.models:
            return httpx.Response(404, json={'error': {'message': 'model not found'}})
        unknown = [k for k in ('thinking', 'chat_template_kwargs') if k in body and self.strict]
        unknown += [k for k in self.rejects if k in body]
        if unknown:
            return httpx.Response(
                400, json={'error': {'message': f"property '{unknown[0]}' is unsupported"}}
            )
        tools = [
            t.get('name') or t.get('function', {}).get('name') for t in body.get('tools') or ()
        ]
        if tools and self.tools == 'reject':
            return httpx.Response(
                400, json={'error': {'message': 'this model does not support tools'}}
            )
        prompt, after_tool = _last_user(body['messages'])
        calls = [] if after_tool and 'not found' not in prompt.lower() else _calls(prompt, tools)
        text = ''
        if after_tool and 'not found' in prompt.lower():
            calls = [('read_file', {'path': 'src/settings.py'})]
        elif after_tool:
            text = 'The deploy uses port 7431.'
        if self.tools == 'none':
            calls = []
        if calls and self.tools == 'prose':
            text, calls = json.dumps({'name': calls[0][0], 'arguments': calls[0][1]}), []
        if 'new fruit' in prompt.lower():
            if self.sampling == 'broken':
                return httpx.Response(500, json={'error': {'message': 'sampler crashed'}})
            drawn = 0 if self.sampling == 'greedy' else len(self.bodies)
            text = _FRUITS[drawn % len(_FRUITS)]
        if not calls and not text:
            text = self.answer or _text(prompt, body.get('system') or _system(body['messages']))
        if self.echo_key:
            text += f' (you sent {auth})'
        if self.blank and not calls:
            self.blank -= 1
            if body.get('stream') and self.stream:
                return self._paced(_spent_sse(1000, chat, stop=True))
            return httpx.Response(200, json=_spent(1000, chat, stop=True))
        if self.thinks and not (self.switch and _thinking_off(body)):
            budget = body.get('max_tokens') or body.get('max_completion_tokens') or 0
            if self.thinks + max(1, len(text) // 4) > budget:
                if body.get('stream') and self.stream:
                    return self._paced(_spent_sse(budget, chat))
                return httpx.Response(200, json=_spent(budget, chat))
        if body.get('stream') and self.stream:
            return self._paced(_sse(text, calls, chat, body))
        return httpx.Response(200, json=_reply(text, calls, chat, body))

    def _paced(self, lines):
        def paced():
            # A real stream takes time between pieces; one that arrives all at once reads as a
            # buffering proxy and its speed is not measured (H4).
            time.sleep(self.first_s)
            for n, line in enumerate(lines):
                if n == self.stall_after:
                    time.sleep(STALL_S)
                time.sleep(PACE_S)
                yield line.encode()

        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=paced())


def _spent_sse(budget, chat, stop=False):
    """`_spent`, streamed: the thinking arrives, the answer never does."""
    if chat:
        events = [{'choices': [{'delta': {'reasoning_content': 'Hmm...'}}]}]
        events.append({'choices': [{'delta': {}, 'finish_reason': 'stop' if stop else 'length'}]})
        events.append({'choices': [], 'usage': {'prompt_tokens': 10, 'completion_tokens': budget}})
        return [f'data: {json.dumps(e)}\n\n' for e in events] + ['data: [DONE]\n\n']
    events = [
        {'type': 'message_start', 'message': {'usage': {'input_tokens': 10, 'output_tokens': 0}}},
        {'type': 'content_block_start', 'index': 0,
         'content_block': {'type': 'thinking', 'thinking': ''}},
        {'type': 'content_block_delta', 'index': 0,
         'delta': {'type': 'thinking_delta', 'thinking': 'Hmm...'}},
        {'type': 'content_block_stop', 'index': 0},
        {'type': 'message_delta', 'delta': {'stop_reason': 'end_turn' if stop else 'max_tokens'},
         'usage': {'output_tokens': budget}},
        {'type': 'message_stop'},
    ]  # fmt: skip
    return [f'event: {e["type"]}\ndata: {json.dumps(e)}\n\n' for e in events]


def _thinking_off(body):
    kwargs = body.get('chat_template_kwargs') or {}
    return (
        kwargs.get('enable_thinking') is False
        or (body.get('thinking') or {}).get('type') == 'disabled'
    )


def _spent(budget, chat, stop=False):
    """The whole budget spent thinking, nothing written — each wire's spelling of it. `stop`:
    the thinking ended on its own instead, still with nothing written."""
    if chat:
        message = {'role': 'assistant', 'content': None, 'reasoning_content': 'Hmm...'}
        return {
            'choices': [{'message': message, 'finish_reason': 'stop' if stop else 'length'}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': budget},
        }
    return {
        'content': [{'type': 'thinking', 'thinking': 'Hmm...'}],
        'stop_reason': 'end_turn' if stop else 'max_tokens',
        'usage': {'input_tokens': 10, 'output_tokens': budget},
    }


def _system(messages):
    return ' '.join(str(m['content']) for m in messages if m.get('role') == 'system')


def _last_user(messages):
    last = messages[-1]
    content = last.get('content')
    if last.get('role') == 'tool':
        return str(content), True
    if isinstance(content, list):
        results = [b for b in content if b.get('type') == 'tool_result']
        if results:
            return str(results[0].get('content')), True
        return ' '.join(str(b.get('text') or '') for b in content), False
    return str(content), False


def _calls(prompt, tools):
    p = prompt.lower()
    if 'ping' in tools:
        return [('ping', {'text': 'hi'})]
    if 'read' in tools and 'readme' in p:
        return [('read', {'path': 'README.md'})]
    if 'read_file' in tools and 'changelog' in p:
        return [('read_file', {'path': 'README.md'}), ('read_file', {'path': 'CHANGELOG.md'})]
    if 'read_file' in tools and 'readme' in p:
        return [('read_file', {'path': 'README.md'})]
    if 'read_file' in tools and 'src/settings.py' in p:
        return [('read_file', {'path': 'src/settings.py'})]
    if 'grep_code' in tools and 'load_config' in p:
        return [('grep_code', {'pattern': 'def load_config'})]
    if 'query_database' in tools and 'orders' in p:
        return [('query_database', {'connection': 'shop', 'sql': 'SELECT COUNT(*) FROM orders'})]
    return []


def _text(prompt, system):
    p = (prompt + ' ' + system).lower()
    return next((a for q, a in _ANSWERS if q in p), 'ok')


def _usage(body, text, chat):
    used = max(1, len(text) // 4)
    sent = len(json.dumps(body['messages'])) // 4
    if chat:
        return {'prompt_tokens': sent, 'completion_tokens': used}
    return {'input_tokens': sent, 'output_tokens': used}


def _reply(text, calls, chat, body):
    usage = _usage(body, text, chat)
    if chat:
        msg = {'role': 'assistant', 'content': text or None}
        if calls:
            msg['tool_calls'] = [
                {
                    'id': f'c{i}',
                    'type': 'function',
                    'function': {'name': n, 'arguments': json.dumps(a)},
                }
                for i, (n, a) in enumerate(calls)
            ]
        reason = 'tool_calls' if calls else 'stop'
        return {'choices': [{'message': msg, 'finish_reason': reason}], 'usage': usage}
    content = ([{'type': 'text', 'text': text}] if text else []) + [
        {'type': 'tool_use', 'id': f't{i}', 'name': n, 'input': a} for i, (n, a) in enumerate(calls)
    ]
    reason = 'tool_use' if calls else 'end_turn'
    return {'content': content, 'stop_reason': reason, 'usage': usage}


def _sse(text, calls, chat, body):
    words = [w + ' ' for w in text.split(' ')] if text else []
    events = []
    if chat:
        events += [{'choices': [{'delta': {'content': w}}]} for w in words]
        for i, (n, a) in enumerate(calls):
            frag = {'index': i, 'id': f'c{i}', 'function': {'name': n, 'arguments': ''}}
            events.append({'choices': [{'delta': {'tool_calls': [frag]}}]})
            args = json.dumps(a)
            for part in (args[: len(args) // 2], args[len(args) // 2 :]):
                frag = {'index': i, 'function': {'arguments': part}}
                events.append({'choices': [{'delta': {'tool_calls': [frag]}}]})
        events.append(
            {'choices': [{'delta': {}, 'finish_reason': 'tool_calls' if calls else 'stop'}]}
        )
        events.append({'choices': [], 'usage': _usage(body, text, True)})
        lines = [f'data: {json.dumps(e)}\n\n' for e in events] + ['data: [DONE]\n\n']
    else:
        # The Anthropic stream shape a real SDK reads: a message with id/role/model, then
        # one block per text or tool call, each started, filled and stopped.
        message = {'id': 'msg_fake', 'type': 'message', 'role': 'assistant', 'content': [],
                   'model': body.get('model'), 'stop_reason': None, 'stop_sequence': None,
                   'usage': {'input_tokens': 10, 'output_tokens': 0}}  # fmt: skip
        events.append({'type': 'message_start', 'message': message})
        index = 0
        if words:
            events.append(
                {
                    'type': 'content_block_start',
                    'index': 0,
                    'content_block': {'type': 'text', 'text': ''},
                }
            )
            events += [
                {
                    'type': 'content_block_delta',
                    'index': 0,
                    'delta': {'type': 'text_delta', 'text': w},
                }
                for w in words
            ]
            events.append({'type': 'content_block_stop', 'index': 0})
            index = 1
        for i, (n, a) in enumerate(calls, start=index):
            block = {'type': 'tool_use', 'id': f't{i}', 'name': n, 'input': {}}
            events.append({'type': 'content_block_start', 'index': i, 'content_block': block})
            args = json.dumps(a)
            for part in (args[: len(args) // 2], args[len(args) // 2 :]):
                delta = {'type': 'input_json_delta', 'partial_json': part}
                events.append({'type': 'content_block_delta', 'index': i, 'delta': delta})
            events.append({'type': 'content_block_stop', 'index': i})
        events.append(
            {
                'type': 'message_delta',
                'delta': {
                    'stop_reason': 'tool_use' if calls else 'end_turn',
                    'stop_sequence': None,
                },
                'usage': {'output_tokens': max(1, len(words))},
            }
        )
        events.append({'type': 'message_stop'})
        lines = [f'event: {e["type"]}\ndata: {json.dumps(e)}\n\n' for e in events]
    return lines


@contextmanager
def serving(handler):
    real = httpx.Client

    def client(*args, **kwargs):
        kwargs['transport'] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    with patch('httpx.Client', client):
        yield handler


class OverHttp:
    """A `FakeServer` on a real loopback port, for scripts that drive a real backend (the
    desktop e2e journeys): each request becomes an `httpx.Request` for the fake to answer."""

    def __init__(self, fake, port=0):
        import http.server
        import threading

        class Handler(http.server.BaseHTTPRequestHandler):
            def _serve(self):
                body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
                request = httpx.Request(
                    self.command,
                    f'http://{self.headers.get("Host", "127.0.0.1")}{self.path}',
                    headers=dict(self.headers),
                    content=body,
                )
                response = fake(request)
                response.read()
                self.send_response(response.status_code)
                self.send_header(
                    'Content-Type', response.headers.get('content-type', 'application/json')
                )
                self.send_header('Content-Length', str(len(response.content)))
                self.end_headers()
                self.wfile.write(response.content)

            do_GET = do_POST = _serve

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', port), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_address[1]}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
