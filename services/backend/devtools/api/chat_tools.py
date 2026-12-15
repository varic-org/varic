"""Tool definitions, the tool loop cap and tool execution.

Lifted verbatim out of `api.py`, which re-exports everything defined here. Shared
names are read as `api.<name>` - one address per helper, and never a by-value
import, so a test that patches it on `devtools.api` reaches the real call site.
"""

import hashlib
import json
import os
import time

from integrations.database import chat_tool as chat_db
from llm_core import outputs as chat_out
from llm_core import web as llm_web

from .. import api, chat_review, local_box  # noqa: F401

# ---------------------------------------------------------------------------
# Tool definitions registered with Claude for the chat() endpoint.
# Matches the signatures of read_file() and grep_code() in tools.py.
#
# The three grep argument/description strings are TWINNED VERBATIM into
# services/llm_core/prompts/chat.py and reused by the Agent SDK
# registration in services/llm_core/harnesses/claude/agent_sdk.py — one wording, three
# call sites, so the local and cloud planes cannot advertise different tools.
# ---------------------------------------------------------------------------

_GREP_TOOL_DESCRIPTION = (
    'Search the codebase for a substring or regular expression. '
    "Returns up to 50 matching lines formatted as 'path:line: content'. "
    'The search is BOUNDED — it walks a pruned subset of the tree within a time '
    "budget — so '[no matches]' means 'nothing in what was searched', never "
    "'absent from the repository'. Use `path` to scope the walk to a "
    'subdirectory: it is dramatically faster on a large repo and is the right '
    'move when a whole-repo search times out or you already know roughly where '
    'the code lives.'
)


_GREP_EXTENSION_ARG_DESCRIPTION = (
    "Optional file extension filter. Any ordinary spelling works: 'py', '.py', "
    "'*.py', or a comma list like 'ts,tsx'. When omitted, all text files are "
    'searched. Narrowing it can hide a match that exists in another file type — '
    'drop it before concluding something is absent.'
)


_GREP_PATH_ARG_DESCRIPTION = (
    'Optional subdirectory to search, relative to the project root, e.g. '
    "'frontend' or 'src/components'. Restricts the walk to that subtree, which "
    'is far cheaper than a whole-repo search. When omitted, the whole project is '
    'searched. A path outside the project is refused.'
)


#: The project's connected databases, one read-only query at a time (Phase 3, D2a). The
#: spec is `chat_tool.SPEC` itself and never a copy: five mounting sites offer this tool,
#: and a per-site wording is how two dialects promise the model different terms.
CHAT_TOOL_DEFINITIONS = [
    {
        'name': 'read_file',
        'description': (
            'Read the contents of a file in the project. '
            'Use this to ground answers in real code rather than guessing.'
        ),
        'input_schema': {
            'type': 'object',
            'properties': {
                'path': {
                    'type': 'string',
                    'description': (
                        "Relative path from the project root, e.g. 'backend/devtools/models.py'."
                    ),
                },
            },
            'required': ['path'],
        },
    },
    {
        'name': 'grep_code',
        'description': _GREP_TOOL_DESCRIPTION,
        'input_schema': {
            'type': 'object',
            'properties': {
                'pattern': {
                    'type': 'string',
                    'description': 'Substring or regular expression to search for.',
                },
                'extension': {
                    'type': 'string',
                    'description': _GREP_EXTENSION_ARG_DESCRIPTION,
                },
                'path': {
                    'type': 'string',
                    'description': _GREP_PATH_ARG_DESCRIPTION,
                },
            },
            'required': ['pattern'],
        },
    },
    chat_db.SPEC,
    # The file this turn hands the person (Phase 4, D3a) — `outputs.SPEC` itself, never a
    # copy, for the reason the row above states.
    chat_out.SPEC,
]


# KEEP IN SYNC with the local plane (services/llm_core/prompts/chat.py)
# — nothing ties the two constants together, so raise both or they drift.
# 100 since 2026-12-08: 40 ran out mid-search on an org-wide question. Only ANSWERED calls
# count (`chat_budget`): a rate-limited or offline call does not, and five of those in a
# row end the turn. The wall clock below is what bounds time and spend.
_TOOL_CALL_CAP = 100


