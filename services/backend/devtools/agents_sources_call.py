"""One source call of an agent's turn (R777): `source_tools`, `source_call`, `source_change`, or
`query_database` (a database it may query: chat's own read-only tool, no dial, same guard and slot).
Admitted by the guard (`agents_sources_guard`), then a dial of ONLY the named source, answered by
chat's own catalog (`llm_core.sources.catalog`) with the agent's policy on the runtime, then
settled by the guard with what it answered.

Hosted, one source call runs at once on the server: a call holds a sync server worker while it
dials, and prod runs three. The desktop serves one person, so it has no such cap; the guard's
per-turn limits apply on both. Admission reads every turn's `source_busy_at` under one
advisory lock (`SOURCE_CALL_LOCK_KEY`; SQLite's writers are serialised already); settling locks
only its own turn's row. A worker killed mid-call leaves `source_busy_at` set: it stops counting
after `STALE`, the most a call can take.

The tools a source listed are kept in the turn's guard state, so a refusal (a held tool, a change
through `source_call`, a tool it does not have) answers without a dial. The source's sign-in is
renewed inside the slot, so the renewal counts as the call. The runtime is closed before the
answer goes back; nothing is retried: a source that limits requests is answered with when to try
again.
"""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from agents_core.rules import cut
from core.dblock import xact_lock
from integrations import hosted
from integrations.database import chat_tool as chat_db
from llm_core import sources as sources_mod
from llm_core.sources import catalog
from llm_core.sources.runtime import read_only

from . import agents_sources, chat_sources, local_box
from .agents_sources_guard import Answer, Call, admit, settle, tools_of, with_tools
from .models import AgentTurn

STALE = timedelta(seconds=120)
SOURCE_CALL_LOCK_KEY = 7_000_001
CAP = 20_000

SERVER_BUSY = 'Another source call is running on this server; try again in a moment.'
ON_READ_ONLY = (
    '{source} is Read only for you: {what}. A person can set it to Read and write on your page.'
)
NOT_READ_ONLY = 'only the tools it marks read-only run, and {tool} is not one'
NO_CHANGE = 'you cannot change anything there'
USE_CHANGE = '{tool} may change things in {source}: use source_change; it asks the person first.'
HELD = 'Held back, because {source} is Read only for you and they may change things: {names}.'
UNMARKED = ('{source} does not say which of its tools only read, so none run on Read only. A '
            'person can set it to Read and write on your page; then each call asks first.')  # fmt: skip
WITHHELD = 'it may change things and this source is Read only for you'
CHANGES = 'changes things — use source_change, asks first'


NO_DATABASES = 'You have no databases to query: a person ticks them on your page.'


def run(turn, name, args) -> str:
    agent = turn.agent
    rows = agents_sources.source_rows(agent.project, agent.workspace, agents_sources.actor_of(turn))
    if name == chat_db.NAME:
        return _query(turn, agents_sources.databases(agent, rows), args)
    found = _named(agent, rows, str(args.get('source') or ''))
    write = agents_sources.writes(agent, found)
    if name == 'source_change' and not write:
        raise ValueError(ON_READ_ONLY.format(source=found['name'], what=NO_CHANGE))
    tool = '' if name == 'source_tools' else str(args.get('tool') or '')
    call = Call(found['name'], tool, (args.get('args') or {}) if tool else {})
    known = tools_of(turn.source_guard, call.source, write)
    if tool and known is not None and (refused := _refusal(name, call, known)):
        raise ValueError(refused)
    _admit(turn, call, int(found['id']))
    try:
        answer, tools = _dial(agent, rows, found, name, call, write)
    except BaseException:
        AgentTurn.objects.filter(pk=turn.pk).update(source_busy_at=None)
        raise
    note = _settle(turn, call, answer, write, tools)
    text = (
        f'{tool or call.source} answered with an error: {answer.text}'
        if answer.failed
        else answer.text
    )
    text = cut(text, CAP)
    return f'{text}\n\n{note}' if note else text


def _query(turn, dbs, args) -> str:
    """One read-only query: the guard admits it by (database, its SQL) and settles it with what
    the database answered, as a source call."""
    if not dbs:
        raise ValueError(NO_DATABASES)
    call = Call(
        str(args.get('connection') or ''), chat_db.NAME, {'sql': str(args.get('sql') or '')}
    )
    row = chat_db.match(dbs, call.source.strip())
    _admit(turn, call, None if row is None else int(row['id']))
    queried = chat_db.Databases(dbs, private_ok=local_box.on_this_computer())
    try:
        text, _ = queried.run(args)
    except BaseException:
        AgentTurn.objects.filter(pk=turn.pk).update(source_busy_at=None)
        raise
    failed = bool(queried.calls and queried.calls[-1]['reason']) or not queried.calls
    note = _settle(turn, call, Answer(text, failed), False, None)
    return f'{text}\n\n{note}' if note else text


def _named(agent, rows, name) -> dict:
    sources, unreached = agents_sources.listed(agent, rows)
    found = next((s for s in sources if s['name'] == name), None)
    if found is not None:
        return found
    gone = next((u for u in unreached if u['name'] == name), None)
    if gone:
        raise ValueError(f'{name} can’t be asked: {gone["reason"]}. Tell the person.')
    if not sources and not unreached:
        raise ValueError(agents_sources.NONE)
    have = ', '.join(s['name'] for s in sources) or 'none'
    raise ValueError(
        f'{name or "(no source named)"} is not one of your sources. These are: {have}.'
    )


