"""A chat turn that outlives whoever is watching it, for a project on this computer.

`respond` hands the turn's frame generator to a thread of its own, which runs it to its
END -- the model loop and the rows written after it -- whether or not anything is still
reading. The response is a relay over a queue: closing it stops the watching and nothing
else. A closed connection is not an instruction.

The generator stays the ONE writer of the assistant's row on both planes; only the thread
that drives it differs. So this module knows nothing about a turn but whose it is.

WHO GETS IT: a turn that runs on this computer (`here`) -- a project that
`local_box.runs_here`, or the workspace AI Chat (no project) on the desktop -- when the
request holds no transaction.

  * Hosted is as it was, on purpose. Its Stop aborts the request and the turn ends with it,
    its worker is killed at 300 seconds whatever a thread inside it is doing, and finishing
    the turn would spend a customer's key after they pressed stop.
  * Inside a transaction the turn runs with its request: a second connection cannot see
    rows the request has not committed (the rule `core.background` keeps). Nothing the app
    serves is in one; a `django.test.TestCase` always is.

STOP IS AN INSTRUCTION, and the only one (`POST chat/stop/`, `stop` here). A turn is in
`_turns` under its conversation -- and in `_keys` under the key its sender minted for it --
from the moment its request has passed the route's checks (`arrive`) until its generator
has ended; for a stopped one, with its CLI gone. A stopped turn:

  * asks the model nothing more. One stopped before its thread starts is told so by the
    `heed` its frames begin with, and runs nothing. After that `heed` is called before
    each round and raises `Stopped` out of the generator; the thread also closes the
    generator at the first frame it is handed after the stop. A round already at the
    vendor is not cut short -- it ends, and the turn ends before the next. A subscription
    turn does not wait: `Slot.interrupt` wakes it, and leaving it ends its CLI and gives
    the slot back.
  * writes no reply. `heed` is called one last time immediately before the row is
    written. THE RULE FOR A LATE STOP: one that lands after that look is too late -- the
    reply is saved whole, `stop` still answers true, and the person finds it on reload.
    Nothing is ever half-written or deleted to honour a stop.
  * ends its stream with no `done` frame. The person's message stays stored, marked
    `stopped` by the turn (`api/chat_stream.py`), so a reopened chat still says so.

A STOP THAT FINDS NO TURN stops nothing, now or later, when it names a CONVERSATION: the
reply had ended, and the next send into that conversation is a new turn that must run. When
it names a turn by its KEY it is remembered for `MARK_S` seconds, because the stop can
overtake the send it belongs to; only a send carrying that same key is stopped by it, on
arrival, and a key is minted once per send. `stop` answers true only for a turn it found.

ONE TURN A CONVERSATION: `arrive` and `refuse_second` turn away a send into a conversation
that has one, arriving, running or winding down, before anything is written. `arrive`
looks and registers under one lock, so two sends in the same instant cannot both pass.

The app quitting ends the thread with it, the turn unsaved.
"""

import contextlib
import functools
import json
import logging
import queue
import threading
import time

from django.db import connection, connections
from django.http import StreamingHttpResponse
from ninja.errors import HttpError

from . import local_box

log = logging.getLogger('varic.chat_detach')

#: How long the stream of a detached turn may be quiet. The app gives up on a local
#: project's stream after 210 silent seconds, and a buffered model round says nothing.
KEEPALIVE_S = 15.0
#: Said when the turn broke outside its model loop. The row may already be written by then
#: (the files and the plan card are stored after it), so this never says it was not.
UNFINISHED = 'The reply ended unexpectedly. It may still be saved: reload the chat to check.'

STILL_FINISHING = 'The previous reply in this chat is still finishing. Try again in a moment.'
COMPRESSING = 'This chat is being compressed. Try again in a moment.'
#: How long a stop that named a turn nobody has seen yet waits for it to arrive.
MARK_S = 60.0

_END = object()
#: conversation id -> its turn, and (user id, project id, turn key) -> the same turn.
_turns: dict = {}
#: Conversations Compress now holds (`claim`), and how many turns that run with their
#: request are streaming in each (`respond`): neither is in `_turns`.
_claims: set = set()
_running: dict = {}
_keys: dict = {}
#: (user id, project id, turn key) -> when a stop that came before its turn stops waiting.
_marks: dict = {}
_lock = threading.Lock()
_here = threading.local()


