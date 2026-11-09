"""Which in-process tools ONE turn registers — the catalog wrappers and the source proxies.

Moved out of `agent_sdk._run_async` (OWNED_MCP_CLIENT §D4): the four `@tool` wrappers
over `tools.py`'s bodies, plus the one thing this file exists for — every tool a step's
sources declared becomes an in-process `@tool` on a SECOND SDK server, `orch_sources`,
whose body calls `SourcesRuntime.call` OFF the Agent SDK's loop. The CLI sees ordinary
tools; the budget, the per-call timeout, the drop-with-reason and the report all run in
OUR code, and the vendor's CLI is never the MCP client.

WHAT THE SECOND SERVER MOUNTS depends on the turn: a workflow step gets one proxy per
source tool, unchanged; a READ-ONLY CHAT turn gets the three catalog meta-tools instead
(`sources.catalog`), because every connected server's full schema is ~23k tokens a
request and chat has to run on a small open-weight model too.

WHY THE SYNC DOOR AND A THREAD, not `acall` on the SDK's loop as D1a first proposed: the
`McpSession` is opened by `build()` on the step's OWN loop thread, and everything inside
it — the anyio task group, the `_dead` event, the in-flight request it races — belongs to
that loop. Awaiting it from the SDK's loop was seen on the first real Claude run
(2026-09-12, run 23): the ping raced on the wrong loop, read as "stopped answering", and a
live server was dropped on its first call. `to_thread(sources.call, …)` is the same
shape the catalog wrappers already use for blocking work, and the session stays on the
one loop that owns it.

ONE EXPRESSION of "what this turn may call". `register` returns the servers to mount
AND the allowlist the default-deny hook reads, derived from the same walk — a tool in
one and not the other is either "advertised but denied" or, worse, "denied but
advertised". The source names come back as their own set so the hook can tell a source
call from a catalog call by MEMBERSHIP, never by parsing the name: the catalog cap is
the catalog's, and the sources runtime counts and caps its own calls.
"""

import asyncio

from integrations.database import chat_tool as chat_db

from ... import outputs as chat_out
from ...prompts.chat import _GREP_TOOL_DESCRIPTION
from ...sources import catalog
from ...tools import LIST_FILES_DESCRIPTION
from .permissions import _MCP_SERVER_NAME, _SOURCES_SERVER_NAME, allowed_tools
from .tools import (
    _DIFF_TOOL_DESCRIPTION,
    _edit_file_tool,
    _get_diff_tool,
    _grep_code_tool,
    _list_files_tool,
    _read_file_tool,
)


def _text(text, is_error=False):
    return {'content': [{'type': 'text', 'text': text}], 'is_error': bool(is_error)}


def catalog_bodies():
    """Bare catalog id -> the function that runs it.

    The owned vendor loop (`workflow_vendor._run_tool`) calls these directly, where the
    SDK path wraps them in `@tool` below. Both must cover the same catalog rows: a row
    one of them is missing is a tool that works on Claude and KeyErrors on every other
    vendor, which the workflow provider-independence rule forbids outright. That the two
    agree is asserted, not hoped — `orchestrator.tests.test_agent_tools_listing`.

    Reached as `agent_sdk.toolset.catalog_bodies()`: `agent_sdk` already imports this
    module, so the address costs no re-export in a file that may only shrink.
    """
    return {'read_file': _read_file_tool, 'list_files': _list_files_tool}


