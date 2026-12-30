"""An agent's sources (R777): which of its project's connected sources it may ask (its workspace's,
with no project), and at what access a person set for each.

`Agent.sources` is `{ids, change}`: `ids` None is every source, those connected later too; a list
is only those. `change` holds the ids set to Read and write. Read only runs only the tools the
server marks read-only (`llm_core.sources.runtime.read_only`); every other tool is a change, held
back and named. Read and write offers the whole server, and a change goes through
`source_change`, which the gate asks the person about each time (its `ask_every`). Chat's
read-only rule is looser on purpose and unchanged.

A source is a connection with an address (or a server Varic runs, `is_source`), or a database. A database is always Read only: it is
asked through `query_database` (chat's own tool, `integrations.database.chat_tool`), whose query
runs in a transaction that is rolled back, so `change` never holds one. `source_rows` loads them
once (no other row's secret is decrypted), and resolving is chat's (`chat_sources.resolve`), so a source reads the same in both
places and a card row's problem is the resolver's own reason. Dialling one is
`agents_sources_call`.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from credentials_core.sources import (
    SOURCES_SELECTED,
    address,
    guard,
    is_source,
    resolve_sources,
    selected_ids,
)
from integrations.database import chat_tool as chat_db
from integrations.hosted import hosted_for
from llm_core.sources.facts import SPLIT

from . import chat_sources, local_box, outside_people
from .connection_scope import SYSTEM, usable, visible

UNKNOWN = 'These are not sources of this agent’s {place}: {ids}. Pick from its connected sources.'
SHAPE = 'Sources are {ids: null or a list of connection ids, change: a list of connection ids}.'
NONE = 'You have no sources: a person ticks them on your page.'
OFF = 'turned off in Integrations'
HONEST = 'When a source can’t be asked, say which one and why, in its reason’s words.'


#: Where a person asks from a chat app: a run from there is its sender's, never its builder's.
CHATS = frozenset({'slack', 'teams'})


def run_as(turn) -> tuple:
    """`(actor, asked)`: whose access a turn runs with, and whether a person asked for it. The
    member who sent it in the app; else, from a chat app, the member its sender is linked to
    (this message vouched for, the person vouched, and active here), or no person's (SYSTEM); else -- nobody asked: a schedule, a
    webhook or GitHub event naming someone or not -- its agent's builder while they are an
    active member here, or SYSTEM."""
    if turn.sent_by is not None:
        return turn.sent_by, True
    agent = turn.agent
    events = list(turn.events.order_by('-id').values_list('source', 'payload'))
    if any(source in CHATS for source, _ in events):
        said = next((p['invoker'] for _, p in events if p.get('invoker')), None)
        person = said and said.get('vouched') and outside_people.find(agent.workspace_id, said)
        linked = person.user_id if person and person.vouched else None
        return _active(agent, linked), True
    return _active(agent, agent.created_by_id), False


def actor_of(turn):
    return run_as(turn)[0]


def _active(agent, user_id):
    """The user, while an active member of the agent's workspace; else SYSTEM."""
    from .models import WorkspaceMembership

    found = WorkspaceMembership.objects.filter(
        workspace_id=agent.workspace_id, user_id=user_id, user__is_active=True,
        status=WorkspaceMembership.Status.ACTIVE,
    ).select_related('user').first() if user_id else None  # fmt: skip
    return found.user if found else SYSTEM


def source_rows(project, workspace, actor) -> list[dict]:
    """Its place's rows that `actor` may use."""
    return chat_sources.rows_of(project, workspace, consult_only=True, actor=actor)


def _place_rows(project, workspace) -> list[dict]:
    """Every source of its place, whoever may use it: what a saved setting may keep naming.
    Who may ask one is decided on each turn (`actor_of`), so no secret is read here."""
    found = visible(project, workspace).order_by('id')
    return [
        r
        for r in found.values('id', 'name', 'integration', 'public_config')
        if r['integration'] == 'database' or is_source(r)
    ]


def _database_ids(rows) -> set[str]:
    """Every database, turned off or not: a database is never a source with Read and write."""
    return {str(r['id']) for r in rows if r.get('integration') == 'database'}