def here(project) -> bool:
    """Whether this turn runs on this computer: its project does, or it has none and this
    backend is the desktop's. A hosted workspace chat keeps stop-by-abort."""
    return local_box.runs_here(project) if project is not None else local_box.on_this_computer()


class Stopped(BaseException):
    """Leaves a stopped turn's generator. Not an `Exception`: the turn's own handler would
    answer one with an error frame, and a stop is not a failure."""


class Turn:
    def __init__(self, conversation: str, key=None):
        self.conversation, self.key = conversation, key
        self.stopped = threading.Event()
        self.slot = None

    def stop(self) -> None:
        self.stopped.set()
        if self.slot is not None:
            self.slot.interrupt()


def busy(conversation_id) -> bool:
    """Whether a reply in this conversation is still being written here."""
    with _lock:
        return str(conversation_id) in _turns or str(conversation_id) in _running


@contextlib.contextmanager
def claim(conversation_id):
    """Hold the conversation while Compress now rewrites its summary: refused while a reply
    is being written in it or it is being compressed already; a send meanwhile is refused
    (`arrive`). In this process only, like every turn it is weighed against."""
    conversation = str(conversation_id)
    with _lock:
        if conversation in _claims:
            raise HttpError(409, COMPRESSING)
        if conversation in _turns or conversation in _running:
            raise HttpError(409, STILL_FINISHING)
        _claims.add(conversation)
    try:
        yield
    finally:
        with _lock:
            _claims.discard(conversation)


def _streaming(frames, conversation):
    """A turn that runs with its request, counted in `_running` while its frames flow."""
    with _lock:
        _running[conversation] = _running.get(conversation, 0) + 1
    try:
        yield from frames
    finally:
        with _lock:
            left = _running.pop(conversation) - 1
            if left:
                _running[conversation] = left


def arrive(user, project, conversation_id, turn_key='') -> None:
    """A send that passed the route's checks, before it writes anything: refused when the
    conversation has a turn already, and from here one itself -- `stop` can name it though
    its thread is not started. The route is wrapped in `arrives`, which lets go of a turn
    that never gets one. Only for a turn that will have one (the module docstring)."""
    conversation = str(conversation_id)
    detaches = here(project) and not connection.in_atomic_block
    key = (user.id, getattr(project, 'id', None), turn_key) if turn_key else None
    turn = Turn(conversation, key)
    with _lock:
        if conversation in _turns:
            raise HttpError(409, STILL_FINISHING)
        if conversation in _claims:
            raise HttpError(409, COMPRESSING)
        if not detaches:
            return
        _turns[conversation] = turn
        if key:
            _keys[key] = turn
            if _marks.pop(key, 0) > time.monotonic():
                turn.stopped.set()
    _here.arriving = turn


def arrives(route):
    """Wraps the route that calls `arrive`: a request that ends before its turn has a
    thread of its own -- a refusal, a failure -- gives the conversation back."""

    @functools.wraps(route)
    def wrapped(*args, **kwargs):
        _here.arriving = None
        try:
            return route(*args, **kwargs)
        finally:
            if _here.arriving is not None:
                _forget(_here.arriving)
                _here.arriving = None

    return wrapped


def stop(conversation_id=None, key=None) -> bool:
    """Stop the turn of this conversation, or the one its sender gave this key. False when
    there is none: it already ended, it has not arrived (a key is then remembered for
    it), or it runs with its request and ends when that does."""
    now = time.monotonic()
    with _lock:
        turn = _turns.get(str(conversation_id)) if conversation_id else None
        if turn is None and key:
            turn = _keys.get(key)
        if turn is None and key:
            for old in [k for k, until in _marks.items() if until <= now]:
                del _marks[old]
            _marks[key] = now + MARK_S
    if turn is None:
        return False
    turn.stop()
    return True


def heed() -> None:
    """Called by a turn where it can still end with nothing written: raises `Stopped` on
    the thread of a turn that was told to stop, and does nothing anywhere else."""
    turn = getattr(_here, 'turn', None)
    if turn is not None and turn.stopped.is_set():
        raise Stopped


