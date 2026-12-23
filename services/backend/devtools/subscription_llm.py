"""Model calls on the project's Claude subscription, for a project on this computer.

A subscription is not API access: it only works through the Claude CLI. The worker
(`services/host_agent`) drives that CLI for the units it runs; this module drives it for the
calls the backend makes itself -- a chat turn (`run_rounds`) and a tool-free completion (`complete`).

THE ONLY BACKEND IMPORTER OF `llm_core.harnesses`, and only inside the functions that run
a turn: the hosted image has no `claude_agent_sdk`, hosted never has a project that
`local_box.runs_here`, and `devtools/tests/test_subscription_llm_wall.py` holds both.

WHAT THE CLI IS GIVEN, because a chat turn must not be able to read or run anything the
backend's own tools would not:

  * **No tools of its own.** `tools=[]` registers none of the harness's file tools (their
    bodies read a folder directly); the harness passes `--tools ""` and a default-deny
    PreToolUse gate, so Read, Bash and anything the CLI grows are refused.
  * **The backend's reader tools, and nothing else.** `ReaderTools` mounts this turn's
    tool list as proxies whose body is `api._execute_tool` -- the function the vendor path
    calls -- so a read goes through `box_code` to the in-process box agent and its jail.
  * **An empty folder.** Its cwd is a new temp directory, never the project's.
  * **An empty home.** HOME and CLAUDE_CONFIG_DIR are a second temp directory, so no
    CLAUDE.md, settings, hooks, plugins, skills or MCP servers of the person's are loaded
    (`llm_core...auth.SubscriptionToken`). The token arrives in the environment only.

ONE CLI PER TURN, ended with it: when the turn finishes, fails or is stopped. The window
going away ends nothing -- a chat turn runs on to its answer (`chat_detach`), holding its
place among the `LIMIT` this process runs at once; the next is refused above the stream.
The server's own exit ends any that are left (`config/gunicorn_desktop.py`).
"""

from __future__ import annotations

import json
import logging
import queue
import shutil
import tempfile
import threading

from django.db import connections
from django.http import JsonResponse
from django.utils import timezone
from ninja.errors import HttpError

from llm_core import budget
from llm_core.providers.sse import STOPPED, StreamStopped, stop_event

from . import api, chat_detach, local_box
from .credresolve import subscription_token_for
from .subscription_tools import ReaderTools

log = logging.getLogger('varic.subscription_llm')

#: CLI turns this process runs at once. Each is a Node process of a few hundred MB.
LIMIT = 2
KEEPALIVE_S = 15.0

BUSY = (
    'Two requests are already running on your Claude subscription on this computer. Wait '
    'for one to finish, then send this again.'
)
NOT_CONNECTED = (
    'Claude is not connected for this project yet. Connect your Claude subscription in '
    'Settings → AI providers, then send this again.'
)
NO_CLI = (
    'The Claude CLI was not found on this computer, so nothing can run on your Claude '
    'subscription. Reinstall Varic and try again.'
)
ATTACHMENT = (
    'Images and files that are not text cannot be read on a Claude subscription on this '
    'computer yet. Paste the text, or add an Anthropic API key in Settings → AI providers.'
)
FAILED = 'Claude stopped before it answered. Send the message again.'
#: How often a `complete` that can be stopped looks for its Stop.
WAKE_S = 0.25

_slots = threading.BoundedSemaphore(LIMIT)


def serves(project, model: str) -> bool:
    """Whether a call for `model` on this project is the subscription's to make: the
    project runs here, spends its subscription, and the model is one the Claude CLI runs."""
    from . import model_catalog_gen

    return (
        local_box.runs_here(project)
        and api._spends_subscription(project)
        and model_catalog_gen.dialect_for(model) == 'claude'
    )


def available(project, model: str) -> bool:
    """`serves`, and a token is stored to make it with."""
    return serves(project, model) and bool(subscription_token_for(project))


class Slot:
    """One of the `LIMIT` turns. Released once, whoever gets there first -- and only when
    the turn's CLI has gone, so the count is of processes and not of open responses."""

    #: How long a release waits for a CLI that was asked to leave (the SDK gives it five
    #: seconds after its input closes, then ends it).
    LEAVE_S = 8

    def __init__(self):
        self._held = threading.Lock()
        self.worker = None
        #: Wakes the turn that waits on its CLI, so the one driving it can leave it now
        #: (`chat_detach.Turn.stop`). Nothing to wake until a turn is running.
        self.interrupt = lambda: None
        #: Held across a turn's one retry (`chat_context.retrying`): the failed attempt's
        #: CLI is gone, but the turn is not over and must not lose its place.
        self.keep = False

    def release(self) -> None:
        if not self.keep and self._held.acquire(blocking=False):
            if self.worker is not None:
                self.worker.join(self.LEAVE_S)
            _slots.release()