# THE OTHER HALF OF THE BOUND, and cloud went without it until 2026-08-17. A step cap
# bounds the wrong axis on its own: 40 rounds of a wedged tool call is unbounded TIME on
# a customer's metered key, and this plane has no `timeout=` on the anthropic client and
# no per-turn spend guard either — cost is only computed after the fact. Local has had
# `VARIC_CHAT_TURN_CEILING_S` (900s) since the chat epic; this is its twin, so a cap of
# 100 means the same thing on both planes. Raise or lower them together.
#
# Enforced between ROUNDS, not inside one: a single in-flight `messages.create` cannot be
# interrupted from here, so the ceiling stops the LOOP rather than the call. That bounds
# the runaway case (a model that keeps reaching for tools) which is the one this exists
# for; a single hung request is the client-timeout gap, still open (docs/TODO.md).
def _chat_turn_ceiling_s() -> int:
    try:
        return max(60, int(os.environ.get('VARIC_CHAT_TURN_CEILING_S', '900')))
    except (TypeError, ValueError):
        return 900


class ChatTurnCeiling(Exception):
    """The turn ran past its wall clock. Carries the elapsed seconds so the message the
    user sees names a number rather than saying 'something went wrong'."""

    def __init__(self, elapsed: float, rounds: int):
        super().__init__(
            f'This turn ran past its {_chat_turn_ceiling_s()}s limit '
            f'({elapsed:.0f}s, {rounds} tool rounds) and was stopped. Ask again, or '
            f'narrow the question so it needs fewer lookups.'
        )
        self.elapsed, self.rounds = elapsed, rounds


def _tool_status_text(tool_name: str, tool_input: dict) -> str:
    # The catalog (GENERAL_CHAT_SPLIT §2): what the person watching sees while the turn
    # asks a connected source. Named, because "Using source_call..." tells them nothing
    # about which of their servers is being dialled.
    if tool_name == 'sources':
        return 'Checking connected sources...'
    if tool_name == 'source_tools':
        return f'Checking what {tool_input.get("source", "a source")} can do...'
    if tool_name == 'source_call':
        return f'Asking {tool_input.get("source", "a source")}...'
    if tool_name == chat_out.NAME:
        # The NAME, never the content: a file's bytes are the model's own words and can be
        # a whole database export. What the person needs is which file is being written.
        return f'Writing {tool_input.get("name", "a file")}...'
    if tool_name == 'query_database':
        # The connection, never the SQL: a statement is long, is the model's own words, and
        # can carry the thing being looked up (the same reason a grep pattern is never
        # logged verbatim). What the person needs is which of their databases is being read.
        return f'Querying {tool_input.get("connection", "a database")}...'
    if tool_name == llm_web.SEARCH:
        return 'Searching the web...'
    if tool_name == llm_web.FETCH:
        host = llm_web.tools.host_of(tool_input.get('url'))
        return f'Reading {host or "a web page"}...'
    if tool_name == chat_review.NAME:
        path = tool_input.get('path')
        return (
            f'Reading the changes to {path}...' if path else "Reading this workstream's changes..."
        )
    # Another project's code (`chat_projects`) is named: the person must see WHICH repo.
    other = tool_input.get('project')
    if tool_name == 'read_file':
        where = f' in {other}' if other else ''
        return f'Reading {tool_input.get("path", "file")}{where}...'
    if tool_name == 'grep_code':
        pattern = tool_input.get('pattern', '')
        ext = tool_input.get('extension', '')
        scope = tool_input.get('path', '')
        suffix = f' {other}' if other else ''
        suffix += f' in {ext} files' if ext else ''
        # The scope is part of what the search MEANS (FB-33) — a user watching
        # "Searching for X" must be able to see it only looked under frontend/.
        suffix += f' under {scope}' if scope else ''
        return f'Searching{suffix} for "{pattern}"...'
    return f'Using {tool_name}...'


def _chunk_text(text: str, size: int = 24):
    """Yield *text* in fixed-size slices so a fully-buffered answer can be
    replayed to the client with a progressive 'streaming' feel."""
    for i in range(0, len(text), size):
        yield text[i : i + size]


