"""What "the project's sources" means for a CHAT turn on the cloud plane
(GENERAL_CHAT_SPLIT_PLAN §2 — D1, and the log's D-M2/D-M4).

The twin of `agentbuilder/agent_sources.py`, which resolves the same rows for a workflow
step, with three differences and all three are the plan's:

  - **The selection arrives PER SEND**, off the composer's picker, not off a node's config.
    So an id that is not this project's is a 400 the person reads BEFORE a stream opens,
    never a `not_reached` line they have to find under an answer — they ticked it.
  - **`read_only=True`.** A tool the server itself marks destructive is never offered and a
    call to it is refused; `runtime.refused()` reaches the brief, so a withheld capability
    is visible rather than silently absent.
  - **The round is offered the THREE-TOOL CATALOG, never a server's own tools** — the three
    connected servers are 114 + 45 + 33 tools, ~23k tokens of schema in every request
    (D-M2). `llm_core.sources.catalog` is plane-neutral on purpose and is reused verbatim.

NOTHING DECIDES HERE. Which row is a source, and why one is skipped, is
`credentials_core.sources`; dialling is `llm_core.sources.build`; what the model is told is
`llm_core.sources.facts.brief`. This file can only ever be wrong about WHERE the rows come
from and WHO may ask for them.
"""

from ninja.errors import HttpError

from credentials_core.sources import addressed_ids, guard, resolve_sources
from credentials_core.state import USABLE, row_state
from integrations.database import chat_tool as chat_db
from llm_core import sources as sources_mod
from llm_core.sources.facts import account as facts_account
from llm_core.sources.facts import brief

from . import local_box

#: What a foreign id is answered with. Named, because the person ticked it: a selection
#: silently dropped is an answer built on fewer sources than the composer is showing.
UNKNOWN_SOURCE = (
    'These are not connections of this project: {ids}. Untick them in Sources, or connect '
    'them on the Integrations page.'
)


def rows_of(project, workspace, consult_only=False):
    from agentbuilder.agent_sources import _rows

    return _rows(project, workspace, consult_only)


def _mode_of(project) -> str:
    """Where the turn's sources are dialled from (`connection_scope.mode_of`)."""
    from .connection_scope import mode_of

    return mode_of(project)


def selection(project, requested, workspace=None):
    """The connection ids this turn may ask — `None` for EVERY connection the project has.

    `None`/absent is the shipped default and the composer's "all on". `[]` is the person
    saying *none*, and it is a real answer, not a missing one. An id this project does not
    own is a 400 naming it, raised before a conversation is minted, a message stored or a
    source dialled.
    """
    if requested is None:
        return None
    wanted = [str(item).strip() for item in requested if str(item).strip()]
    if not wanted:
        return set()

    from .connection_scope import visible

    have = {str(cid) for cid in visible(project, workspace).values_list('id', flat=True)}
    # The team's GitHub and databases, reached through its Varic server, are rows here too
    # (`team_github`, `team_databases`).
    have |= {team['id'] for team in [_team(project)] if team}
    have |= {team['id'] for team in _team_databases_offered(project)}
    missing = [w for w in wanted if w not in have]
    if missing:
        raise HttpError(400, UNKNOWN_SOURCE.format(ids=', '.join(missing)))
    return set(wanted)


def github_for(project, selected, workspace=None, taken=()):
    """`(server, unreached, brief)` — the connected GitHub account as this turn's built-in,
    read-only source (`agentbuilder.integrations.github_chat`); `(None, [], '')` when there
    is none, it is switched off, or the person did not tick it (off by default).

    WHOSE ACCOUNT is `credresolve.resolved_github`'s answer — the one every other GitHub
    action in this scope takes — so chat reads as exactly the account the scope acts as. Its
    row is ticked by its connection id, like every other row of the picker. A grant the
    vendor has already refused is named in `unreached` with the remedy, never offered.

    ON THE DESKTOP, WITH NO GITHUB OF THIS COMPUTER'S OWN, the team's is the source: the one
    the workspace connected on its Varic server, read through that server on the team pass
    (`team_github`). The token stays there. This computer's own always wins.

    CHAT ONLY. A workflow step resolves through `agent_sources`, which never calls this.
    """
    from agentbuilder.integrations import github_chat
    from agentbuilder.integrations.github import GitHubClient

    from .connection_scope import visible
    from .credresolve import resolved_github

    found = resolved_github(project, workspace=workspace)
    if found is None:
        return _team_github_for(project, selected, taken)
    if found.connection_id is None:
        return None, [], ''
    # OFF UNTIL TICKED (2026-12-09, the owner's call): a send that names no sources reads the
    # projects, not GitHub's org-wide search. `None` is that send.
    if selected is None or str(found.connection_id) not in selected:
        return None, [], ''
    row = visible(project, workspace).filter(pk=found.connection_id).first()
    if row is None:
        return None, [], ''
    name = row.name or 'GitHub'
    if name in taken:
        name = f'{name}#{row.id}'
    state = row_state(row.public_config, row.integration, _mode_of(project))
    if state not in USABLE:
        reason = f'connection is {state} — {github_chat.RECONNECT}'
        return None, [{'name': name, 'reason': reason}], ''
    return github_chat.server(GitHubClient(found.value), name), [], github_chat.brief(name)