_lent = threading.local()


class lending:
    """While a turn holding `slot` makes a call of its own (summarising its history), that
    call runs in the turn's slot instead of asking for a second one. None lends nothing."""

    def __init__(self, slot):
        self.slot = slot

    def __enter__(self):
        _lent.slot = self.slot

    def __exit__(self, *exc):
        _lent.slot = None


def reserve(wait_s: float = 0) -> Slot:
    """Take a slot or refuse, BEFORE a stream opens: a refusal is a real HTTP status.
    `wait_s` is how long a caller with no person watching (a workflow step) waits for one."""
    if not (_slots.acquire(timeout=wait_s) if wait_s else _slots.acquire(blocking=False)):
        raise HttpError(429, BUSY)
    return Slot()


def elect(project, model: str):
    """The credential for a call that is the subscription's to make, None for one that is
    not (a vendor's model, an API-key project, anything hosted) -- or the refusal that says
    why the subscription cannot make it now: nothing connected, no CLI, or both turns
    taken (asked here; `reserve` is what holds one). Never falls back to an API key the
    project did not choose to spend."""
    if not serves(project, model):
        return None
    token = credential(project)
    if not _slots.acquire(blocking=False):
        raise HttpError(429, BUSY)
    _slots.release()
    return token


def kept(conversation, refusal: HttpError) -> JsonResponse:
    """`refusal`, now that the turn's message is stored: its sentence is kept beside the
    message as the turn's failure, so the chat reads the same after a reload as it did
    when it was refused. The model is never told it (`_build_messages_list` skips the role).
    The response names the conversation, which a first turn has just made, so Retry posts
    there instead of starting a second chat."""
    from .models import DevToolsMessage

    DevToolsMessage.objects.create(conversation=conversation, role='error', content=str(refusal))
    # A JsonResponse, not the HttpError: the chat route streams, so it has no response map to
    # declare a refusal body with an extra field on.
    return JsonResponse(
        {'detail': str(refusal), 'conversation_id': str(conversation.id)},
        status=refusal.status_code,
    )


def refuse_unsayable(messages_list) -> None:
    """Before the stream: an attachment the CLI would never be shown is refused by name,
    not answered about."""
    from llm_core.prompts import transcript

    if transcript.unsayable(messages_list):
        raise HttpError(400, ATTACHMENT)


def credential(project, workspace=None):
    """What a turn hands the CLI, or the sentence that says why it cannot start. With no
    project, the workspace's subscription (a workspace chat on this computer)."""
    from llm_core.harnesses.claude.auth import SubscriptionToken

    token = subscription_token_for(project, workspace=workspace)
    if not token:
        raise HttpError(400, NOT_CONNECTED)
    cli = shutil.which('claude')
    if cli is None:
        raise HttpError(400, NO_CLI)
    return SubscriptionToken(token, cli_path=cli)


def _refusal(exc: Exception, secret: str) -> str:
    """What the person is told about a turn that failed. An authored refusal is its own
    sentence; anything else is the fixed one -- the exception's text can carry an argv or an
    environment, and is in the server log, scrubbed of the token, not on the wire."""
    from llm_core.runtime.scrub import AuthoredRefusal, sanitize_authored

    if isinstance(exc, api.ChatTurnCeiling):
        return str(exc)
    if isinstance(exc, AuthoredRefusal):
        return sanitize_authored(str(exc)).replace(secret, '[token]')
    return FAILED


class Refused(Exception):
    """A subscription turn that did not answer. Its text is safe to show and to store."""


def _failed(exc: Exception, secret: str) -> Refused:
    """The turn's failure as the person sees it, still saying whether it did not fit."""
    refused = Refused(_refusal(exc, secret))
    refused.overflow = budget.is_overflow(exc)
    return refused


