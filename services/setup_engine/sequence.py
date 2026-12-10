"""The thread in the order things happened: a round's words before the steps its tools made.

The CLI hands Varic a model message only after the tool calls in it have RUN, so the step a
sentence introduces ("Let me build the app first:") reached the thread before the sentence.
Every tool call is announced by the harness's hook before it runs (`tool`); its message names
the same tool_use ids when it arrives (`round`). What a call emits in between is held, and let
go right after the words that belong in front of it.
"""

from __future__ import annotations

import threading

#: What a running tool call emits about itself.
_HELD = frozenset({'step_started', 'step_finished', 'step_refused'})
#: Liveness only: never in the thread, so it neither waits nor lets anything go.
_PASS = frozenset({'thinking'})


class Sequence:
    def __init__(self, emit):
        self._emit = emit
        self._lock = threading.RLock()
        self._open: set = set()
        self._seen: set = set()
        self._held: list = []

    def tool(self, tool_use_id: str) -> None:
        """A tool call is about to run."""
        with self._lock:
            if tool_use_id and tool_use_id not in self._seen:
                self._open.add(tool_use_id)

    def round(self, tool_ids, words=()) -> None:
        """The message carrying `tool_ids` arrived: its `words` go out, then what those calls
        emitted meanwhile."""
        with self._lock:
            for ev in words:
                self._emit(ev)
            ids = set(tool_ids or ())
            self._seen |= ids - self._open
            self._open -= ids
            if not self._open:
                self._flush()

    def emit(self, ev: dict) -> None:
        with self._lock:
            if ev.get('event') in _PASS:
                self._emit(ev)
            elif self._open and ev.get('event') in _HELD:
                self._held.append(ev)
            else:
                self._flush()
                self._emit(ev)

    def aside(self, ev: dict) -> None:
        """Out now, in no round and letting nothing go: words not about any step (`quick_reply`)."""
        with self._lock:
            self._emit(ev)

    def flush(self) -> None:
        """The turn is over: nothing more is coming for a call still marked open."""
        with self._lock:
            self._open.clear()
            self._flush()

    def _flush(self) -> None:
        held, self._held = self._held, []
        for ev in held:
            self._emit(ev)