def _catalog(tool, project_root, result_cb, read_scope, diff_context, database=None, outputs=None):
    """The six catalog wrappers, keyed by bare name. Bodies that do blocking git I/O run
    OFF the event loop (`to_thread`): the SDK awaits these on the same loop that drains
    the CLI's stdout, and a blocked loop stalls the CLI and every live status frame
    (reported on PR #451)."""

    @tool('read_file', 'Read a file in the project to ground answers in real code.', {'path': str})
    async def _read_file(args):
        return await asyncio.to_thread(
            lambda: _text(
                _read_file_tool(args, project_root, on_result=result_cb, scope=read_scope)
            )
        )

    # `path` is OPTIONAL on the wire — the SDK's `{param: type}` map has no required
    # list, and the body reads a missing/blank `path` as "the top of the repository". A
    # first call that needs an argument the model does not have yet is the failure this
    # tool exists to end.
    @tool('list_files', LIST_FILES_DESCRIPTION, {'path': str})
    async def _list_files(args):
        return await asyncio.to_thread(
            lambda: _text(_list_files_tool(args, project_root, scope=read_scope))
        )

    @tool('grep_code', _GREP_TOOL_DESCRIPTION, {'pattern': str, 'extension': str, 'path': str})
    async def _grep_code(args):
        return await asyncio.to_thread(
            lambda: _text(
                _grep_code_tool(args, project_root, on_result=result_cb, scope=read_scope)
            )
        )

    # NOT scoped to `read_scope`, and it must not be: you cannot write to a ref without
    # a checkout. An editing turn is a working-folder turn by definition.
    @tool(
        'edit_file',
        'Replace an exact snippet in a file with new text. The search text must appear '
        'EXACTLY ONCE in the file — copy it byte-for-byte from a read_file result, '
        'including indentation. Call this once per place that must change; a request '
        'that applies to several files means several calls.',
        {'path': str, 'search': str, 'replace': str},
    )
    async def _edit_file(args):
        return _text(_edit_file_tool(args, project_root))

    @tool('get_diff', _DIFF_TOOL_DESCRIPTION, {'path': str})
    async def _get_diff(args):
        return await asyncio.to_thread(
            lambda: _text(_get_diff_tool(args, diff_context, on_result=result_cb))
        )

    # THE PROJECT'S CONNECTED DATABASES, as one tool beside the two readers (Phase 3, D2a).
    # It is a code tool, not a source: varic owns the driver, the read-only transaction and
    # the rollback, so the model gets one real schema rather than three meta-tools wrapping
    # a server's own. `database` is this turn's `chat_tool.Databases` or None; None answers
    # the sentence rather than being absent, because the allowlist is a per-turn DEFAULT and
    # a tool that exists on some turns and not others is one a model learns to distrust.
    @tool(chat_db.SPEC['name'], chat_db.SPEC['description'], chat_db.SPEC['input_schema'])
    async def _query_database(args):
        return await asyncio.to_thread(
            lambda: _text(*(database.run(args) if database is not None else chat_db.run([], args)))
        )

    # THE FILE THE TURN HANDS BACK (Phase 4, D3a). Also a code tool and not a source: it
    # writes into varic's own attachments store beside this turn's answer, under this
    # file's cap and type check. `outputs` is this turn's `outputs.Outputs` or None; None
    # answers a sentence rather than being absent, for the reason above. OFF THE LOOP, and
    # not only for the stall: a PDF is rendered by Playwright's sync API, which refuses to
    # start on a thread with a running loop — on this one every PDF came back as HTML.
    @tool(chat_out.SPEC['name'], chat_out.SPEC['description'], chat_out.SPEC['input_schema'])
    async def _write_output(args):
        if outputs is None:
            return _text(chat_out.NO_TURN, True)
        return await asyncio.to_thread(lambda: _text(*outputs.run(args)))

    return {
        'read_file': _read_file,
        'list_files': _list_files,
        'grep_code': _grep_code,
        'edit_file': _edit_file,
        'get_diff': _get_diff,
        chat_db.NAME: _query_database,
        chat_out.NAME: _write_output,
    }


def _schema(raw):
    """A server's schema as the SDK forwards it verbatim: it treats a dict as a
    `{param: type}` map unless BOTH `type` and `properties` are present, so a bare
    `{'type': 'object'}` (a tool with no arguments) is filled in rather than misread."""
    schema = dict(raw or {})
    schema.setdefault('type', 'object')
    schema.setdefault('properties', {})
    return schema


def _offers_catalog(sources):
    """`catalog.offers_catalog`, under the name this module's suites already read.

    The decision moved into the sources package when Phase 2b gave it a third asker: the
    stdio proxy the codex runner mounts. One expression, three mounting sites —
    a per-site copy is how the Claude path and a CLI path end up disagreeing about whether a
    turn is a catalog turn.
    """
    return catalog.offers_catalog(sources)


def _mount(tool, specs, body):
    """`specs` as SDK tools, each body dispatched by name off this loop."""
    out = []
    for spec in specs:

        def make(name):
            async def run(args):
                text, is_error = await asyncio.to_thread(body, name, args)
                return _text(text, is_error)

            return run

        out.append(
            tool(spec['name'], spec['description'], _schema(spec['input_schema']))(
                make(spec['name'])
            )
        )
    return out