def _team(project) -> dict:
    from . import team_github

    return team_github.offered(project)


def _team_databases_offered(project) -> list:
    from . import team_databases

    return team_databases.offered(project)


def _team_github_for(project, selected, taken=()):
    """`github_for`'s answer for the team's GitHub: ticked by its own id, named so the person
    sees whose it is, and unusable or unticked exactly as this computer's own would be."""
    from agentbuilder.integrations import github_chat

    from . import team_github

    team = _team(project)
    if not team or selected is None or team['id'] not in selected:  # off until ticked
        return None, [], ''
    name = team['label']
    if name in taken:
        name = f'{name}#{team["connection_id"]}'
    if not team.get('usable'):
        reason = (
            f'connection is {team.get("state") or "not usable"} — {github_chat.RECONNECT} '
            f'of {team["workspace"]}’s Varic server'
        )
        return None, [{'name': name, 'reason': reason}], ''
    reads = team_github.TeamReads(team['url'], team['token'], team['workspace'])
    return github_chat.server(None, name, reads), [], github_chat.brief(name)


def has_any(project, workspace=None) -> bool:
    """Does this project have a connection a chat turn could CONSULT at all — a dialable
    source, or a database it could query?

    The done frame's `sources` key answers a different question from its `used` list, and
    both are read by a person: an ABSENT key means "this project has no sources", while
    `{'used': []}` means "it has some and this turn consulted none". Telling someone they
    consulted nothing they never had is the kind of noise that teaches people to ignore the
    line. The local twin decides the same way (`orchestrator/chat_sources.for_turn`).

    A DATABASE COUNTS, because the account it would join is the same account: a project
    whose only connection is a Postgres box can have a number in its answer that came out
    of that box, and the key's absence would say it has nothing to consult.
    """
    rows = rows_of(project, workspace)
    sources, _unreached = resolve_sources(rows, _mode_of(project), None)
    if sources or chat_db.databases(rows) or _team_databases_offered(project):
        return True
    # The connected GitHub account is one too: chat reads repositories through it.
    from .credresolve import resolved_github

    return resolved_github(project, workspace=workspace) is not None or bool(_team(project))


def databases_for(project, selected, workspace=None):
    """This turn's `chat_tool.Databases` — the connected databases it may query and the log
    of what it read.

    ONE SELECTION GOVERNS BOTH KINDS. A database is not a source — nothing is dialled, there
    is no handshake and no tool list — but the picker lists it beside the sources, one
    checkbox each, so unticking it there is what stops this turn querying it. `None` is
    every connection, including one added tomorrow; `set()` is the person saying *none*,
    and it leaves nothing to query.

    On the desktop the team's databases join them, queried through its Varic server on the
    team pass (`team_databases`); this computer's own wins a name they share.
    """
    from . import team_databases

    rows = rows_of(project, workspace)
    rows = [*rows, *team_databases.rows(rows, project)]
    if selected is not None:
        rows = [row for row in rows if str(row['id']) in selected]
    return chat_db.Databases(rows, private_ok=local_box.on_this_computer())


def departed(rows):
    """`rows` with each sign-in whose signer left marked (`CONNECTOR_LEFT`); none renewed."""
    from agentbuilder.mcp_oauth.refresh import fresh

    return fresh(rows, set())


def resolve(project, selected, workspace=None, renew=True, rows=None):
    """`(sources, not_reached)` for the `selected` connection ids (`None`: every one), ready to
    dial and nothing dialled: sign-ins renewed when due (`renew`), and an address this server
    may not dial refused. An agent's sources resolve here too (`agents_sources`): it loads its
    `rows` once, lists them without renewing, and renews only the one it is about to dial."""
    # Only the ADDRESSED ids go to the resolver: the picker lists databases too, and a
    # ticked database is queried (`databases_for`), not a source that failed to resolve.
    from agentbuilder.mcp_oauth.refresh import fresh

    rows = rows_of(project, workspace) if rows is None else rows
    addressed = addressed_ids(rows, selected)
    rows = fresh(rows, addressed) if renew else departed(rows)
    sources, unreached = resolve_sources(rows, _mode_of(project), addressed)
    sources, refused = guard(sources, private_ok=local_box.on_this_computer())
    return sources, [*unreached, *refused]


