"""One turn: spawn the harness (in the sandbox when it can), hand it the message, and turn its
events into steps until it finishes, is stopped or goes quiet. Where steps and turns are kept is
the caller's — a `sink`:

    step(kind, name, payload)   a step, secrets scrubbed
    live(text)                  the message being written so far; '' once it is a step
    started(harness, proc)      the running process (Pi takes steering on it)
    cancelled() -> bool         the person pressed Stop
    waiting() -> bool           an approval is waiting on the person (not silence)
"""

import os
import queue
import time
from pathlib import Path

from llm_core.runtime.scrub import sanitize_error

from . import (
    app_env,
    browser,
    events,
    git_identity,
    harnesses,
    internals,
    memory,
    proxy,
    sandbox,
    varic_tools,
)
from . import gate as gates
from .proc import Proc
from .trace import NULL

TURN_TIMEOUT = 15 * 60
# A turn one of these did may end with no answer on purpose.
SPEAKS = ('slack_post', 'slack_react', 'teams_post', 'teams_react')


def parts(given, usage) -> dict:
    """What filled the context at the turn's last call, in tokens. The text Varic gave is
    counted at 4 characters a token; this turn's work is what the context grew by since its
    first call; the rest is the CLI's own prompt and tools (and, resumed, the chat so far)."""
    rules, head, notes = given['instructions'].partition(memory.HEAD)
    named = {'instructions': len(rules.strip()) // 4, 'memory': len(head + notes) // 4,
             'message': len(given['message']) // 4}  # fmt: skip
    work = usage['context'] - usage.get('first', usage['context'])
    rest = max(0, usage['context'] - sum(named.values()) - work)
    return {**named, 'turn': work, 'rest': rest, 'resumed': given['resumed']}


def run(agent, prompt, login, harness, home, sink, *, resume=None, gate=None, name='',
        timeout=TURN_TIMEOUT, required=False, boxed=lambda: None, tools=None, trace=NULL):  # fmt: skip
    """-> (status, final text, error, usage). `usage` also names the `model` that ran, as the
    harness reports it (else the one asked for). `prompt` is what the harness is handed first;
    `gate` is the approvals token its tool calls ask (None: ungated). `required`: a turn with
    the sandbox on fails rather than run on the host (sandbox.open_box); `boxed()` is told
    when it got a sandbox. `tools`: (handler(tool, input) -> text, groups) for Varic's own tools (varic_tools.py).
    `trace`: a guarded trace.TurnTrace, told of each model call and tool call, and the end."""
    secrets = [*login.secrets, *([gate] if gate else []), *app_env.secrets(agent.get('app_env'))]
    status, final, error, usage, text, given = 'done', '', None, {}, '', None
    asked = spoke = False
    model = agent.get('model') or ''
    deadline = time.monotonic() + timeout
    proc = box = web = tap = None
    try:
        real = not harness.argv
        note = lambda m: sink.step('status', 'sandbox', {'message': m})  # noqa: E731
        wanted = real and agent.get('sandbox', True)
        box = (
            sandbox.open_box(login, agent.get('network', True), note, required) if wanted else None
        )
        if real and not box:
            harnesses.host_command(login.harness, agent, sandbox.ON_BOX)
        if not box:
            prompt = prompt.replace(f'{sandbox.HOME}/files/', f'{Path(home, "files")}{os.sep}')
        if not box and agent.get('memory'):
            agent = {
                **agent,
                'instructions': (agent.get('instructions') or '').replace(
                    memory.MEM, agent['memory']
                ),
            }
        if box:
            secrets = [*secrets, box.token]
        if agent.get('git_token'):
            secrets = [*secrets, agent['git_token']]
        if gate in gates.GATES:
            gates.GATES[gate].secrets += secrets
            if not box:
                gates.GATES[gate].folder = agent['workdir']
                reads = [str(Path(home, 'files')), agent.get('memory')]
                gates.GATES[gate].reads = [r for r in reads if r]
                gates.GATES[gate].near = agent.get('mount')
        if info := agent.get('browser'):
            if box and gate and info['state'] == 'ready' and browser.ready(box.rt):
                box.tag = browser.image_tag()
                web = browser.TurnBrowser(box, home, agent['workdir'])
                fallback, groups = tools or (None, ())
                tools = (
                    lambda name, given: web.call(name, given, fallback),
                    [*groups, browser.NAME],
                )
            else:
                message = info['message']
                if info['state'] == 'ready':
                    message = (
                        'Browser unavailable in this turn’s sandbox. Check the sandbox '
                        'or turn the browser off and on to reinstall it.'
                    )
                sink.step('status', 'browser', {'message': message})
                prompt = f'(Browser unavailable for this turn. {message})\n{prompt}'
        if gate:
            where = (sandbox.RELAY_HOST, sandbox.RELAY_PORT) if box else ('127.0.0.1', None)
            harness.gate = proxy.url(gate, *where) + '/__gate'
            if tools:
                varic_tools.HANDLERS[gate] = tools[0]
                harness.tools_url, harness.tool_groups = (
                    proxy.url(gate, *where) + '/__tools',
                    tools[1],
                )
        if box:
            boxed()
            harness.argv, harness.box = [login.harness], box.url
        dials, tallied = login, login.provider in proxy.TALLIED  # pi states no price: answers do
        if box:
            dials, tap = box.login, box.token if tallied else None
        elif tallied:
            tap, dials = sandbox.tapped(login)
            secrets = [*secrets, tap]
        args, env = harness.spawn_args(agent, dials, home, resume)
        if gate in gates.GATES:
            gates.GATES[gate].walls = internals.walls(agent, home, env, bool(box))
        if not box and agent.get('memory'):
            memory.link(agent['memory'], home)
        if not box and agent.get('mount'):  # in a worktree: the bare tools its hooks call
            tools_bin = os.path.join(agent['mount'], 'node_modules', '.bin')
            env = {**env, 'PATH': os.pathsep.join([tools_bin, env.get('PATH', '')])}
        if not box:
            env = {**env, **git_identity.env(agent['workdir'], env)}
            env = {**env, **app_env.under(agent.get('app_env'), env)}
        if box:
            args, env = box.wrap(args, {**env, **box.login.env}, agent, home, f'varic-agent-{name}')
            sink.step('status', 'sandbox', {'message': f'Running in a {box.rt.name} sandbox.'})
        proc = Proc(args, env, cwd=agent['workdir'])
        sink.started(harness, proc)
        first = harness.first_input(prompt)
        given = {'instructions': agent.get('instructions') or '',
                 'message': first.get('message', '') if isinstance(first, dict) else first,
                 'resumed': bool(resume), 'harness': login.harness}  # fmt: skip
        sink.step('context', 'given', given)
        if isinstance(first, dict):
            proc.send(first)  # Pi: an RPC command; stdin stays open for steer/abort
        else:
            proc.process.stdin.write(first.encode())
            proc.close_stdin()
        call_started_ns = time.time_ns()
        while True:
            if sink.cancelled():
                status = 'cancelled'
                break
            if time.monotonic() > deadline:
                raise TimeoutError(f'{login.harness} went quiet for {timeout // 60:.0f} minutes.')
            try:
                e = proc.events.get(timeout=0.2)
            except queue.Empty:
                if sink.waiting():
                    deadline = time.monotonic() + timeout
                continue
            if e is None:
                said = events.scrub(proc.last_error(), secrets)[:300]
                raise RuntimeError(
                    f'{login.harness} exited before the turn finished'
                    + (f': {said}' if said else '.')
                )
            deadline = time.monotonic() + timeout
            model = harness.model(e) or model
            if seen := harness.context(e):
                usage.setdefault('first', seen.get('first', seen.get('context')))
                usage.update(seen)
            if used := harness.usage(e):
                for k, v in used.items():
                    usage[k] = usage.get(k, 0) + (v or 0)
                now = time.time_ns()
                trace.chat(model or None, used, call_started_ns, now)
                call_started_ns = now
            piece = harness.delta(e)
            if piece:
                text += piece
                sink.live(events.scrub(text, secrets))
            for kind, step, payload in harness.steps(e):
                sink.step(kind, step, events.scrub(payload, secrets))
                if kind == 'model_text':
                    final, status, error, text = payload['text'], 'done', None, ''
                    sink.live('')
                elif kind == 'tool_call':
                    final = ''
                    trace.tool_started(payload.get('id'), step)
                elif kind == 'tool_result':
                    spoke = spoke or (step.endswith(SPEAKS) and not payload.get('error'))
                    trace.tool_ended(payload.get('id'), bool(payload.get('error')))
                    if not harness.usage_per_turn:
                        call_started_ns = time.time_ns()
                elif kind == 'error':
                    status, error = 'failed', payload['message']
            if harness.done(e):
                silent = status == 'done' and not final and not asked and not spoke
                ask = harness.ask_again if silent else None
                if not ask:
                    break
                asked = True  # a small model can end on its thinking: ask once, in the same run
                sink.step(
                    'status',
                    'no answer',
                    {'message': 'It ended without an answer, so it was asked again.'},
                )
                proc.send(ask)
    except Exception as exc:
        status, error = 'failed', sanitize_error(exc)
        sink.step('error', 'runner', {'message': events.scrub(error, secrets)})
    finally:
        varic_tools.HANDLERS.pop(gate, None)
        try:
            try:
                if web:  # before the harness: closing it stops the container under the browser
                    web.close()
            finally:
                if proc:
                    proc.close(harness.abort if status != 'done' else None)
        finally:
            billed = proxy.tally(tap) if tap else None
            if box:
                box.close()
            elif tap:
                proxy.revoke(tap)
    if tap:
        usage['cost'] = billed
        if billed is not None:
            usage['cost_source'] = 'vendor'
    if model:
        usage['model'] = model
    if given and usage.get('context'):
        usage['parts'] = parts(given, usage)
    error = error and events.scrub(error, secrets)
    trace.end(status, model or None, usage, error)
    return status, events.scrub(final, secrets), error, usage
