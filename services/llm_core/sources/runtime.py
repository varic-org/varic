"""The sources runtime a LOOP is handed — the seam's definition (OWNED_MCP_CLIENT §2, §4).

`SourcesRuntime` holds the servers a step dialled, offers their tools namespaced, routes a
call back to the right server, and owns the HONESTY machinery both invariants demand:

  - three ceilings — `sources_call_cap` (60), `sources_minute_cap` (10 min) and a per-call
    `sources_call_timeout` (30 s) — counted when WE make the call, so the cap really stops
    the 61st, and each reported EXACTLY ONCE (`sources_capped`) when it withdraws the tools;
  - a server that fails three calls in a row or refuses the connection mid-step is dropped
    ALONE with its reason (`sources_unreachable`) and joins `unreached()`; the rest answer;
  - every call is a `tool` row naming its source, and `report()` names every tool called.

ONE door, `call()`, for every loop on every plane — the three synchronous loops through
`SyncSession`, and the local Claude proxies through `to_thread(sources.call, …)`, because
the session lives on the step's own loop thread and cannot be awaited from the Agent
SDK's (D4, corrected on the first real Claude run). `call()` NEVER RAISES, from any
thread, at any point in the runtime's life: a drop after `close()` or a second drop of
one server is a no-op.

`Composite` wraps a plane's catalog runtime beside it so each loop's `runtime.call(...)`
line keeps its shape; routing is by MEMBERSHIP (`sources.has(name)`), never by inspecting
a name — nobody branches on a vendor, and nobody parses a tool name either. Every spec
`tools()` hands out carries its `source`, so a consumer that groups tools by server reads
that field; a wire name is never split to find out where a tool came from.

READ-ONLY (`read_only=True`, chat only — GENERAL_CHAT_SPLIT_PLAN D1(iii)) is the ONE
amendment to the whole-server invariant: a tool the SERVER ITSELF marks
`destructiveHint: true` is not offered, a call to it is refused before the session is
touched, the withdrawal is reported once, and `refused()` feeds `facts.brief` so the
person reading the answer sees what was withheld. The default is the workflow shape, and
it keeps the whole server byte for byte. An agent's source (R777) passes its own policy:
`withhold(spec)` is the reason a tool is not offered (or None), and `mark(spec)` a note the
catalog line carries.

A 429 (`SourceLimited`) is a server asking to slow down. An agent's runtime (`limits=True`)
answers it without dropping the server, and `limited(source)` says so with its Retry-After; chat
and workflows drop it like any other dead transport, as they always have.

The ceilings and the call record live in `budget.py` and are RE-EXPORTED here, so every
caller still reads them off this module. `MAX_TOOL_CALLS_PER_STEP` (12, byte-pinned in the
catalog) is a separate ceiling on a separate family and is passed in, never imported.
"""

import json
import threading
import time

from .budget import (  # noqa: F401 — re-exported: every caller reads them off `runtime`
    CALL_CAP_KEY,
    CALL_TIMEOUT_KEY,
    DEFAULT_CALL_CAP,
    DEFAULT_CALL_TIMEOUT,
    DEFAULT_MINUTE_CAP,
    MINUTE_CAP_KEY,
    Budget,
    caps,
)
from .mcp_sdk import SourceLimited, SourceTimeout
from .names import dedupe, namespaced

#: Timeouts in a row on one server before it is dropped as unreachable.
CONSECUTIVE_FAILURES = 3

#: The reason a read-only turn withholds a tool. The word "destructive" is the server's
#: own vocabulary and is carried into the event, the refusal and the brief unchanged.
WITHHELD = 'the server marks it destructive and this turn is read-only'