def _proxies(tool, sources):
    """What the second server mounts: the catalog for a read-only chat turn, one `@tool`
    per source tool for a workflow step. Either way the body is the runtime's sync door,
    off this loop."""
    if _offers_catalog(sources):
        return _mount(
            tool,
            catalog.catalog_tools(sources),
            lambda name, args: catalog.run(sources, name, args),
        )
    return _mount(tool, sources.tools(), sources.call)


def register(
    tool,
    create_sdk_mcp_server,
    project_root,
    result_cb,
    read_scope,
    diff_context,
    allow_edits=False,
    tools=None,
    sources=None,
    database=None,
    outputs=None,
):
    """`(mcp_servers, allowed, source_names)` for one turn.

    `allowed` is `allowed_tools(...)` narrowed to `tools` when a workflow step selected a
    subset, and the catalog registration is DERIVED from it — a tool it does not name
    cannot be registered. `sources` (a `SourcesRuntime`, or None) adds the second server
    and widens `allowed` with exactly what it mounts under `mcp__orch_sources__…` — the
    THREE catalog meta-tools for a read-only chat turn, one proxy per source tool for a
    workflow step (`_offers_catalog`). `source_names` is that widening on its own —
    `{full name: the runtime's wire name}` — for the hook's membership check and its
    post-cap question to the runtime, and it works the same for both shapes: a catalog
    name the runtime does not know is simply never withdrawn.

    `database` is this turn's `chat_tool.Databases` (the project's connected databases and
    the log of what it read), or None. It changes no registration — `query_database` is in
    the DEFAULT allowlist, so it is registered on every chat turn and on no narrowed
    workflow step — only what the body can reach. `outputs` is this turn's
    `llm_core.outputs.Outputs` (the files it wrote) and rides on exactly those terms.

    NO sources runtime means NO catalog (D-M4): a turn with nothing selected is not told
    about sources at all, because a `sources()` answering "none" spends tokens and invites
    the model to keep asking.
    """
    bodies = _catalog(tool, project_root, result_cb, read_scope, diff_context, database, outputs)
    allowed = allowed_tools(
        allow_edits=allow_edits,
        diff=diff_context is not None,
        # `list_files` reaches a turn ONLY by being selected on the step (see
        # permissions._LIST_TOOL). `tools is None` is chat, which keeps its default set.
        listing=tools is not None and 'list_files' in tools,
    )
    if tools is not None:
        wanted = set(tools)
        allowed = [n for n in allowed if n.split('__')[-1] in wanted]
    servers = {
        _MCP_SERVER_NAME: create_sdk_mcp_server(
            _MCP_SERVER_NAME, tools=[bodies[n.split('__')[-1]] for n in allowed]
        )
    }
    source_names = {}
    if sources is not None:
        proxies = _proxies(tool, sources)
        if proxies:
            servers[_SOURCES_SERVER_NAME] = create_sdk_mcp_server(
                _SOURCES_SERVER_NAME, tools=proxies
            )
            source_names = {f'mcp__{_SOURCES_SERVER_NAME}__{p.name}': p.name for p in proxies}
            allowed = [*allowed, *sorted(source_names)]
    return servers, allowed, source_names


def max_turns(tool_call_cap, sources):
    """`base + min(rounds, bound)`; `base` is the catalog rounds plus the forced wrap-up.
    The widening exists so a sourced step is not cut off at the catalog's cap; the BOUND
    keeps the SDK's `max_turns` — the only runaway stop this loop has — within sight of
    it: a 60-call source cap on a 12-call step would otherwise let one turn run six times
    longer than any turn before it.

    A CATALOG TURN COSTS TWO ROUNDS PER SOURCE CALL. A workflow step calls a source tool
    directly: one call, one round. Chat must first find the tool — `sources`, then
    `source_tools` for the server it picked — so N source calls cost up to 2N + 1 rounds,
    and the ceiling must double with them. Budgeted at the same source cap, the direct
    arithmetic would cut a chat turn off halfway through the calls it is allowed to make,
    and the model would stop mid-investigation with no explanation the reader can see.
    """
    base = tool_call_cap + 2
    if sources is None:
        return base
    per_call = 2 if _offers_catalog(sources) else 1
    rounds = per_call * sources.call_cap + (per_call - 1)  # the one `sources` listing
    return base + min(rounds, per_call * 2 * base)
