"""Tracing a turn, as a seam: a `Tracer` opens a `TurnTrace` for each turn, and `turn.run` feeds
it from the events it already reads. `NULL` traces nothing; host_agent/otel.py is the
OpenTelemetry provider. `start` guards whatever it opens, so a tracer that raises never fails a
turn."""

import logging
from typing import Protocol

log = logging.getLogger('varic.trace')


class TurnTrace(Protocol):
    def chat(self, model: str | None, usage: dict, start_ns: int, end_ns: int) -> None: ...

    def tool_started(self, call_id: str, name: str) -> None: ...

    def tool_ended(self, call_id: str, error: bool) -> None: ...

    def end(self, status: str, model: str | None, usage: dict, error: str | None) -> None: ...


class Tracer(Protocol):
    def turn(
        self, *, agent_id, agent_name, session, turn_id, source, harness, provider, model
    ) -> TurnTrace: ...


class _Null:
    def turn(self, **ids):
        return self

    def chat(self, model, usage, start_ns, end_ns):
        pass

    def tool_started(self, call_id, name):
        pass

    def tool_ended(self, call_id, error):
        pass

    def end(self, status, model, usage, error):
        pass


NULL = _Null()


class _Guarded:
    def __init__(self, trace):
        self._trace = trace

    def _call(self, name, *args):
        try:
            getattr(self._trace, name)(*args)
        except Exception:
            log.exception('turn trace: %s failed', name)

    def chat(self, model, usage, start_ns, end_ns):
        self._call('chat', model, usage, start_ns, end_ns)

    def tool_started(self, call_id, name):
        self._call('tool_started', call_id, name)

    def tool_ended(self, call_id, error):
        self._call('tool_ended', call_id, error)

    def end(self, status, model, usage, error):
        self._call('end', status, model, usage, error)


def start(tracer: Tracer, **ids) -> TurnTrace:
    """`tracer.turn(**ids)`, guarded: NULL if opening fails, and nothing it does later raises."""
    if tracer is NULL:
        return NULL
    try:
        return _Guarded(tracer.turn(**ids))
    except Exception:
        log.exception('turn trace: could not start')
        return NULL