def _vouch(project, exc, since, model) -> None:
    """What the turn proved about the token: it answered, or the vendor refused the
    credential. The stamps `GET credentials/` reads (`api._vouch_from_run`)."""
    from llm_core.harnesses.claude.auth import AuthExpired

    from .api.core_token_run import RUN_AUTH_REFUSED

    if project is None:  # a workspace chat: the stamps are a project's
        return
    if exc is None:
        api._vouch_from_run(project, ok=True, since=since, model=model)
    elif isinstance(exc, AuthExpired):
        api._vouch_from_run(
            project,
            ok=False,
            since=since,
            model=model,
            error_kind='infra',
            error_message=RUN_AUTH_REFUSED[0],
        )


def _run(project, token, model, prompt, *, system, sources, effort, emit, state, on_delta=None):
    """The worker thread: one session, one message, then the CLI is gone. Puts
    ('done', TurnResult) or ('failed', exception) on `emit` last."""
    from llm_core.harnesses.claude.auth import SubscriptionToken
    from llm_core.harnesses.claude.session import ClaudeSession

    since = timezone.now()
    session, answered, cwd, home = None, False, '', ''
    try:
        cwd = tempfile.mkdtemp(prefix='varic-chat-cwd-')
        home = tempfile.mkdtemp(prefix='varic-chat-home-')
        session = ClaudeSession(
            system=system,
            model=model,
            # No harness tool is registered (`tools=[]`); this only sizes the turn so the
            # proxies' own cap (`ReaderTools.call_cap`) is reachable.
            tool_call_cap=api._TOOL_CALL_CAP,
            cap_message='Tool not permitted.',
            project_root=cwd,
            oauth_token=SubscriptionToken(str(token), config_dir=home, cli_path=token.cli_path),
            tools=[],
            sources=sources,
            on_delta=on_delta,
            effort=effort or None,
            turn_ceiling_s=api._chat_turn_ceiling_s(),
        )
        state['session'] = session
        session.connect()
        if state['gone'].is_set():
            return
        result = session.say(prompt)
        answered = True
        try:
            _vouch(project, None, since, model)
        finally:
            emit(('done', result))  # the answer is the person's whatever the stamp did
    except Exception as exc:  # noqa: BLE001 -- every failure becomes one frame
        if state['gone'].is_set():
            return
        if isinstance(exc, TimeoutError):
            exc = api.ChatTurnCeiling(api._chat_turn_ceiling_s(), getattr(sources, 'calls', 0))
        log.warning('subscription turn failed: %s', type(exc).__name__)
        try:
            _vouch(project, exc, since, model)
        finally:
            emit(('failed', _failed(exc, str(token))))
    finally:
        if session is not None:
            if not answered:
                session.end_cli()  # a turn that failed or was left: no reason to be polite
            session.close()
        shutil.rmtree(cwd, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)
        connections.close_all()


def _turn(project, token, model, prompt, *, system, sources, effort, frames, slot, on_delta=None):
    """Run one turn on a worker thread and yield what `frames` puts on the queue, with a
    keepalive when quiet; returns the TurnResult. Leaving this generator before the answer
    -- a failure, a stop, the server stopping -- ends the CLI."""
    events: queue.Queue = queue.Queue()
    state = {'gone': threading.Event(), 'session': None}
    frames.put = events.put
    worker = threading.Thread(
        target=_run,
        args=(project, token, model, prompt),
        kwargs={
            'system': system,
            'sources': sources,
            'effort': effort,
            'emit': events.put,
            'state': state,
            'on_delta': on_delta,
        },
        daemon=True,
        name='varic-subscription-turn',
    )
    slot.interrupt = lambda: events.put(f'data: {json.dumps({"keepalive": True})}\n\n')
    # A stop from here on wakes the wait below; one that landed before is seen now, with
    # nothing sent to the CLI.
    chat_detach.heed()
    slot.worker = worker
    worker.start()
    answered = False
    try:
        while True:
            try:
                item = events.get(timeout=KEEPALIVE_S)
            except queue.Empty:
                yield f'data: {json.dumps({"keepalive": True})}\n\n'
                continue
            if isinstance(item, str):
                yield item
                continue
            kind, value = item
            if kind == 'failed':
                raise value
            answered = True
            return value
    finally:
        if not answered:
            # Left early -- a failure, the server stopping: end the CLI now and give the
            # turn back. A turn that answered is closed politely by its own thread.
            state['gone'].set()
            if state['session'] is not None:
                state['session'].end_cli()
            slot.release()


class _Frames:
    put = staticmethod(lambda _item: None)