def rows(project, workspace, viewer) -> list[dict]:
    """The sources of an agent there as `viewer` sees them on its Sources card: `{id, name, host,
    mark, problem, database, limited, no_access}`, `problem` the reason the resolver gives for not
    offering it ('' when it would), `mark` its logo's id, `limited` whether only chosen people may
    use it. One `viewer` may not use is `no_access`, with its name and logo only: no secret is
    read for it and they may not tick it (`validate`)."""
    mode, private_ok = local_box.plane(), local_box.on_this_computer()
    marked = chat_sources.departed(source_rows(project, workspace, viewer))
    databases = _database_ids(marked)
    closed = visible(project, workspace).filter(access='restricted').values_list('id', flat=True)
    limited = set(closed)
    mine = [
        {'id': str(r['id']), 'name': r['name'], 'database': True, 'mark': _mark(r),
         'problem': '' if r.get('enabled', True) else OFF, 'limited': r['id'] in limited,
         'host': str((r['public_config'] or {}).get('host') or ''), 'no_access': False}
        if str(r['id']) in databases else
        {'id': str(r['id']), 'name': r['name'], 'database': False, 'host': _host(r),
         'mark': _mark(r), 'problem': _problem(r, mode, private_ok), 'limited': r['id'] in limited,
         'no_access': False}
        for r in marked
    ]  # fmt: skip
    have = {r['id'] for r in mine}
    theirs = [
        {'id': str(r['id']), 'name': r['name'], 'database': r['integration'] == 'database',
         'mark': _mark(r), 'problem': '', 'limited': True, 'host': '', 'no_access': True}
        for r in _place_rows(project, workspace) if str(r['id']) not in have
    ]  # fmt: skip
    return mine + theirs


def _host(row) -> str:
    """Where it is: its address's host, or the hosts a server Varic runs connects to."""
    return urlsplit(address(row)).netloc or str((row['public_config'] or {}).get('hosts') or '')


def _mark(row) -> str:
    """The logo a source wears, as Integrations picks it (`catalog.markIdOf`): the preset it was
    added from while it has an address, a database's engine, else its integration."""
    config = row.get('public_config') or {}
    if row.get('integration') == 'database':
        return str(config.get('engine') or 'database').lower()
    preset = config.get('preset')
    return (
        str(preset)
        if isinstance(preset, str) and preset and address(row)
        else str(row.get('integration') or '')
    )


def _problem(row, mode, private_ok) -> str:
    """The resolver's reason for not offering it, then the dial guard's: what the agent is told."""
    sources, gaps = resolve_sources([row], mode)
    gaps += guard(sources, private_ok=private_ok)[1]
    return next((u['reason'] for u in gaps), '')


def _setting(agent) -> tuple[set[str] | None, set[str]]:
    ids = agent.sources['ids']
    return (None if ids is None else set(ids)), set(agent.sources['change'])


def _stored(ids, change, have) -> dict:
    return {'ids': None if ids is None else sorted(ids & have), 'change': sorted(change & have)}


def _there(loaded) -> set[str]:
    return {str(r['id']) for r in loaded}


def kept(agent) -> dict:
    """Its setting with every id that is not a source of its place (now) dropped."""
    return _stored(*_setting(agent), _there(_place_rows(agent.project, agent.workspace)))


def shown(agent, viewer, seen=None) -> dict:
    """Its setting as any member is sent it: every tick of a connection still in its place, one
    `viewer` may not use included, so their card shows it ticked and locked (`validate` keeps
    them from changing it). `seen`: a dict a caller with many agents passes."""
    ids, change = _setting(agent)
    if not ids and not change:
        return agent.sources
    seen, place = ({} if seen is None else seen), (agent.project_id, agent.workspace_id)
    if place not in seen:
        there = visible(agent.project, agent.workspace).values_list('id', flat=True)
        seen[place] = {str(i) for i in there}
    return _stored(ids, change, seen[place])


def _ids(value) -> set[str]:
    return selected_ids({SOURCES_SELECTED: value})


def _usable(actor, agent) -> set[str]:
    return {str(i) for i in usable(actor, agent.project, agent.workspace).values_list('id', flat=True)}  # fmt: skip