def for_turn(project, selected, emit, database=None, outputs=None, workspace=None):
    """`(runtime, brief)` for one chat turn — `(None, '')` when nothing may be asked.

    NOTHING SELECTED MEANS NOTHING ABOUT SOURCES (D-M4): no runtime is built, so the
    catalog is not offered and the prompt does not mention sources at all. A `sources()`
    that answers "none" spends tokens and invites the model to keep asking.

    The caller owns `runtime.close()` — on every path, including a failed turn.

    `database` is the turn's `chat_tool.Databases`, which contributes the DATABASES line of
    the brief. It rides here rather than being appended by the route so that one function
    answers "what is this turn told it can reach" — a caller assembling the two halves
    itself is a caller that can tell the model about three sources and offer four.

    `outputs` is the turn's `llm_core.outputs.Outputs`, and it contributes NO line: nothing
    about writing a file needs saying on a wire that can carry the tool, because the tool's
    own schema says it. It is passed because on a server with no tool-calling wire the
    PROMPT is the only channel a tool can travel, and `brief` decides that (Phase 2c).
    """
    databases_line = database.brief() if database is not None else ''
    has_outputs = outputs is not None
    if selected is not None and not selected:
        return None, brief([], [], outputs=has_outputs)

    sources, unreached = resolve(project, selected, workspace)
    github, github_unreached, github_line = github_for(
        project, selected, workspace, taken=[s['name'] for s in sources]
    )
    unreached = [*unreached, *github_unreached]
    if not sources and github is None and not github_unreached:
        return None, brief([], [], databases=databases_line, outputs=has_outputs)
    # A chat turn has no node config, so the package's own ceilings apply: 60 calls,
    # 10 minutes, 30 s per call.
    runtime = sources_mod.build(
        sources,
        sources_mod.caps({}),
        emit,
        not_reached=unreached,
        read_only=True,
        builtin=[github] if github is not None else [],
    )
    # The resolver's own drops join the runtime's, so ONE list answers "what could this turn
    # not ask" — the brief the model reads and the account the person reads then cannot
    # disagree about a source.
    runtime.add_unreached(unreached)
    return runtime, brief(
        runtime.offered(),
        runtime.unreached(),
        refused=runtime.refused(),
        databases=databases_line,
        outputs=has_outputs,
        github=github_line,
    )


def account(runtime, opening, database=None, outputs=None, web=None):
    """The done frame's `sources` at the END of the turn — and the bytes stored on the
    assistant message, so the line survives a reload.

    `opening` is what the route decided BEFORE the turn ran: `None` for a project with no
    connection at all (no key, nothing rendered) and `{'used': []}` for a send that unticked
    everything. Neither built a runtime, and neither can have anything to add.

    WITH a runtime the account is read off IT: a server dropped mid-turn has left `names()`
    by now, the refusals are only knowable once the tools were withheld, and the call log is
    the turn's own. Read BEFORE `close()`, on every path — a closed runtime has already let
    its servers go.

    `database` is this turn's `chat_tool.Databases`. A database READ is reported in the
    same three lists a source's is — `used`, `unreached`, `calls` — because the key answers
    "where did this answer's data come from" and a connected database is one of those
    places. So a turn with no runtime but a database it queried still has an account.

    `outputs` is this turn's `llm_core.outputs.Outputs`. A turn that WROTE a file and
    consulted nothing still has something to report — but it does not have a SOURCES story,
    so `used` is left exactly as the opening had it (absent on a project with no
    connections, `[]` on one whose sources were unticked). Minting a `used: []` here would
    tell a person with no connections that they have some and this turn reached none.

    `web` is this turn's `llm_core.web.Web`. The web IS a source of an answer's data: a turn
    that searched or read a page has an account even on a project with no connections, and
    `used` names `Web` — the one place a person looks for where a claim came from.
    """
    files = outputs.files() if outputs is not None else []
    if runtime is None and not _called(database) and not _called(web):
        if not files:
            return opening
        out = {**(opening or {}), 'files': files}
        if outputs.protocol() and 'protocol' not in out:
            out['protocol'] = outputs.protocol()
        return out
    return facts_account(runtime, database, outputs, web)


def _called(log) -> bool:
    return log is not None and bool(log.calls)


def turn_tools(base_tools, runtime):
    """The tool list ONE chat turn is offered: the project's code tools, plus the catalog
    when there is something to ask. A server's own tools never join it."""
    from llm_core.sources import catalog

    if runtime is None or not runtime.names():
        return base_tools
    return [*base_tools, *catalog.catalog_tools(runtime)]
