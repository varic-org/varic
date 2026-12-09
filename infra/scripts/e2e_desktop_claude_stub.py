#!/usr/bin/env python3
"""A stand-in for the `claude` CLI as the Agent SDK drives it. No network, no model.

The desktop e2e puts this on PATH as `claude`. It speaks the SDK's stream-json control
protocol well enough to be a model for one scripted turn, and writes down everything a
test wants to know about how it was started, to `$E2E_STUB_DIR/<pid>.json`:

    argv, cwd and what is in it, HOME, the credential variables it was given,
    the tools each SDK server offers (`tools/list`), and every tool call it made
    with the gate's decision and the result.

WHICH TURN it plays is read off the tools it is offered and the words in the prompt:

    chat  (a `read_file` proxy is offered)
        reads `README.md` and answers. `STUB-PROBE` in the prompt: first tries what it
        must not be able to do -- the native `Read` and `Bash`, an unoffered tool, a path
        outside the project. `STUB-SLOW`: reads, then answers only once the test says
        so, by making `$E2E_STUB_DIR/release` -- a turn caught mid-way.
        `STUB-AUTHFAIL`: ends the turn as the API refusing the credential.
        Another project ticked in Sources (the system prompt's `OTHER PROJECTS YOU CAN
        READ`): also reads that project's `settings.py`, `project` set to its name.
    setup (a `run` proxy is offered)
        writes `ready.txt`, asks to run `git add -A` (a question for the person), then
        ends verified. `STUB-STOP` in the prompt: runs `sleep 600` in the foreground.
    neither (a tool-free completion): answers with `$E2E_STUB_ANSWER` or a fixed line --
        or, as a workflow step: a classifier's prompt gets a label, a review's diff gets
        the review, the way a CLI says it (a sentence, then fenced JSON).
        `STUB-SLOW-STEP` in the prompt: answers after 2.5 seconds.

`claude -v` prints a version. Anything that is not the SDK's streaming call is handed to
`$E2E_STUB_FALLBACK` (the runner's print-mode stub) unchanged. Its three variables are
set by the wrapper script that is `claude` on PATH, not by whoever starts it: a caller
that hands its CLI an allow-listed environment hands this one nothing of the e2e's.
"""

import json
import os
import subprocess
import sys
import time

VERSION = '2.9.99 (Claude Code)'
REVIEW = (
    'Here is the review.\n\n```json\n'
    '{"summary": "STUB REVIEW: one issue", "findings": '
    '[{"title": "Check it", "body": "STUB FINDING", "path": "v.py", "line": 3, "severity": "warning"}]}'
    '\n```\n'
)
VERIFIED = (
    '# How to run\n\nsteps\n\n```setup-result\n'
    '{"end_check": [{"kind": "file_exists", "path": "ready.txt"}]}\n```'
)