def _round_deltas(frames):
    """For a project on this computer: each run of delta frames as ONE frame.

    The app reads a local project's deltas as one per round of the tool loop -- the wire
    the desktop app has always had for them (`ChatTab/trace.ts::weaveNarration`) -- and the
    24-character replay above is the hosted wire: read that way, every slice of the answer
    was drawn as its own line in the steps trace, above the answer itself."""
    held = []
    try:
        for frame in frames:
            if frame.startswith('data: {"delta"'):
                held.append(json.loads(frame[6:])['delta'])
                continue
            if held:
                yield f'data: {json.dumps({"delta": "".join(held)})}\n\n'
                held = []
            yield frame
        if held:
            yield f'data: {json.dumps({"delta": "".join(held)})}\n\n'
    finally:
        frames.close()  # closing this closes the turn now, not when it is collected


#: Result-string prefix → short label, twinned with services/llm_core/harnesses/claude/agent_sdk.py.
#: Matched at the LAST line first: grep appends [timeout]/[truncated] after partial
#: results, and that trailing marker qualifies everything above it.
_RESULT_MARKERS = (
    ('[no matches]', 'no-matches'),
    ('[timeout]', 'timeout'),
    ('[truncated', 'truncated'),
    ('[error]', 'error'),
    ('[ok]', 'ok'),
    ('[unavailable]', 'unavailable'),
    ('This project has no connected repository', 'no-repo'),
)


def _outcome_marker(text: str) -> str:
    """The outcome label a tool result carries, or 'ok' for a plain result."""
    if not text:
        return 'empty'
    lines = text.splitlines()
    for line in (lines[-1].strip(), lines[0].strip()):
        for prefix, label in _RESULT_MARKERS:
            if line.startswith(prefix):
                return label
    return 'ok'


def _pattern_fingerprint(pattern) -> str:
    """`len=27 sha=1f4a9c02` — correlates two calls without carrying the text.

    A search pattern is user-typed and routinely contains the thing being looked for
    ("is this key used anywhere: sk-ant-…"). It never goes to a log verbatim.
    """
    text = str(pattern or '')
    digest = hashlib.sha256(text.encode('utf-8', errors='replace')).hexdigest()[:8]
    return f'len={len(text)} sha={digest}'


