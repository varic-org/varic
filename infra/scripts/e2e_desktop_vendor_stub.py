#!/usr/bin/env python3
"""Stand-ins for the `codex` and `pi` CLIs, for the desktop e2e journeys. No model.

`claude` has its own stub (`e2e_desktop_claude_stub.py`). This one is the other two CLIs a
rulebook scan or a setup run starts, chosen by `E2E_STUB_AS` (the wrapper on PATH
sets it). Each prints the event records ITS runtime's parser reads: codex
`item.completed`/`turn.completed` (`llm_core/harnesses/codex/tests/fixtures`), pi 1.0.2
`message_end`. Started with `--mode rpc`, pi answers each `prompt` command on stdin and
ends when stdin closes or it is told to abort (`agents_core.harnesses.Pi`).

`pi` runs Gemini and a model on the user's own server. For the server it does what pi does:
reads the server, wire and key written for it (`$PI_CODING_AGENT_DIR/models.json`, the
key by env reference), dials that server on that wire, and answers with what the server said.
Gemini (Google's API in that file) answers like the other stubs, on the key it was given. The server is the
journey's fake (`credentials_core/checks/fake_servers_harness`).

What it plays, from its arguments:
    scan    the prompt asks for a <<<RULEBOOK>>> block -> prints one, touches nothing
    setup   the prompt asks for a setup-result block -> prints a runbook verified by a file
            the project already has, touches nothing
    work    anything else -> makes a real commit where it was started, then answers

Every start is written down to `$E2E_STUB_DIR/<cli>-<pid>.json`: argv, cwd, what it played,
the credential it found and where, and -- for pi -- what the server was asked and answered.
"""

import json
import os
import subprocess
import sys
import urllib.request

AS = os.environ.get('E2E_STUB_AS') or os.path.basename(sys.argv[0])
VERSION = {'codex': 'codex-cli 0.177.3', 'pi': '1.0.2'}
RULEBOOK = '- Keep tests beside the code.'
RUNBOOK = (
    '# How to run\n\nRead the README.\n\n```setup-result\n'
    '{"end_check": [{"kind": "file_exists", "path": "README.md"}]}\n```'
)
PI_PATH = {'openai-completions': '/chat/completions', 'anthropic-messages': '/v1/messages'}


def kind_of(text: str) -> str:
    if '<<<RULEBOOK>>>' in text:
        return 'scan'
    if 'setup-result' in text:
        return 'setup'
    return 'work'


def credential() -> dict:
    """The one credential this CLI was started with, as it would read it."""
    found = {}
    if AS == 'codex':
        home = os.environ.get('CODEX_HOME') or ''
        auth = os.path.join(home, 'auth.json')
        if os.path.exists(auth):
            with open(auth) as f:
                found['auth.json'] = json.load(f).get('OPENAI_API_KEY') or ''
    elif AS == 'pi':
        found['VARIC_ENDPOINT_KEY'] = os.environ.get('VARIC_ENDPOINT_KEY', '')
    for name in (
        'ANTHROPIC_API_KEY',
        'CLAUDE_CODE_OAUTH_TOKEN',
        'OPENAI_API_KEY',
        'GEMINI_API_KEY',
    ):
        if os.environ.get(name):
            found[name] = os.environ[name]
    return found


def commit():
    """A real commit, unique per start, where the CLI was started."""
    pid = os.getpid()
    with open(f'STUB_{AS.upper()}.txt', 'a') as f:
        f.write(f'hello from the {AS} stub (call {pid})\n')
    env = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
    for args in (['add', '-A'], ['commit', '-q', '-m', f'{AS} stub commit']):
        subprocess.run(['git', '-c', 'user.name=e2e-stub', '-c', 'user.email=e2e@test.com', *args],
                       env=env, capture_output=True)  # fmt: skip


def answer_for(kind: str) -> str:
    return {'scan': f'<<<RULEBOOK>>>\n{RULEBOOK}\n<<<END>>>', 'setup': RUNBOOK}.get(kind, 'stub')