def _refusal(name, call, tools) -> str:
    """Why this call may not run, from the tools its source listed; '' when it may."""
    kind = (
        tools.get(call.tool) or next((t for t in tools.values() if t[0] == call.tool), None) or ['']
    )[-1]
    if not kind:
        return catalog.not_a_tool(
            call.tool, call.source, [t for t, k in tools.items() if k[1] != 'held']
        )
    if kind == 'held':
        what = NOT_READ_ONLY.format(tool=call.tool)
        return ON_READ_ONLY.format(source=call.source, what=what)
    if kind == 'change' and name == 'source_call':
        return USE_CHANGE.format(tool=call.tool, source=call.source)
    return ''


def _dial(agent, rows, found, name, call, write) -> tuple[Answer | str, dict | None]:
    """`(the answer, or a refusal of ours, the tools it listed)`."""
    source = _renewed(agent, rows, found)
    held = []

    def withhold(spec):
        if write or read_only(spec):
            return None
        held.append(spec)
        return WITHHELD

    runtime = sources_mod.build(
        [source], sources_mod.caps({}), lambda event: None, read_only=True, withhold=withhold, limits=True,
        asked=name == 'source_change', mark=(lambda spec: None if read_only(spec) else CHANGES) if write else None,
    )  # fmt: skip
    try:
        if not runtime.names():
            gone = next(iter(runtime.unreached()), {})
            reason = gone.get('reason') or 'did not answer'
            return Answer(reason, True, bool(gone.get('limited')), gone.get('retry_after')), None
        tools = {
            catalog.bare(s): [s['name'], 'change' if s.get('mark') else 'read']
            for s in runtime.tools()
        }
        tools |= {catalog.bare(s): [s['name'], 'held'] for s in held}
        if name == 'source_tools':
            text, failed = catalog.run(runtime, name, {'source': call.source})
            return Answer(_with_held(text, call.source, held, bool(runtime.tools())), failed), tools
        if refused := _refusal(name, call, tools):
            return refused, tools
        if write and name == 'source_call' and hosted.writes(source, call.args):
            # A server that marks a tool read-only although its arguments can write (MongoDB's
            # aggregate with $out): that call is a change, so it goes through source_change.
            return USE_CHANGE.format(tool=call.tool, source=call.source), tools
        text, failed = catalog.run(
            runtime, 'source_call', {'source': call.source, 'tool': call.tool, 'args': call.args}
        )
        limit = runtime.limited(call.source)
        return Answer(text, failed, limit is not None, limit and limit.retry_after), tools
    finally:
        runtime.close()


def _renewed(agent, rows, source) -> dict:
    """The one source, its sign-in renewed if due; no other row is renewed."""
    sources, unreached = chat_sources.resolve(
        agent.project, {source['id']}, agent.workspace, rows=rows
    )
    if not sources:
        why = next(iter(unreached), {}).get('reason') or 'it is not reachable'
        raise ValueError(f'{source["name"]} can’t be asked: {why}.')
    return sources[0]


def _with_held(text, source, held, offered) -> str:
    if not held:
        return text
    names = ', '.join(catalog.bare(s) for s in held)
    return f'{text}\n{HELD.format(source=source, names=names) if offered else UNMARKED.format(source=source)}'


# ── the slot ──────────────────────────────────────────────────────────────────


def _admit(turn, call, used) -> None:
    """Takes the slot, or raises the guard's refusal. Either way the connection it would dial
    (`used`, its id) is stamped on the turn first: who may see what the turn returns."""
    now = timezone.now()
    with transaction.atomic():
        xact_lock(SOURCE_CALL_LOCK_KEY)
        # The row lock too: web calls (agents_web._count) write the same column under it alone.
        row = AgentTurn.objects.select_for_update().only('source_guard', 'used_sources').get(pk=turn.pk)  # fmt: skip
        state, refused = admit(row.source_guard, call, now)
        busy = AgentTurn.objects.filter(source_busy_at__gte=now - STALE)
        if not refused and not local_box.on_this_computer() and busy.exists():
            refused = SERVER_BUSY
        stamped = list(row.used_sources or [])
        if used is not None and used not in stamped:
            stamped.append(used)
        taken = {} if refused else {'source_busy_at': now, 'source_guard': state}
        AgentTurn.objects.filter(pk=turn.pk).update(used_sources=stamped, **taken)
    if refused:
        raise ValueError(refused)


def _settle(turn, call, answer, write, tools) -> str:
    """Settles the call and frees the slot in one write; returns the note, or raises a refusal."""
    with transaction.atomic():
        row = AgentTurn.objects.select_for_update().only('source_guard').get(pk=turn.pk)
        state = (
            with_tools(row.source_guard, call.source, write, tools) if tools else row.source_guard
        )
        if isinstance(answer, str):
            state, note, refused = state, '', answer
        else:
            state, note, refused = settle(state, call, answer, timezone.now())
        AgentTurn.objects.filter(pk=turn.pk).update(source_guard=state, source_busy_at=None)
    if refused:
        raise ValueError(refused)
    return note