def run_rounds(
    token,
    model,
    messages_list,
    *,
    project,
    system,
    reader,
    tools=None,
    runtime=None,
    database=None,
    outputs=None,
    effort='',
    slot,
    measured=None,
    web=None,
):
    """`chat_vendor_rounds.run_rounds` on the subscription: yields a status frame per tool
    call and a delta frame per ROUND of the tool loop, as the CLI says it, and returns
    `(final_text, tokens_input, tokens_output)`. Raises `Refused` with a sentence for the
    caller's error frame.

    One delta per round, the second and later led by a blank line: the wire the app reads
    for a project on this computer (`ChatTab/trace.ts::weaveNarration`), and joined they are
    the text returned. The CLI hands over a whole message at a time, so a round arrives
    whole -- when it is said, not when the turn ends."""
    from llm_core.prompts import transcript

    frames = _Frames()

    def execute(name, args):
        kw = {'runtime': runtime, 'database': database, 'outputs': outputs, 'web': web}
        return api._execute_tool(name, args, reader=reader, **kw)

    def on_call(name, args):
        if measured is not None:  # a tool ran: this turn is past its first round
            measured['rounds'] = measured.get('rounds', 0) + 1
        frames.put(f'data: {json.dumps({"status": api._tool_status_text(name, args)})}\n\n')

    said = []

    def on_delta(text):
        frames.put(f'data: {json.dumps({"delta": ("\n\n" if said else "") + text})}\n\n')
        said.append(text)

    sources = ReaderTools(
        api.CHAT_TOOL_DEFINITIONS if tools is None else tools, execute, on_call, api._TOOL_CALL_CAP
    )
    result = yield from _turn(
        project,
        token,
        model,
        transcript.flatten(messages_list),
        system=system,
        sources=sources,
        effort=effort,
        frames=frames,
        slot=slot,
        on_delta=on_delta,
    )
    return result.text or '', result.tokens_input, result.tokens_output


def drain(turn, stop=None):
    """Run a `run_rounds`/`_turn` generator to its end for a caller with no stream. Leaves
    it, which ends its CLI, at the first frame after `stop` (a `threading.Event`) is set."""
    try:
        while True:
            next(turn)
            if stop is not None and stop.is_set():
                turn.close()
                raise StreamStopped('anthropic', STOPPED)
    except StopIteration as done:
        return done.value


def _wake_on(stop, slot, over):
    """Until `over`: once `stop` is set, keep waking the turn in `slot` so `drain` sees it."""
    while not over.wait(WAKE_S):
        if stop.is_set():
            slot.interrupt()


def complete(
    project,
    model,
    prompt: str,
    *,
    system: str = '',
    wait_s: float = 0,
    sources=None,
    workspace=None,
):
    """One answer with no stream: `(text, tokens_input, tokens_output)`. For the callers
    that used `messages.create`. `sources` is the proxies a workflow step's turn may call
    (`agentbuilder.model_access.StepTools`), None for a tool-free one. Refuses when both
    slots are taken, after waiting `wait_s` for one. The caller must hold no transaction: on SQLite it would stop every
    other write for as long as the wait and the CLI take. A Stop the caller set
    (`llm_core.vendor_tools.stop_on`) ends the CLI and raises `StreamStopped`."""
    token = credential(project, workspace)
    stop, over = stop_event(), threading.Event()
    lent = getattr(_lent, 'slot', None)
    slot = lent or reserve(wait_s)
    kept, slot.keep = slot.keep, slot.keep or lent is not None
    # A borrowed slot goes back to its turn as it was lent: this call's CLI gone, and the
    # turn's own worker and wake-up in place again.
    worker, interrupt = slot.worker, slot.interrupt
    if stop is not None:
        threading.Thread(target=_wake_on, args=(stop, slot, over), daemon=True).start()
    try:
        result = drain(
            _turn(
                project,
                token,
                model,
                prompt,
                system=system,
                sources=sources,
                effort='',
                frames=_Frames(),
                slot=slot,
            ),
            stop,
        )
        return result.text or '', result.tokens_input, result.tokens_output
    except Refused as exc:
        raise HttpError(502, str(exc)) from None
    finally:
        over.set()
        slot.keep = kept
        if lent is None:
            slot.release()
        else:
            if slot.worker is not None and slot.worker is not worker:
                slot.worker.join(Slot.LEAVE_S)
            slot.worker, slot.interrupt = worker, interrupt