def validate(agent, value, saver) -> dict:
    """The setting `saver` saves. An id new to this agent must be a source of its place that
    `saver` may use, else a 400; one it had whose connection is gone is dropped, so a stale save
    still saves; and one it had that `saver` may not use stays as it was, whatever they sent.
    "Every source" (`ids` None) from someone who may not use them all is the list of theirs."""
    if not isinstance(value, dict) or set(value) - {'ids', 'change'}:
        raise ValueError(SHAPE)
    ids, change = value.get('ids'), value.get('change', [])
    if not (ids is None or isinstance(ids, list)) or not isinstance(change, list):
        raise ValueError(SHAPE)
    ids, change = None if ids is None else _ids(ids), _ids(change)
    had, had_change = _setting(agent)
    loaded = _place_rows(agent.project, agent.workspace)
    there = _there(loaded)
    own = there & _usable(saver, agent)
    new = ({*(ids or ())} - own - (there if had is None else had)) | (change - own - had_change)
    if new:
        place = 'project' if agent.project_id else 'workspace'
        raise ValueError(UNKNOWN.format(place=place, ids=', '.join(sorted(new))))
    closed = there - own
    if ids is None and had is not None and closed:  # "every source" would add what they can't use
        ids = own
    if ids is not None:
        ids = (ids - closed) | (closed if had is None else had & closed)
    change = (change - closed) | (had_change & closed)
    return _stored(ids, change - _database_ids(loaded), there)


def listed(agent, rows) -> tuple[list, list]:
    """`(sources, not_reached)` it may ask among `rows`, read without renewing any sign-in."""
    return chat_sources.resolve(
        agent.project, _setting(agent)[0], agent.workspace, renew=False, rows=rows
    )


def databases(agent, rows) -> list[dict]:
    """The databases it may query among `rows`: every one when `ids` is None, else those ticked."""
    ids = _setting(agent)[0]
    return [r for r in chat_db.databases(rows) if ids is None or str(r['id']) in ids]


def _off(agent, rows) -> list[dict]:
    """Each database it may ask that is turned off, as one it can't (`{name, reason}`), the way
    the resolver names a turned-off source."""
    ids = _setting(agent)[0]
    return [{'name': r['name'], 'reason': OFF} for r in rows
            if r.get('integration') == 'database' and not r.get('enabled', True)
            and (ids is None or str(r['id']) in ids)]  # fmt: skip


def writes(agent, source) -> bool:
    return source['id'] in _setting(agent)[1]


def _access(agent, source) -> str:
    # A database Varic hosts says so (e2e C4: unnamed, it read as one more server).
    # `source` is RESOLVED (`chat_sources.resolve`): its server is `hosted`, not a row's config.
    hosted = hosted_for(source.get('hosted') or '') if source.get('hosted') else None
    kind = f'{hosted.name} database, ' if hosted else ''
    return kind + ('Read and write' if writes(agent, source) else 'Read only')


def brief(turn) -> str:
    """What the instructions say about its sources: '' with none ticked."""
    agent = turn.agent
    rows = source_rows(agent.project, agent.workspace, actor_of(turn))
    sources, unreached = listed(agent, rows)
    unreached += _off(agent, rows)
    dbs = databases(agent, rows)
    if not sources and not unreached and not dbs:
        return ''
    lines = ['## Your sources']
    if sources:
        said = ', '.join(f'{s["name"]} ({_access(agent, s)})' for s in sources)
        lines.append(f'Live data you can ask: {said}. Call sources, then source_tools for the one '
                     'you need, then source_call. On Read only, only the tools a source marks '
                     'read-only run. On Read and write, any other tool goes through source_change, '
                     'and the person is asked first each time.')  # fmt: skip
    if unreached:
        gaps = '; '.join(f'{u["name"]}: {u["reason"]}' for u in unreached)
        lines.append(f'These can’t be asked now: {gaps}.')
    if dbs:
        lines.append(f'{chat_db.describe(dbs)} Ask one with {chat_db.NAME}.')
    # Only places that hold data can split it: a GitHub or Sentry beside one database can't.
    if sum(1 for s in sources if s.get('hosted')) + len(dbs) > 1:
        lines.append(SPLIT)  # e2e A2: found MongoDB, answered from billing alone
    return '\n'.join(lines)


def tool(turn, name, args) -> str:
    """`sources`: its sources and their access, nothing dialled or renewed."""
    agent = turn.agent
    rows = source_rows(agent.project, agent.workspace, actor_of(turn))
    sources, unreached = listed(agent, rows)
    unreached += _off(agent, rows)
    dbs = databases(agent, rows)
    if not sources and not unreached and not dbs:
        raise ValueError(NONE)
    lines = [f'{s["name"]} ({_access(agent, s)})' for s in sources]
    lines += [f'{u["name"]} — can’t be asked: {u["reason"]}' for u in unreached]
    lines += [f'{d["name"]} (database, Read only — ask it with {chat_db.NAME})' for d in dbs]
    return '\n'.join(['Your sources. Use source_tools(source) to see what one can do:', *lines])
