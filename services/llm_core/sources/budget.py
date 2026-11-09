"""The per-step ceilings, and the record of what the step actually called.

Split out of `runtime.py` at the 500-line ceiling; `runtime` re-exports every name, so
`from .runtime import Budget` and `sources.caps(...)` are unchanged. It imports nothing of
its own — the budget knows about calls and clocks, never about sessions or servers.
"""

import time

CALL_CAP_KEY = 'sources_call_cap'
MINUTE_CAP_KEY = 'sources_minute_cap'
CALL_TIMEOUT_KEY = 'sources_call_timeout'

#: 60 is generous on purpose — the point of giving a model four sources is that it
#: correlates across them, and a correlation costs several calls per source. It is a
#: ceiling against a loop, not a budget.
DEFAULT_CALL_CAP = 60
DEFAULT_MINUTE_CAP = 10
DEFAULT_CALL_TIMEOUT = 30


def _positive_int(raw, fallback):
    """A node override, or the default. A garbage value falls back rather than raising:
    the cfg blob is schemaless and a typo in a cap must not fail a run — but it must not
    read as "no cap" either. A float ('2.5') is garbage too and falls back — legacy
    parity with the retired connector's `caps` (PR-5, 2026-09-12), accepted (bughunter #16)."""
    try:
        got = int(str(raw).strip())
    except (TypeError, ValueError):
        return fallback
    return got if got > 0 else fallback


def caps(config):
    """`(call_cap, seconds_cap, call_timeout)` for this node."""
    cfg = config or {}
    return (
        _positive_int(cfg.get(CALL_CAP_KEY), DEFAULT_CALL_CAP),
        _positive_int(cfg.get(MINUTE_CAP_KEY), DEFAULT_MINUTE_CAP) * 60,
        _positive_int(cfg.get(CALL_TIMEOUT_KEY), DEFAULT_CALL_TIMEOUT),
    )


class Budget:
    """The two step-wide ceilings and the record of what was actually called.

    THE RECORD IS THE FEATURE: nobody ticks a tool on this step, so the only way a human
    learns that a vendor added a write tool to a server they attached in September is the
    run naming every tool the step called.
    """

    def __init__(self, call_cap, seconds_cap, now=time.monotonic):
        self.call_cap = call_cap
        self.seconds_cap = seconds_cap
        self._now = now
        self.started = now()
        self.calls = 0
        self.called = []  # [[server, tool, seconds]] in call order, duplicates kept
        self.busy = 0.0  # seconds spent INSIDE source calls — what `report()` names

    def record(self, server, tool):
        """Book one call and return its ROW INDEX, so the duration `spent` measures lands on
        the call it belongs to and not on whichever row happened to be last."""
        self.calls += 1
        self.called.append([server, tool, 0.0])
        return len(self.called) - 1

    def spent(self, seconds, index=None):
        self.busy += seconds
        if index is not None:
            self.called[index][2] = seconds

    def elapsed(self):
        return self._now() - self.started

    def ceiling(self):
        """`(which, sentence)` — the ceiling that fired, or `('', '')`."""
        if self.calls >= self.call_cap:
            return 'calls', f'reached its {self.call_cap}-call source budget'
        if self.elapsed() >= self.seconds_cap:
            return 'minutes', f'ran out of time after {self.seconds_cap // 60} minutes'
        return '', ''

    def exceeded(self):
        return self.ceiling()[1]

    def report(self):
        """`{'calls', 'seconds', 'tools'}`; `tools` deduped for reading, `calls` the truth.

        `seconds` is BUSY time — the sum of the source calls' own durations — not the
        wall-clock the minute ceiling watches: a report that said 9 s for a step whose
        one source call took 0.2 s was charging the model's thinking to the source."""
        tools, seen = [], set()
        for server, tool, _seconds in self.called:
            key = f'{server} · {tool}'
            if key not in seen:
                seen.add(key)
                tools.append(key)
        return {'calls': self.calls, 'seconds': round(self.busy, 1), 'tools': tools}

    def log(self):
        """`[{'source', 'tool', 'ms'}]`, one row per call, nothing deduped — the per-call
        reading of the SAME record `report()` summarises, which the reader's account renders
        as "logs · search · 2 calls · 0.4 s". Counting the calls a second time somewhere else
        is how two numbers about one turn start disagreeing."""
        return [
            {'source': server, 'tool': tool, 'ms': int(round(seconds * 1000))}
            for server, tool, seconds in self.called
        ]
