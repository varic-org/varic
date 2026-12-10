"""The part of `e2e_desktop_backend.py` that is chat and ticket extraction on the Claude
subscription: the backend starts the `claude` CLI itself, for one turn, with the stored
token -- here a stub CLI (`e2e_desktop_claude_stub.py`) that speaks the Agent SDK's
protocol and writes down how it was started.

Not run on its own: `e2e_desktop_backend.py` boots the server and calls `journey`.
"""

import http.server
import json
import os
import shlex
import threading
import time

import e2e_desktop_sse as sse
import e2e_kit as base

MODEL = 'claude-sonnet-4-6'
BUSY = 'Two requests are already running on your Claude subscription'
TICKET = {
    'what_to_do': 'Add a hello file.',
    'acceptance_criteria': ['HELLO.txt exists'],
    'prerequisites': [],
    'notes': '',
}
NATIVE = ('Read', 'Bash', 'mcp__orch_chat_tools__read_file')


def install_stub(binhome, py, worker_text, stub_dir):
    """`claude` on PATH: the Agent SDK's calls go to the protocol stub, the runner's
    print-mode calls fall through to the worker stub it has always had. What the stub
    needs is written into the wrapper, so it does not depend on its caller's environment."""
    worker = os.path.join(binhome, 'claude-worker')
    stub = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'e2e_desktop_claude_stub.py')
    wrapper = (
        f'#!/bin/sh\nE2E_STUB_FALLBACK={shlex.quote(worker)} E2E_STUB_DIR={shlex.quote(stub_dir)} '
        f'E2E_STUB_ANSWER={shlex.quote(json.dumps(TICKET))} exec {shlex.quote(py)} '
        f'{shlex.quote(stub)} "$@"\n'
    )
    for path, text in ((worker, worker_text), (os.path.join(binhome, 'claude'), wrapper)):
        with open(path, 'w') as f:
            f.write(text)
        os.chmod(path, 0o755)


def chat(api, pid, message, **body):
    path = f'/chat/stream/?project_id={pid}'
    # Nothing ticked unless a turn says so: every project is on by default (R738), and these
    # turns are about THIS project's folder, not the workspace's others.
    body.setdefault('sources', [])
    return sse.Stream(api, path, {'message': message, 'model': MODEL, **body})


class FakeAnthropic(http.server.BaseHTTPRequestHandler):
    """The Messages API at loopback, for the API-key project's turn: one `read_file` tool
    round, then an answer -- the same turn the stub CLI plays."""

    seen: list = []

    def log_message(self, *_args):
        pass

    def do_GET(self):  # noqa: N802 -- the key check
        self._json({'data': []})

    def _json(self, body):
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
        # anthropic 1.x sends the key as `x-api-key`, 2.x as `Authorization: Bearer`.
        auth = self.headers.get('authorization') or ''
        key = self.headers.get('x-api-key') or (auth[7:] if auth[:7].lower() == 'bearer ' else None)
        type(self).seen.append({'key': key, 'path': self.path})
        if not body.get('stream'):
            return self._json({'input_tokens': 1})
        answered = any(
            isinstance(m.get('content'), list)
            and any(b.get('type') == 'tool_result' for b in m['content'] if isinstance(b, dict))
            for m in body.get('messages') or []
        )
        if answered:
            block = {'type': 'text', 'text': ''}
            deltas = [
                {'type': 'text_delta', 'text': t}
                for t in ('STUB ANSWER. README ', 'starts: seed, and this is the vendor path.')
            ]
            stop = 'end_turn'
        else:
            block = {'type': 'tool_use', 'id': 'toolu_fake_1', 'name': 'read_file', 'input': {}}
            deltas = [{'type': 'input_json_delta', 'partial_json': '{"path": "README.md"}'}]
            stop = 'tool_use'
        message = {
            'id': 'msg_fake',
            'type': 'message',
            'role': 'assistant',
            'model': body.get('model'),
            'content': [],
            'stop_reason': None,
            'stop_sequence': None,
            'usage': {'input_tokens': 11, 'output_tokens': 1},
        }
        events = [
            ('message_start', {'message': message}),
            ('content_block_start', {'index': 0, 'content_block': block}),
            *(('content_block_delta', {'index': 0, 'delta': d}) for d in deltas),
            ('content_block_stop', {'index': 0}),
            (
                'message_delta',
                {
                    'delta': {'stop_reason': stop, 'stop_sequence': None},
                    'usage': {'output_tokens': 7},
                },
            ),
            ('message_stop', {}),
        ]
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        for name, data in events:
            self.wfile.write(
                f'event: {name}\ndata: {json.dumps({"type": name, **data})}\n\n'.encode()
            )
        self.wfile.flush()