def source_line(source, instructions=''):
    """A source's ONE-LINE description, chosen the same way on both planes (D-M5).

    The server's own words win — the `instructions` it returned from `initialize`, first
    line — because the honest answer to "what is this source" comes from the source. A
    server that said nothing falls back to what the person named it in Integrations, with
    its preset when the row carries one. A preset with a `guide` — how its tools want to be
    called — has it appended either way (`integrations.mcp.guide_for`).
    """
    from integrations.mcp import guide_for

    line = next((x.strip() for x in (instructions or '').splitlines() if x.strip()), '')
    if not line:
        name = (source.get('name') or '').strip() or 'source'
        preset = str(source.get('preset') or source.get('integration') or '').strip()
        line = f'{name} ({preset})' if preset else name
    guide = guide_for(source.get('preset'))
    return f'{line} — {guide}' if guide else line


def _destructive(spec):
    """The server said so itself. Absence is not a claim either way — only `true` is."""
    return (spec.get('annotations') or {}).get('destructiveHint') is True


def read_only(spec):
    """The server says the tool only reads. Absence is not that claim — only `true` is."""
    return (spec.get('annotations') or {}).get('readOnlyHint') is True


def _chat_withholds(spec):
    return WITHHELD if _destructive(spec) else None


class Server:
    """One dialled source: its name, its session, and the tools it declared."""

    def __init__(self, name, session, tools, description='', vet=None, engine='', id=None):
        self.name = name
        self.id = id  # the connection row it was dialled from; None for a built-in one
        self.engine = engine  # a hosted server's database ('MongoDB'), else '' (`facts.brief`)
        self.vet = vet  # hosted only: (args, read_only) -> refusal | None, e.g. a writing pipeline
        self.description = description or name
        self.session = session
        self.raw = list(tools)
        self.tools = []  # canonical schemas under their wire names, set by the runtime
        self.lookup = {}  # wire name -> the server's own tool name
        self.failures = 0