def stop_signal():
    """The Stop of the turn on this thread (a `threading.Event`), or None off a turn — what a
    streamed model call listens to so Stop hangs up mid-answer."""
    turn = getattr(_here, 'turn', None)
    return turn.stopped if turn is not None else None


def _forget(turn: Turn) -> None:
    with _lock:
        if _turns.get(turn.conversation) is turn:
            del _turns[turn.conversation]
        if turn.key and _keys.get(turn.key) is turn:
            del _keys[turn.key]


def _frame(body: dict) -> str:
    return f'data: {json.dumps(body)}\n\n'


class Held:
    """A response body that gives its slot back when the server is done with it, whether
    or not the body was ever read (`close()` on a generator that never started runs none
    of its `finally`). For a turn that runs with its request."""

    def __init__(self, body, slot):
        self._body, self._slot = body, slot

    def __iter__(self):
        return self

    def __next__(self):
        return next(self._body)

    def close(self) -> None:
        try:
            self._body.close()
        finally:
            self._slot.release()


def outlive(frames, turn: Turn, slot=None):
    """Run `frames` to its end on a thread of its own, started NOW, and return the relay a
    response reads: the same frames, a keepalive when they are quiet, and done only when
    the turn's rows are written, the conversation is free for the next, its `slot` is back
    and its connection is closed. A relay that is closed, or never read, changes nothing
    about the turn; `stop` does. `frames` begins with `heed`, so a turn stopped before now
    runs nothing -- but sees its stop, which it may keep.

    Its first frame names the turn's conversation: a new chat stopped before its `done`
    would otherwise leave the app holding no id for the chat it was in."""
    turn.slot = slot
    out: queue.Queue = queue.Queue()
    out.put(_frame({'conversation_id': turn.conversation}))
    watched = threading.Event()
    watched.set()

    def pump():
        _here.turn = turn
        try:
            for frame in frames:
                if turn.stopped.is_set():
                    frames.close()
                    break
                if watched.is_set():
                    out.put(frame)
        except Stopped:
            pass
        except Exception:  # noqa: BLE001 -- nobody is left to fail but the stream
            log.exception(
                'a chat turn broke outside its model loop; its reply may or may not be saved'
            )
            out.put(_frame({'error': UNFINISHED}))
        finally:
            # The conversation is free the moment its turn has ended: the app sends the
            # next message on the `done` frame, long before a polite CLI has left.
            _forget(turn)
            # In this order: whoever sees the stream end may count on all three.
            if slot is not None:
                slot.release()
            connections.close_all()
            out.put(_END)

    threading.Thread(target=pump, daemon=True, name='varic-chat-turn').start()

    def relay():
        try:
            while True:
                try:
                    frame = out.get(timeout=KEEPALIVE_S)
                except queue.Empty:
                    yield _frame({'keepalive': True})
                    continue
                if frame is _END:
                    return
                yield frame
        finally:
            watched.clear()

    return relay()


def _named(frames, conversation: str):
    yield _frame({'conversation_id': conversation})
    yield from frames


def respond(frames, *, project, conversation: str, slot=None) -> StreamingHttpResponse:
    """The streamed response for a turn's `frames`, its first frame naming `conversation`
    (as `outlive`'s does) so the app lists a new chat before its answer. `slot` is the
    subscription turn's, if it holds one: given back when the turn ends, however the
    response does."""
    turn = getattr(_here, 'arriving', None)
    if turn is not None:
        try:
            body = outlive(frames, turn, slot)
        except BaseException:
            # The thread never started, so nothing else will give the slot back.
            if slot is not None:
                slot.release()
            raise
        _here.arriving = None  # its thread lets go of the conversation now, not `arrives`
    else:
        if here(project):
            log.info(
                'chat turn for project %s runs with its request, which holds a transaction: '
                'it will not outlive the response',
                getattr(project, 'id', None),
            )
        frames = _streaming(_named(frames, conversation), str(conversation))
        body = Held(frames, slot) if slot else frames
    response = StreamingHttpResponse(body, content_type='text/event-stream')
    response['X-Accel-Buffering'] = 'no'
    response['Cache-Control'] = 'no-cache'
    return response