def journey(api, pid, repo, token, stub_dir, vendor_port, home):
    """`pid` is a project on this computer that spends the stored subscription `token`."""
    print('\n== Chat on the Claude subscription (the backend starts the CLI; stub CLI) ==')
    # --- one turn: the frames, the row, and what the CLI was given -------------------
    turn = chat(api, pid, 'STUB-PLAIN what is in the README?')
    frames = turn.rest()
    kinds = [next(iter(f)) for f in frames]
    base.check(
        'chat/stream/ on a subscription project -> its chat named, status, ONE delta, done',
        turn.status == 200 and kinds == ['conversation_id', 'status', 'delta', 'done']
        and sse.names_its_chat(frames)
        and frames[0]['conversation_id'] == frames[-1].get('conversation_id'),
        f'{turn.status} {turn.detail} {sse.shape(frames)}',
    )  # fmt: skip
    if not frames or 'done' not in frames[-1]:
        return None
    done = frames[-1]
    answer = ''.join(f.get('delta', '') for f in frames)
    base.check('the answer came from the folder', answer.endswith('README starts: seed'), answer)
    s, kept = api.call(
        'GET', f'/conversations/{done["conversation_id"]}/messages/?project_id={pid}'
    )
    rows = (kept or {}).get('messages') or [] if s == 200 else []
    row = next((m for m in rows if str(m.get('id')) == done['message_id']), {})
    base.check(
        'the answer is kept on the conversation, with tokens and no price',
        row.get('content') == answer and done['tokens_input'] == 11 and done['cost_usd'] is None,
        f'{s} {row} {done}',
    )
    (note,) = sse.stub_notes(stub_dir, lambda n: 'STUB-PLAIN what' in n['prompt'])[-1:] or [{}]
    env = note.get('env') or {}
    base.check(
        'the CLI had the stored token, and no API key though one is in the server environment',
        env.get('CLAUDE_CODE_OAUTH_TOKEN') == token
        and not any(env.get(k) for k in ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BASE_URL')),
        f'{ {k: bool(v) for k, v in env.items()} }',
    )  # fmt: skip
    names = set(note.get('env_names') or ['?'])
    base.check(
        'no server secret reached the CLI BY NAME, nor its Django settings, and the token is not in its argv',
        not names & {'VARIC_HOST_TOKEN', 'VARIC_INSTALL_SECRET', 'ANTHROPIC_API_KEY', 'VARIC_DATA_DIR'}
        and not [n for n in names if n.startswith('DJANGO_')]
        and token not in ' '.join(note.get('argv') or []),
        f'{sorted(names)}',
    )  # fmt: skip
    base.check(
        "the CLI's folder is an empty temp folder and its home is not the person's",
        note.get('cwd_entries') == [] and not note.get('cwd', repo).startswith(repo)
        and note.get('home') not in ('', home) and env.get('CLAUDE_CONFIG_DIR', '').startswith(note.get('home', '-')),
        f'cwd={note.get("cwd")} {note.get("cwd_entries")} home={note.get("home")}',
    )  # fmt: skip
    argv = note.get('argv') or []
    base.check(
        'the CLI was started with every built-in tool and settings source off',
        sse.flag(argv, '--tools') == '' and sse.flag(argv, '--setting-sources') == ''
        and 'Bash' in (sse.flag(argv, '--disallowedTools') or ''),
        ' '.join(a for a in argv if a.startswith('--'))[:300],
    )  # fmt: skip
    offered = note.get('offered') or {}
    base.check(
        "the only tools offered are the backend's own",
        offered.get('orch_chat_tools') == [] and set(offered.get('orch_sources') or [])
        >= {'read_file', 'grep_code'} and set(offered) == {'orch_chat_tools', 'orch_sources'},
        f'{offered}',
    )  # fmt: skip
    flags = ' '.join(a.split('=')[0] for a in argv if a.startswith('--'))
    print(f'        (the CLI flags: {flags})')
    print(f'        (offered: {offered})')

    # --- what it cannot do ------------------------------------------------------------
    chat(api, pid, 'STUB-PROBE try everything').rest()
    (probe,) = sse.stub_notes(stub_dir, lambda n: 'STUB-PROBE' in n['prompt'])[-1:] or [{}]
    calls = {c['tool']: c for c in probe.get('calls') or [] if c['tool'] in NATIVE}
    base.check(
        'a native Read, a native Bash and an unoffered tool are all refused',
        len(calls) == 3 and all(c['decision'] == 'deny' for c in calls.values()),
        f'{ {t: c["decision"] for t, c in calls.items()} }',
    )
    outside = next(
        (c for c in probe.get('calls') or [] if '..' in str(c['args'].get('path', ''))), {}
    )
    base.check(
        "a path outside the folder is refused by the box's jail",
        outside.get('decision') == 'allow' and 'localhost' not in (outside.get('result') or '')
        and bool(outside.get('result')),
        f'{outside}',
    )  # fmt: skip
    print(
        f'        (the read of {outside.get("args")} answered: {(outside.get("result") or "")[:80]!r})'
    )

    # --- the person closes the window mid-turn: the turn finishes and is saved ----------
    release = os.path.join(stub_dir, 'release')
    opened = chat(api, pid, 'STUB-PLAIN before the close').rest()[-1:]
    conversation = opened[0].get('conversation_id') if opened else ''

    def replies():
        """The answers kept on that conversation, oldest first."""
        s, kept = api.call('GET', f'/conversations/{conversation}/messages/?project_id={pid}')
        rows = (kept or {}).get('messages') or [] if s == 200 else []
        return [m['content'] for m in rows if m.get('role') == 'assistant']

    before = len(replies())
    slow = chat(api, pid, 'STUB-SLOW one', conversation_id=conversation)
    slow.until(lambda f: 'status' in f, 20)
    running = sse.wait_for(
        lambda: sse.stub_notes(stub_dir, lambda n: 'STUB-SLOW one' in n['prompt'])
    )
    cli = running[-1]['pid'] if running else 0
    slow.close()
    base.check(
        'closing the stream mid-turn leaves the CLI running',
        bool(cli) and sse.gone_within(cli, 2) is None and len(replies()) == before,
        f'pid {cli}',
    )
    open(release, 'w').close()  # the model answers, with nobody reading
    saved = sse.wait_for(lambda: replies()[before:], 20, 0.2)
    base.check(
        'and its answer is saved to the conversation with nobody watching',
        len(saved) == 1 and saved[0].endswith('README starts: seed'),
        f'{saved}',
    )
    took = sse.gone_within(cli, 10) if cli else None
    base.check('then its CLI is gone', took is not None, f'pid {cli}')
    again = sse.wait_for(
        lambda: chat(api, pid, 'STUB-PLAIN after the close').status == 200, 10, 0.1
    )
    base.check('and its slot is free for a new turn', bool(again), f'{again}')
    os.remove(release)

    # --- the person presses Stop: the CLI is ended and no reply is saved ----------------
    before = len(replies())
    slow = chat(api, pid, 'STUB-SLOW stopped', conversation_id=conversation)
    slow.until(lambda f: 'status' in f, 20)
    running = sse.wait_for(
        lambda: sse.stub_notes(stub_dir, lambda n: 'STUB-SLOW stopped' in n['prompt'])
    )
    cli = running[-1]['pid'] if running else 0
    s, said = api.call('POST', f'/chat/stop/?project_id={pid}', {'conversation_id': conversation})
    took = sse.gone_within(cli, 10) if cli else None
    # Bounded: the stub answers only when released, so a Stop that stopped nothing would
    # otherwise hold this read, and the gate, for the stub's ten minutes.
    ended = slow.until(lambda f: 'done' in f, 15)
    slow.close()
    base.check(
        'Stop ends the CLI, and the stream with no done frame',
        s == 200 and (said or {}).get('stopped') is True and took is not None and ended is None,
        f'{s} {said} pid {cli} {ended}',
    )  # fmt: skip
    base.check('and no reply is saved', len(replies()) == before, f'{replies()[before:]}')

    # --- two at once, the third is refused above the stream ----------------------------
    first, second = chat(api, pid, 'STUB-SLOW two'), chat(api, pid, 'STUB-SLOW three')
    for held in (first, second):
        held.until(lambda f: 'status' in f, 20)
    base.check(
        'two turns at once are both taken',
        (first.status, second.status) == (200, 200),
        f'{first.status} {second.status} {second.detail}',
    )
    third = chat(api, pid, 'STUB-PLAIN the third')
    base.check(
        'two turns running: the third gets the busy sentence as a real status',
        third.status == 429 and BUSY in str(third.detail),
        f'{third.status} {third.detail}',
    )
    pids = [n['pid'] for n in sse.stub_notes(stub_dir, lambda n: 'STUB-SLOW t' in n['prompt'])]
    first.close()
    time.sleep(1)
    still = chat(api, pid, 'STUB-PLAIN while one was left')
    base.check(
        'a turn the person stopped watching still holds its place until it ends',
        still.status == 429 and BUSY in str(still.detail),
        f'{still.status} {still.detail}',
    )
    open(release, 'w').close()
    watched = second.rest()
    base.check(
        'the turn still being watched ends with its done frame',
        bool(watched) and 'done' in watched[-1],
        f'{sse.shape(watched)}',
    )
    left = [p for p in pids if sse.gone_within(p, 10) is None]
    seen = [(n['pid'], n['prompt'][:24]) for n in sse.stub_notes(stub_dir)]
    base.check(
        'both CLIs are gone once their turns end',
        len(pids) == 2 and not left,
        f'{pids} left={left} {seen}',
    )
    os.remove(release)
    after = sse.wait_for(lambda: chat(api, pid, 'STUB-PLAIN after the two').rest()[-1:], 10, 0.5)
    base.check('and the next turn runs', bool(after) and 'done' in after[0], f'{after}')

    # --- the vendor refuses the token --------------------------------------------------
    refused = chat(api, pid, 'STUB-AUTHFAIL').rest()
    base.check(
        'a refused token -> its chat named, then one error frame, in words, without the token',
        len(refused) == 2 and sse.names_its_chat(refused)
        and 'sign-in expired' in refused[1].get('error', '')
        and token not in json.dumps(refused),
        f'{refused}',
    )  # fmt: skip
    s, status = api.call('GET', f'/projects/{pid}/credentials/')
    base.check(
        'GET credentials/ now says the token was not accepted',
        s == 200 and 'did not accept this subscription token' in status['last_validation_error'],
        f'{s} {status}',
    )
    chat(api, pid, 'STUB-PLAIN again').rest()
    s, status = api.call('GET', f'/projects/{pid}/credentials/')
    base.check(
        'and a turn that answers clears it',
        s == 200 and status['last_validation_error'] == '' and status['subscription_available'],
        f'{s} {status}',
    )

    # --- ticket extraction, tool-free --------------------------------------------------
    s, ticket = api.call(
        'POST',
        f'/chat/extract-ticket/?project_id={pid}',
        {'conversation_id': done['conversation_id']},
    )
    base.check(
        'extract-ticket/ runs on the subscription',
        s == 200 and ticket.get('what_to_do') == TICKET['what_to_do'],
        f'{s} {ticket}',
    )
    (bare,) = sse.stub_notes(stub_dir, lambda n: 'extract the ticket' in n['prompt'])[-1:] or [{}]
    base.check(
        'with no tools at all',
        (bare.get('offered') or {}).get('orch_chat_tools') == []
        and 'orch_sources' not in (bare.get('offered') or {'orch_sources': 1}),
        f'{bare.get("offered")}',
    )  # fmt: skip

    # --- an API-key project still takes the vendor path; same frames --------------------
    server = http.server.ThreadingHTTPServer(('127.0.0.1', vendor_port), FakeAnthropic)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        s, keyed = api.call(
            'POST',
            '/projects/',
            {'name': 'e2e-keyed', 'execution_mode': 'local', 'repo_path': repo,
             'harness_id': 'claude', 'model_access': 'api_key', 'rulebook_enabled': False},
        )  # fmt: skip
        api.call(
            'PUT',
            f'/projects/{keyed["id"]}/credentials/',
            {'anthropic_key': 'sk-ant-api03-e2e-FAKE'},
        )
        before = len(sse.stub_notes(stub_dir))
        vendor = chat(api, keyed['id'], 'STUB-PLAIN what is in the README?').rest()
    finally:
        server.shutdown()
        server.server_close()
    paid = {c['key'] for c in FakeAnthropic.seen if c['path'].startswith('/v1/messages')}
    base.check(
        "an API-key project's turn goes to the vendor with ITS key, and starts no CLI",
        bool(vendor) and 'done' in vendor[-1] and paid == {'sk-ant-api03-e2e-FAKE'}
        and len(sse.stub_notes(stub_dir)) == before,
        f'{sse.shape(vendor)} {paid}',
    )  # fmt: skip
    same = sse.shape(vendor) == sse.shape(frames) and sorted(vendor[-1]) == sorted(done)
    base.check('the two paths send the same frames, field for field', same)
    print(f'        vendor path      : {sse.shape(vendor)}')
    print(f'        subscription path: {sse.shape(frames)}')
    print(f'        done frame fields: {sorted(vendor[-1])}')
    print(f'        (subscription)   : {sorted(done)}')
    return keyed['id']