class SourcesRuntime:
    def __init__(
        self,
        servers,
        budget,
        call_timeout,
        emit,
        unreached=(),
        on_close=None,
        read_only=False,
        withhold=None,
        mark=None,
        limits=False,
        asked=False,
    ):
        self._servers = list(servers)
        self._asked = asked
        self._budget = budget
        self._timeout = call_timeout
        self._emit = emit
        self._unreached = list(unreached)
        self._on_close = on_close
        self.read_only = bool(read_only)
        self._withheld = {}
        self._limited = {}
        self._limits = limits
        self._protocol = None
        self._capped = ''
        self._closed = False
        self._lock = threading.Lock()
        self._index = {}
        self.dialled = {}  # {connection id: None} of the servers called, first call first
        pairs = [(s, t) for s in self._servers for t in s.raw]
        names = dedupe([namespaced(s.name, t['name']) for s, t in pairs])
        for wire, (server, tool) in zip(names, pairs, strict=True):
            server.tools.append({**tool, 'name': wire, 'source': server.name})
            server.lookup[wire] = tool['name']
            self._index[wire] = server
        if self.read_only:
            self._withhold(withhold or _chat_withholds, mark)

    def _withhold(self, withhold, mark):
        """Take every tool the policy withholds out of the offer, ONCE, at the top of the
        turn: a withdrawal reported per `tools()` call would be reported as often as the loop
        asks what it may call."""
        for server in self._servers:
            keep = []
            for spec in server.tools:
                if reason := withhold(spec):
                    self._withheld[spec['name']] = reason
                    continue
                note = mark(spec) if mark else None
                keep.append({**spec, 'mark': note} if note else spec)
            server.tools = keep
        if self._withheld:
            reasons = sorted(set(self._withheld.values()))
            note = ('not offered: this turn is read-only and the server marks them destructive'
                    if reasons == [WITHHELD] else f'not offered: {"; ".join(reasons)}')  # fmt: skip
            self._emit({'kind': 'tools_withdrawn', 'tools': list(self._withheld), 'note': note})

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def tools(self):
        if self._closed or self.capped():
            return []
        return [t for s in self._servers for t in s.tools]

    def has(self, name):
        return name in self._index

    def names(self):
        """The servers still answering, in offer order — what the brief tells the model."""
        return [s.name for s in self._servers]

    def offered(self):
        """`[{'name', 'engine'}]`, one per server still answering — `facts.brief`'s input."""
        return [{'name': s.name, 'engine': getattr(s, 'engine', '')} for s in self._servers]

    def refused(self):
        """`[{'name', 'reason'}]` — what read-only withheld, for `facts.brief`. Empty on
        a workflow runtime, which is offered every server whole."""
        return [{'name': n, 'reason': r} for n, r in self._withheld.items()]

    def sources(self):
        """`[{'name', 'description'}]`, one row per server still answering — what the
        catalog's `sources()` renders."""
        return [{'name': s.name, 'description': s.description} for s in self._servers]

    def withdrawn(self, name):
        """'' while `name` may still be called; once a ceiling has fired, the sentence the
        model reads instead — and EVERY refused call is a `tool` row with
        `error: 'withdrawn'`, so a model that keeps trying past the cap is visible on the
        run rather than silently absorbed. The local Claude hook asks this before it
        lets a proxy run; `call()` asks it too, so both doors refuse alike."""
        reason = self.capped()
        if not reason:
            return ''
        server = self._index.get(name)
        self._emit(
            {
                'kind': 'tool',
                'tool': name,
                'source': server.name if server else '',
                'error': 'withdrawn',
                'note': f'this step {reason}',
            }
        )
        return f'Source tools are withdrawn: this step {reason}.'

    def withdraw(self, name, reason):
        """Take ONE tool out of the offer (a vendor refused its schema), leaving its
        server and the rest of its tools in place. Reported once, like a drop."""
        server = self._index.pop(name, None)
        if server is None:
            return
        server.tools = [t for t in server.tools if t['name'] != name]
        server.lookup.pop(name, None)
        self._emit({'kind': 'tools_withdrawn', 'tools': [name], 'note': f'{name} {reason}'})

    @property
    def call_cap(self):
        return self._budget.call_cap

    def unreached(self):
        return list(self._unreached)

    def add_unreached(self, rows):
        """Fold the RESOLVER's own drops into this list, at the FRONT.

        A connection turned off in Integrations, or one whose grant expired, never reaches
        `build` at all, so the runtime cannot learn about it — and a chat turn has to
        report both kinds in one place or the person reads "these answered" with no way to
        tell an absent source from one that was never offered. The workflow planes merge
        the two lists at the call site instead; chat hands them here so the brief the model
        reads and the account the person reads come off ONE list."""
        rows = list(rows or [])
        if rows:
            with self._lock:
                self._unreached[:0] = rows

    def note_protocol(self, name, reason, followed=True):
        """HOW this turn's model asked for a source, when that was not the native wire.

        It rides the runtime rather than the loop's return value because the account is read
        off this object (`facts.account`) and the brief was built from it — two carriers for
        one turn is two things that can disagree about it. Overwriting is the point: the
        loop notes the protocol when it picks it and notes it again, with the reason, if the
        model turns out not to follow it."""
        self._protocol = {'name': name, 'reason': reason, 'followed': bool(followed)}

    def protocol(self):
        """The note above, or None — and None means the native wire, which is every turn
        that shipped before this existed."""
        return dict(self._protocol) if self._protocol else None

    def limited(self, source):
        """The `SourceLimited` a call to `source` last answered, or None."""
        return self._limited.get(source)

    def report(self):
        return self._budget.report()

    def call_log(self):
        """Every call this turn made, in order — `Budget.log`, for the reader's account."""
        return self._budget.log()

    def capped(self):
        """'' or the reason; emits `sources_capped` once, the moment a ceiling fires."""
        if self._capped or self._closed:
            return self._capped
        which, sentence = self._budget.ceiling()
        if not which:
            return ''
        self._capped = sentence
        event = {'kind': 'sources_capped', 'ceiling': which, 'note': sentence}
        if which == 'calls':
            event.update(calls=self._budget.calls, cap=self._budget.call_cap)
        else:
            event.update(seconds=int(self._budget.elapsed()), cap=self._budget.seconds_cap // 60)
        self._emit(event)
        return sentence

    # ── the door ──────────────────────────────────────────────────────────────

    def call(self, name, args):
        """`(text_for_the_model, is_error)`. Never raises."""
        server, tool, args, row, at = self._begin(name, args)
        if server is None:
            return row
        started = time.monotonic()
        try:
            outcome = server.session.call(tool, args, self._timeout)
        except Exception as exc:  # noqa: BLE001 — the session's verdict, or the bridge's
            outcome = exc
        self._budget.spent(time.monotonic() - started, at)
        return self._finish(server, name, row, outcome)

    def _begin(self, name, args):
        """`(server, tool, args, row, index)` — or `_refused(text)` when the call is turned
        away before it starts. Counting happens here, when WE make the call, and `index` is
        that call's row in the budget's log, so its duration lands on it."""
        server = self._index.get(name)
        if server is None:
            return _refused(f'{name} is not a tool this step has.')
        if name in self._withheld:
            # Refused HERE, not at the server: read-only is our promise, and a call we
            # forwarded and then explained away would already have run.
            return _refused(f'{name} was not offered — {self._withheld[name]}.')
        reason = self.withdrawn(name)
        if reason:
            return _refused(reason)
        args = args if isinstance(args, dict) else {}
        tool = server.lookup[name]
        why = server.vet and server.vet(args, self.read_only and not self._asked)
        if why:
            self._emit({'kind': 'tool', 'tool': name, 'source': server.name,
                        'error': f'refused — {why}'})  # fmt: skip
            return _refused(f'{name} was refused — {why}.')
        at = self._budget.record(server.name, tool)
        self.dialled[server.id] = None  # by row: what the answer read, whatever it is called later
        row = {'kind': 'tool', 'tool': name, 'source': server.name, 'args': _summary(args)}
        return server, tool, args, row, at

    def _finish(self, server, name, row, outcome):
        if isinstance(outcome, SourceTimeout):
            self._emit({**row, 'error': str(outcome)})
            server.failures += 1
            if server.failures >= CONSECUTIVE_FAILURES:
                self._drop(server, f'did not answer {CONSECUTIVE_FAILURES} calls in a row')
            return f'{name} {outcome}', True
        if self._limits and isinstance(outcome, SourceLimited):
            self._emit({**row, 'error': str(outcome)})
            self._limited[server.name] = outcome
            return f'{server.name} {outcome}', True
        if isinstance(outcome, BaseException):
            # SourceDown is the session's verdict; TimeoutError / RuntimeError are the
            # bridge's backstop and a closed bridge. All mean this server is gone.
            self._emit({**row, 'error': str(outcome)})
            self._drop(server, str(outcome))
            return f'{server.name} {outcome}', True
        text, is_error = outcome
        server.failures = 0
        self._emit({**row, 'chars': len(text), **({'error': 'tool error'} if is_error else {})})
        return text, is_error

    def _drop(self, server, reason):
        with self._lock:
            if self._closed or server not in self._servers:
                return  # already dropped by another thread, or the step is over
            self._servers.remove(server)
            for wire in server.lookup:
                self._index.pop(wire, None)
            self._unreached.append({'name': server.name, 'reason': reason})
        self._emit(
            {
                'kind': 'sources_unreachable',
                'names': [server.name],
                'note': f'{server.name} {reason}',
            }
        )
        server.session.close()

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            servers, self._servers, self._index = self._servers, [], {}
        for server in servers:
            server.session.close()
        if self._on_close:
            self._on_close()


def wire_spec(spec):
    """A tool definition as a VENDOR sees it: `name`, `description`, `input_schema`, and
    nothing else. `source` and `annotations` are OURS — Anthropic answers 400 for an
    unknown key in a tool definition, so what a loop puts on the wire is projected here
    rather than trusted to stay clean."""
    return {k: spec[k] for k in ('name', 'description', 'input_schema')}


def _refused(text):
    """A `_begin` that never reached a server: the sentence the model reads, no row, no
    budget index."""
    return None, None, None, (text, True), None


def _summary(args):
    text = json.dumps(args, sort_keys=True)
    return text if len(text) <= 80 else text[:77] + '...'


class Composite:
    """The catalog runtime and the sources runtime, behind one `schemas()` / `call()`.

    `step_calls` is the catalog tally the loops used to keep as a local `calls`; it counts
    every call routed to the catalog family, refused names and refused-past-the-cap calls
    included — parity with today's `calls += 1` in each loop, accepted (bughunter #14).
    The catalog cap withdraws the catalog tools (not `tool_choice: none`), so a capped
    reader can still ask its sources — and it is a CAP: a catalog call the model names
    after the withdrawal is refused here with a `tool` row saying `withdrawn`, the same
    shape a refused source call gets, and never reaches the catalog body. `exhausted` is
    both families withdrawn — where the loop sends its "answer now" nudge.
    """

    def __init__(self, catalog, sources, emit, catalog_cap=None, cap_message=''):
        self.catalog = catalog
        self.sources = sources
        self._emit = emit
        self._catalog_cap = catalog_cap
        #: What the MODEL reads for a refused catalog call: the plane's own sentence when it
        #: has one (the local twin's `_STEP_CAP_MESSAGE` is a verbatim contract its tests
        #: pin), else the generic one. The `tool` row and its note are the same everywhere.
        self._cap_message = cap_message
        self._catalog_capped = False
        self.step_calls = 0

    def schemas(self):
        out = []
        if self.catalog is not None and not self._catalog_withdrawn():
            out.extend(self.catalog.schemas())
        if self.sources is not None:
            out.extend(wire_spec(t) for t in self.sources.tools())
        return out

    def call(self, name, args):
        if self.sources is not None and self.sources.has(name):
            return self.sources.call(name, args)
        withdrawn = self._catalog_withdrawn()  # asked BEFORE this call is counted
        self.step_calls += 1
        if self.catalog is None:
            return f'{name} is not a tool this step has.', True
        if withdrawn:
            note = f'this step reached the {self._catalog_cap}-call tool budget'
            self._emit({'kind': 'tool', 'tool': name, 'error': 'withdrawn', 'note': note})
            return self._cap_message or f'Catalog tools are withdrawn: {note}.', True
        return self.catalog.call(name, args)

    @property
    def exhausted(self):
        catalog_gone = self.catalog is None or self._catalog_withdrawn()
        sources_gone = self.sources is None or not self.sources.tools()
        return catalog_gone and sources_gone

    def _catalog_withdrawn(self):
        if self.catalog is None or self._catalog_cap is None:
            return False
        if self.step_calls < self._catalog_cap:
            return False
        if not self._catalog_capped:
            self._catalog_capped = True
            self._emit(
                {
                    'kind': 'tools_capped',
                    'ran': self.step_calls,
                    'cap': self._catalog_cap,
                    # the cloud loop's sentence (agent_tools), so one log row renders both
                    'note': f'this step reached the {self._catalog_cap}-call tool budget '
                    'and was asked to answer with what it had',
                }
            )
        return True

    def withdraw(self, name, reason):
        """Route a vendor's per-tool refusal to whichever family owns the tool; the
        sources runtime reports its own, a catalog withdrawal is reported here. Every
        catalog runtime a loop wraps has `withdraw(name)` — a refusal silently dropped
        here would be re-sent every round (bughunter, PR-3 review)."""
        if self.sources is not None and self.sources.has(name):
            self.sources.withdraw(name, reason)
        elif self.catalog is not None:
            self.catalog.withdraw(name)
            self._emit({'kind': 'tools_withdrawn', 'tools': [name], 'note': f'{name} {reason}'})