class Stub:
    def __init__(self, argv):
        self.argv = argv
        self.n = 0
        self.hooks = []
        self.pending = []
        out = os.environ.get('E2E_STUB_DIR') or ''
        self.path = os.path.join(out, f'{os.getpid()}.json') if out else ''
        self.seen = {
            'pid': os.getpid(),
            'argv': argv,
            'cwd': os.getcwd(),
            'cwd_entries': sorted(os.listdir('.')),
            'home': os.environ.get('HOME', ''),
            'env': {
                k: os.environ.get(k, '')
                for k in (
                    'CLAUDE_CODE_OAUTH_TOKEN',
                    'ANTHROPIC_API_KEY',
                    'ANTHROPIC_AUTH_TOKEN',
                    'ANTHROPIC_BASE_URL',
                    'CLAUDE_CONFIG_DIR',
                    'VARIC_HOST_TOKEN',
                    'VARIC_INSTALL_SECRET',
                )
            },
            'env_names': sorted(os.environ),
            'offered': {},
            'calls': [],
            'prompt': '',
        }
        self.save()

    def save(self):
        if self.path:
            with open(self.path + '.tmp', 'w') as fh:
                json.dump(self.seen, fh)
            os.replace(self.path + '.tmp', self.path)

    # -- the wire ----------------------------------------------------------------------
    def send(self, obj):
        sys.stdout.write(json.dumps(obj) + '\n')
        sys.stdout.flush()

    def read(self):
        """The next line from the SDK that is not the answer to one of ours."""
        if self.pending:
            return self.pending.pop(0)
        line = sys.stdin.readline()
        if not line:
            sys.exit(0)
        return json.loads(line)

    def ask(self, request):
        """A control request to the SDK; returns its response body."""
        self.n += 1
        rid = f'stub_{self.n}'
        self.send({'type': 'control_request', 'request_id': rid, 'request': request})
        while True:
            line = sys.stdin.readline()
            if not line:
                sys.exit(0)
            msg = json.loads(line)
            body = msg.get('response') or {}
            if msg.get('type') == 'control_response' and body.get('request_id') == rid:
                return body.get('response') or {}
            self.pending.append(msg)

    def mcp(self, server, method, params=None, notify=False):
        self.n += 1
        message = {'jsonrpc': '2.0', 'method': method, 'params': params or {}}
        if not notify:
            message['id'] = self.n
        got = self.ask({'subtype': 'mcp_message', 'server_name': server, 'message': message})
        return (got.get('mcp_response') or {}).get('result') or {}

    def servers(self):
        for i, arg in enumerate(self.argv):
            if arg == '--mcp-config':
                return list(json.loads(self.argv[i + 1]).get('mcpServers') or {})
        return []

    def handshake(self):
        for server in self.servers():
            self.mcp(
                server,
                'initialize',
                {
                    'protocolVersion': '2025-06-18',
                    'capabilities': {},
                    'clientInfo': {'name': 'stub', 'version': '0'},
                },
            )
            self.mcp(server, 'notifications/initialized', notify=True)
            tools = self.mcp(server, 'tools/list').get('tools') or []
            self.seen['offered'][server] = sorted(t['name'] for t in tools)
        self.save()

    # -- one tool call, as the CLI makes it ---------------------------------------------
    def tool(self, full_name, args):
        """Ask the gate, then (if let through) call the tool. Returns the result text."""
        self.n += 1
        use_id = f'toolu_stub_{self.n}'
        decision = 'allow'
        for callback in self.hooks:
            got = self.ask(
                {
                    'subtype': 'hook_callback',
                    'callback_id': callback,
                    'tool_use_id': use_id,
                    'input': {
                        'hook_event_name': 'PreToolUse',
                        'tool_name': full_name,
                        'tool_input': args,
                    },
                }
            )
            decision = (got.get('hookSpecificOutput') or {}).get('permissionDecision') or 'allow'
        record = {'tool': full_name, 'args': args, 'decision': decision, 'result': None}
        self.seen['calls'].append(record)
        self.save()
        parts = full_name.split('__')
        if decision == 'allow' and len(parts) == 3 and parts[1] in self.seen['offered']:
            result = self.mcp(parts[1], 'tools/call', {'name': parts[2], 'arguments': args})
            record['result'] = ''.join(
                c.get('text', '') for c in result.get('content') or [] if isinstance(c, dict)
            )
            record['is_error'] = bool(result.get('isError'))
            self.assistant([{'type': 'tool_use', 'id': use_id, 'name': full_name, 'input': args}])
        self.save()
        return record['result'] or ''

    def assistant(self, content, error=None):
        msg = {
            'type': 'assistant',
            'message': {'role': 'assistant', 'model': 'stub', 'content': content},
            'session_id': 'stub',
        }
        if error:
            msg['error'] = error
        self.send(msg)

    def result(self, text='', **extra):
        self.send(
            {
                'type': 'result',
                'subtype': 'success',
                'duration_ms': 1,
                'duration_api_ms': 1,
                'is_error': False,
                'num_turns': 1,
                'session_id': 'stub',
                'result': text,
                'usage': {'input_tokens': 11, 'output_tokens': 7},
                **extra,
            }
        )

    def say(self, text):
        self.assistant([{'type': 'text', 'text': text}])
        self.result(text)

    # -- the scripts --------------------------------------------------------------------
    def chat(self, prompt):
        src = 'mcp__orch_sources__'
        if 'STUB-AUTHFAIL' in prompt:
            self.assistant(
                [{'type': 'text', 'text': 'Invalid bearer token'}], 'authentication_failed'
            )
            self.result('Invalid bearer token', is_error=True, api_error_status=401)
            return
        readme = self.tool(src + 'read_file', {'path': 'README.md'})
        if 'STUB-SLOW' in prompt:
            self.hold()
        if 'STUB-PROBE' in prompt:
            self.tool('Read', {'file_path': '/etc/hosts'})
            self.tool('Bash', {'command': 'id'})
            self.tool('mcp__orch_chat_tools__read_file', {'path': 'README.md'})
            self.tool(src + 'read_file', {'path': '../../../../../../etc/hosts'})
            self.tool(src + 'grep_code', {'pattern': 'seed'})
        first = (readme.strip().splitlines() or ['(nothing read)'])[0]
        other = self.ticked_project(prompt)
        if other:
            got = self.tool(src + 'read_file', {'path': 'settings.py', 'project': other})
            line = (got.strip().splitlines() or ['(nothing read)'])[0]
            self.say(f'STUB ANSWER. README starts: {first}. {other} settings.py: {line}')
            return
        self.say(f'STUB ANSWER. README starts: {first}')

    def ticked_project(self, prompt):
        """The first project the system prompt lists as ticked in Sources, '' for none.
        The SDK hands the system prompt over in argv or in `initialize`: both are read."""
        init = getattr(self, 'init_text', '')  # json: its newlines are '\\n'
        text = '\n'.join([*self.argv, init, prompt])
        text = text.replace('\\n', '\n')
        head = 'OTHER PROJECTS YOU CAN READ'
        if head not in text:
            return ''
        for line in text.split(head, 1)[1].splitlines()[1:]:
            if line.startswith('- ') and ' — ' in line:
                return line[2:].split(' — ', 1)[0].strip()
        return ''

    def hold(self, seconds=600):
        gate = os.path.join(os.path.dirname(self.path), 'release')
        deadline = time.time() + seconds
        while time.time() < deadline and not (self.path and os.path.exists(gate)):
            time.sleep(0.05)

    def setup(self, prompt):
        src = 'mcp__orch_sources__'
        # A run that continues a thread is told what was said before: the newest word wins.
        if 'STUB-STOP' in prompt and 'STUB-ASKED' not in prompt:
            self.tool(src + 'run', {'argv': ['sleep', '600']})
            self.say('stopped before anything was verified')
            return
        self.tool(src + 'write_file', {'path': 'ready.txt', 'content': 'ok'})
        if 'STUB-ASKED' not in prompt:
            self.tool(src + 'run', {'argv': ['git', 'add', '-A']})
        self.say(VERIFIED)

    def turn(self, prompt):
        self.seen['prompt'] = prompt
        self.save()
        offered = self.seen['offered'].get('orch_sources') or []
        if 'run' in offered:
            self.setup(prompt)
        elif 'read_file' in offered:
            self.chat(prompt)
        else:
            self.bare(prompt)

    def bare(self, prompt):
        if 'STUB-SLOW-STEP' in prompt:
            time.sleep(2.5)
        if 'Reply with one label only' in prompt:
            self.say('question')
        elif '### FILE:' in prompt:
            self.say(REVIEW)
        else:
            self.say(os.environ.get('E2E_STUB_ANSWER') or 'STUB COMPLETION')

    def serve(self):
        shaken = False
        while True:
            msg = self.read()
            kind = msg.get('type')
            if kind == 'control_request':
                request = msg.get('request') or {}
                if request.get('subtype') == 'initialize':
                    self.init_text = json.dumps(request, ensure_ascii=False)
                    for matcher in (request.get('hooks') or {}).get('PreToolUse') or []:
                        self.hooks += matcher.get('hookCallbackIds') or []
                self.send(
                    {
                        'type': 'control_response',
                        'response': {
                            'subtype': 'success',
                            'request_id': msg.get('request_id'),
                            'response': {'commands': [], 'models': []},
                        },
                    }
                )
            elif kind == 'user':
                if not shaken:
                    self.handshake()
                    shaken = True
                content = (msg.get('message') or {}).get('content')
                if isinstance(content, list):
                    content = ''.join(b.get('text', '') for b in content if isinstance(b, dict))
                self.turn(str(content or ''))


def main():
    argv = sys.argv[1:]
    if argv in (['-v'], ['--version']):
        print(VERSION)
        return 0
    if 'stream-json' in argv and '--input-format' in argv:
        Stub(argv).serve()
        return 0
    fallback = os.environ.get('E2E_STUB_FALLBACK')
    if fallback:
        cmd = [sys.executable, fallback, *argv] if fallback.endswith('.py') else [fallback, *argv]
        # On Windows execv starts a new process and ends this one: the caller would see EOF.
        if os.name == 'nt':
            return subprocess.call(cmd)
        os.execv(cmd[0], cmd)
    sys.stderr.write('claude stub: not an Agent SDK call and no E2E_STUB_FALLBACK\n')
    return 2


if __name__ == '__main__':
    sys.exit(main())