def _execute_tool(
    tool_name: str,
    tool_input: dict,
    runtime=None,
    project=None,
    database=None,
    outputs=None,
    reader=None,
    review=None,
    web=None,
) -> str:
    """Dispatch a tool call and return its string result.

    *reader* is this turn's `box_code` reader -- the box, or the offline / no-box
    sentence -- and answers read_file/grep_code. Absent, the tools report that no box is
    connected.

    *runtime* is this turn's `SourcesRuntime` (None when the turn has no sources). The
    three catalog names route into `llm_core.sources.catalog`, which is plane-neutral and
    NEVER RAISES — a broken source comes back as a sentence the model can read. A server's
    own tools are unreachable from here by construction: the catalog is the only door.

    *outputs* is this turn's `llm_core.outputs.Outputs` — the files `write_output` wrote,
    buffered until the assistant message they are stamped to exists. A caller that keeps
    none gets a throwaway, which validates and refuses exactly as the turn's own would and
    then loses the bytes; that is a wiring defect, so every chat caller passes one.

    *database* is this turn's `chat_tool.Databases` — the project's connected databases and
    the log of what this turn read, which is what lets the done frame say a number came out
    of one. *project* is the fallback for a caller that keeps no such log: the rows are read
    off it for that one call. One of the two answers `query_database`; neither means the
    tool reports that no database is available to this turn.

    *review* is this turn's armed `chat_review.Review`, which answers `get_diff`. Absent,
    the tool says there is no workstream to review.

    *web* is this turn's `llm_core.web.Web` — its two web tools and the log the done frame's
    Sources reads. Absent, a throwaway for the project answers, as `outputs` does.

    Every call is logged (FB-33): tool, scope, outcome marker, elapsed, result size.
    The desktop plane logs the same line from agent_sdk. Never the pattern itself and
    never file contents — R135 requires the calls be RECORDED, not the source copied
    into a log we collect.
    """
    from llm_core.sources import catalog

    from .. import box_code, chat_projects

    code = reader if reader is not None else box_code.NoBoxCodeReader()
    started = time.monotonic()
    if tool_name == chat_review.NAME:
        return chat_review.run(review, tool_input)
    if runtime is not None and tool_name in catalog.NAMES:
        text, is_error = catalog.run(runtime, tool_name, tool_input)
        api.logger.info(
            'tool %s(source=%s) → %s in %dms, %d chars',
            tool_name,
            tool_input.get('source', ''),
            'error' if is_error else 'ok',
            int((time.monotonic() - started) * 1000),
            len(text or ''),
        )
        return text
    if tool_name in llm_web.NAMES:
        from .. import web_tools

        reads = web if web is not None else web_tools.make(project)
        result, is_error = reads.run(tool_name, tool_input)
        # The host, never the URL (a path or query can carry what is being looked up); a
        # search by fingerprint, as a grep pattern is.
        said = (
            f'host={llm_web.tools.host_of(tool_input.get("url"))}'
            if tool_name == llm_web.FETCH
            else _pattern_fingerprint(
                json.dumps(tool_input.get('queries', tool_input.get('query')))
            )
        )
        api.logger.info(
            'tool %s(%s) → %s in %dms, %d chars',
            tool_name,
            said,
            'error' if is_error else 'ok',
            int((time.monotonic() - started) * 1000),
            len(result or ''),
        )
        return result
    if tool_name == chat_out.NAME:
        # The bytes are BUFFERED, not stored: the row they are stamped to does not exist
        # until the answer is persisted, so `chat_output.store_turn_outputs` writes them
        # once it does. The model is told the file is ready, which is true.
        writes = outputs if outputs is not None else chat_out.Outputs()
        result = writes.run(tool_input)[0]
        api.logger.info(
            'tool %s(name=%s) → %dms, %d chars',
            tool_name,
            chat_out.clean_name(tool_input.get('name')),
            int((time.monotonic() - started) * 1000),
            len(result or ''),
        )
        return result
    if tool_name == chat_db.NAME:
        # THE READ-ONLY GUARANTEE IS THE ENGINE'S, not this dispatch's: `chat_tool` reaches
        # `LiveDatabaseBackend.fetch(read_only=True)`, which opens the session read-only and
        # rolls the transaction back in its `finally`. Nothing here can ask for another path.
        reads = (
            database
            if database is not None
            else chat_db.Databases(_project_rows(project), private_ok=local_box.on_this_computer())
        )
        result = reads.run(tool_input)[0]
        api.logger.info(
            'tool %s(connection=%s) → %dms, %d chars',
            tool_name,
            tool_input.get('connection', ''),
            int((time.monotonic() - started) * 1000),
            len(result or ''),
        )
        return result
    # Another project ticked in Sources (`chat_projects`): only its `ChatCode` can route it.
    target = str(tool_input.get('project') or '')
    if (
        target
        and tool_name in ('read_file', 'grep_code')
        and not isinstance(code, chat_projects.ChatCode)
    ):
        return f'[error] {target} is not a project ticked for this chat. Read this project instead.'
    routed = {'project': target} if target else {}
    if tool_name == 'read_file':
        path = tool_input.get('path', '')
        result = code.read(path, **routed)
        shown = f'path={path[:120]}'
    elif tool_name == 'grep_code':
        pattern = tool_input.get('pattern', '')
        extension = tool_input.get('extension')
        result = code.grep(
            pattern, extension=extension, path=tool_input.get('path') or None, **routed
        )
        shown = ', '.join(
            part
            for part in (
                _pattern_fingerprint(pattern),
                f'extension={extension}' if extension else '',
                f'path={tool_input.get("path")}' if tool_input.get('path') else '',
            )
            if part
        )
    else:
        return f'[error] Unknown tool: {tool_name}'
    if target:
        shown = f'project={target[:60]}, {shown}'
    api.logger.info(
        'tool %s(%s) → %s in %dms, %d chars',
        tool_name,
        shown,
        _outcome_marker(result),
        int((time.monotonic() - started) * 1000),
        len(result or ''),
    )
    return result


def _project_rows(project):
    """This project's connection rows, in the plain-dict shape `chat_tool` reads.

    `agent_sources._rows` is the one reader of that table on this plane — two readers of
    one table that drift are how a connection is offered by one surface and invisible to
    another. None means no project, which means no rows and a tool that says so.
    """
    if project is None:
        return []
    from agentbuilder.agent_sources import _rows

    return _rows(project)