def pi_dial(prompt: str, note: dict) -> str:
    """What pi does with one prompt: one request to the project's server on its wire. Gemini
    (Google's API, not a server the journey runs) -> nothing dialled."""
    models = os.path.join(os.environ.get('PI_CODING_AGENT_DIR') or '', 'models.json')
    if not os.path.exists(models):
        return ''
    with open(models) as f:
        provider = (json.load(f).get('providers') or {}).get('endpoint')
    if not provider or provider.get('api') not in PI_PATH:
        return ''
    key = os.environ.get(provider['apiKey'].lstrip('$'), '')
    model = provider['models'][0]['id']
    url = provider['baseUrl'].rstrip('/') + PI_PATH[provider['api']]
    if provider['api'] == 'anthropic-messages':
        body = {
            'model': model,
            'max_tokens': 512,
            'messages': [{'role': 'user', 'content': prompt}],
        }
        headers = {'x-api-key': key, 'anthropic-version': '2023-06-01'}
    else:
        body = {'model': model, 'messages': [{'role': 'user', 'content': prompt}]}
        headers = {'Authorization': f'Bearer {key}'}
    note['dialled'] = {'url': url, 'api': provider['api'], 'model': model}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method='POST',
                                 headers={'Content-Type': 'application/json', **headers})  # fmt: skip
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=30) as resp:
        reply = json.loads(resp.read())
    if 'choices' in reply:
        return reply['choices'][0]['message'].get('content') or ''
    return ''.join(
        b.get('text') or '' for b in reply.get('content') or [] if b.get('type') == 'text'
    )


def emit(text: str):
    if AS == 'codex':
        events = [
            {'type': 'thread.started', 'thread_id': f'stub-{os.getpid()}'},
            {'type': 'turn.started'},
            {'type': 'item.completed', 'item': {'id': 'item_0', 'type': 'agent_message', 'text': text}},
            {'type': 'turn.completed', 'usage': {'input_tokens': 120, 'cached_input_tokens': 0,
                                                  'output_tokens': 12}},
        ]  # fmt: skip
    else:
        message = {
            'role': 'assistant', 'content': [{'type': 'text', 'text': text}],
            'api': 'openai-completions', 'provider': 'endpoint', 'stopReason': 'stop',
            'usage': {'input': 120, 'output': 12, 'cacheRead': 0, 'cacheWrite': 0},
        }  # fmt: skip
        events = [
            {'type': 'session', 'version': 3, 'id': f'stub-{os.getpid()}', 'cwd': os.getcwd()},
            {'type': 'agent_start'},
            {'type': 'turn_start'},
            {'type': 'message_end', 'message': message},
            {'type': 'turn_end', 'message': message},
            {'type': 'agent_end', 'messages': [message]},
        ]
    for event in events:
        sys.stdout.write(json.dumps(event) + '\n')
    sys.stdout.flush()


def rpc(argv, out):
    """pi in RPC mode: one answer per `prompt` command, until stdin closes or an abort."""
    for line in sys.stdin:
        try:
            command = json.loads(line)
        except ValueError:
            continue
        if command.get('type') == 'abort':
            break
        if command.get('type') != 'prompt':
            continue
        prompt = command.get('message') or ''
        kind = kind_of(' '.join(argv) + ' ' + prompt)
        note = {'cli': AS, 'pid': os.getpid(), 'argv': argv, 'cwd': os.getcwd(), 'kind': kind,
                'credential': credential()}  # fmt: skip
        try:
            said = pi_dial(prompt, note)
            note['server_said'] = said[:400]
        finally:
            write_note(out, note)
        emit(said or answer_for(kind))
        sys.stdout.write(json.dumps({'type': 'agent_settled'}) + '\n')
        sys.stdout.flush()
    return 0


def write_note(out: str, note: dict) -> None:
    """The note lands whole and before the answer: the app may stop this process as soon as
    it has the answer, and the test reads the note right after."""
    if not out:
        return
    path = os.path.join(out, f'{AS}-{os.getpid()}.json')
    with open(path + '.tmp', 'w') as f:
        json.dump(note, f)
    os.replace(path + '.tmp', path)


def _stdin() -> str:
    """A prompt piped in, if any. A stdin left open with nothing on it is not waited on."""
    import select

    if sys.stdin is None or sys.stdin.isatty():
        return ''
    ready, _, _ = select.select([sys.stdin], [], [], 0.5)
    return sys.stdin.read() if ready else ''


def main(argv):
    if any(a in ('--version', '-v', 'version') for a in argv[:1]):
        print(VERSION.get(AS, 'stub'))
        return 0
    out = os.environ.get('E2E_STUB_DIR') or ''
    if AS == 'pi' and 'rpc' in argv:
        return rpc(argv, out)
    stdin = _stdin()
    text = ' '.join(argv) + ' ' + stdin
    kind = kind_of(text)
    note = {'cli': AS, 'pid': os.getpid(), 'argv': argv, 'cwd': os.getcwd(), 'kind': kind,
            'credential': credential()}  # fmt: skip
    answer = answer_for(kind)
    try:
        if AS == 'pi':
            prompt = argv[argv.index('--') + 1] if '--' in argv else text
            said = pi_dial(prompt, note)
            note['server_said'] = said[:400]
            answer = said or answer
        if kind == 'work':
            commit()
    finally:
        write_note(out, note)
    emit(answer)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
