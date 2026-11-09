"""What one turn is allowed to call — the allowlist and the PreToolUse gate.

Split out of agent_sdk.py (500-line file-size ratchet). `allowed_tools` is the
single authority on the per-turn default-deny set, `evaluate_pretooluse` is the
PURE decision function the SDK hook wraps, and `_MCP_SERVER_NAME` lives here
because the allowlist entries ARE its namespace. agent_sdk.py re-exports all of
it (`agent_sdk._ALLOWED_TOOLS`, `agent_sdk._EDIT_TOOL`, `agent_sdk._DIFF_TOOL`,
`agent_sdk.CLAUDE_ONLY_RUN_TURN_PARAMS` … are all reached by module attribute).
"""

# In-process MCP server name; SDK exposes tools as mcp__<server>__<tool>.
_MCP_SERVER_NAME = 'orch_chat_tools'
# The SECOND in-process server, mounted only on a turn that carries sources: one proxy
# tool per tool the owned MCP client listed for a workflow step, or the three catalog
# meta-tools for a read-only chat turn (toolset.py decides, and says why). Its entries
# join the per-turn allowlist by membership, never by parsing the name.
_SOURCES_SERVER_NAME = 'orch_sources'


_ALLOWED_TOOLS = [
    f'mcp__{_MCP_SERVER_NAME}__read_file',
    f'mcp__{_MCP_SERVER_NAME}__grep_code',
    # `query_database` is a DEFAULT, like the two above and unlike the three opt-ins below,
    # and the reason is what it can do rather than what it touches: the engine behind it
    # opens the session read-only and rolls the transaction back, so the authority it
    # carries is the authority a chat turn already has. A turn with no database to query
    # gets a tool that answers that none is available to it — one
    # sentence, once, against a per-project registration that would have to be threaded
    # through every caller to save it (GENERAL_CHAT_SPLIT Phase 3, D2a).
    f'mcp__{_MCP_SERVER_NAME}__query_database',
    # `write_output` is a DEFAULT on the same terms, and the terms are the same argument:
    # it writes ONE file into the attachments store beside this turn's own answer, under a
    # cap and a servable-type check it cannot talk its way past, and nothing else. A turn
    # that can already put 8k of prose on the screen is not more dangerous for being able
    # to put 8k of CSV beside it (GENERAL_CHAT_SPLIT Phase 4, D3a).
    f'mcp__{_MCP_SERVER_NAME}__write_output',
]
# §9c: the EDIT tool is OPT-IN PER TURN, never added to the default set.
#
# A read-only chat turn and an editing turn are the same code path with different authority,
# and the difference has to be a per-call argument rather than a module constant — otherwise
# "chat can now edit" becomes true for every caller at once, including the rulebook scanner
# and any future read-only consumer of `run_turn`.
#
# `evaluate_pretooluse` remains the AUTHORITATIVE gate (default-deny), so a turn that did not
# ask for edits denies the tool even if the CLI somehow advertised it.
_EDIT_TOOL = f'mcp__{_MCP_SERVER_NAME}__edit_file'
# The DIFF tool (chat modes v1 slice 3 — Review) is opt-in per turn on exactly the same
# terms: it exists only for a turn that HAS a stream diff to read, and a turn that did not
# ask for one denies it even if the CLI somehow advertised it.
_DIFF_TOOL = f'mcp__{_MCP_SERVER_NAME}__get_diff'
# The LISTING tool (`list_files`) is opt-in per turn on the same terms as the two above,
# and the reason is specific rather than symmetrical. Chat already has `grep_code`, which
# is the better instrument when you know what you are looking for; what has no tool at all
# is a WORKFLOW STEP, which is offered a narrowed catalog with no grep on either plane and
# was therefore reduced to guessing paths. So the turn that gets this is the turn that
# SELECTED it from the catalog. Keeping it out of the chat default also keeps the
# branch-scoped turn honest: a stream chat reads files out of git, and a listing of the
# working folder beside those reads is the mismatch refscope exists to prevent
# (`tools._list_files_tool` refuses that pairing outright if it is ever reached).
_LIST_TOOL = f'mcp__{_MCP_SERVER_NAME}__list_files'


def allowed_tools(allow_edits=False, diff=False, listing=False):
    """The per-turn default-deny allowlist — the single authority on what a turn may call.

    `_run_async` DERIVES the tool registration from this list rather than computing its own,
    because a tool present in one and not the other is either "advertised but denied" (a
    model that keeps retrying something it was told exists) or "denied but advertised"
    (worse: an unguarded capability). That pairing is the bug shape the gate exists to
    catch, so there is one expression of it and the other side reads it."""
    return [
        *_ALLOWED_TOOLS,
        *([_EDIT_TOOL] if allow_edits else []),
        *([_DIFF_TOOL] if diff else []),
        *([_LIST_TOOL] if listing else []),
    ]


_ALLOWED_TOOLS_WITH_EDIT = allowed_tools(allow_edits=True)

#: `run_turn` parameters ONLY this runner can accept — the single documented exception to
#: the frozen signature-parity rule (`test_codex_runner_contract` reads this tuple; nothing else may be added without
#: editing it, so an accidental drift still fails).
#:
#: `diff_context` carries an IN-PROCESS PYTHON TOOL into the turn. CodexRunner drives
#: its vendor's native tool loop inside a subprocess and has no
#: channel to receive one — so parity here would mean a parameter they accept and ignore,
#: which is exactly the silent false claim the mode layer exists to prevent. Instead the
#: mode is refused at the door on those runtimes (chat.assert_mode_runtime), and passing
#: the flag there is a loud TypeError. Positional parity is untouched: it is trailing, and
#: chat only ever passes it by keyword.
#:
#: `read_scope` (stream branch reads, 2026-08-16) is here for the same structural reason:
#: it redirects the IN-PROCESS read_file/grep_code bodies at a git ref. CodexRunner drives
#: its vendor's native file tools inside a subprocess rooted at the
#: checkout and have no way to honour it, so accepting it there would be a parameter they
#: ignore — the silent false claim again. Instead `chat.read_scope` never builds a ref scope
#: for those dialects: it builds a WORKTREE scope carrying the branch name, whose only effect
#: is a system-prompt sentence saying the model is reading the working folder and not the
#: stream's branch. A disclosure, not a fix — but an honest one, and it never reaches here.
#: `tools` (workflow tool steps) is here for the third time on the same reasoning: it
#: narrows the IN-PROCESS allowlist. The subprocess runtimes drive their vendors' native
#: tool loops and cannot honour a narrowed set, so accepting it there would grant MORE than
#: the step selected while reporting that it had not — the silent false claim again, in its
#: most dangerous form. A workflow step with tools is refused on those dialects instead.
#: `sources` USED TO BE THE FOURTH, and Phase 2b took it off this list (GENERAL_CHAT_SPLIT
#: §4). The reason it was here was real — a `SourcesRuntime`'s tools are proxied as
#: IN-PROCESS tools on a second SDK server, and a vendor CLI in a child process has no
#: channel to receive one. It now has one: varic runs its OWN stdio MCP server
#: (`sources.stdio_proxy`), the CLI mounts it per turn, and every call lands back on the
#: same runtime this turn built. So `sources` is ORDINARY PARITY again: all three runners
#: take it, each honours it through its own channel, and nothing is accepted-and-ignored.
#: `mount()` still refuses a WORKFLOW runtime on a CLI, by TypeError, because that channel
#: serves the catalog and a workflow step is offered its servers whole.
CLAUDE_ONLY_RUN_TURN_PARAMS = ('diff_context', 'read_scope', 'tools')
# Native file/exec tools listed in disallowed_tools purely so the CLI doesn't
# advertise them — but the AUTHORITATIVE gate is the default-deny PreToolUse hook
# below, which denies ANY tool not in _ALLOWED_TOOLS (so a tool the CLI grows
# tomorrow is denied without us having to enumerate it).
_NATIVE_TOOLS_DISABLED = [
    'Read',
    'Grep',
    'Glob',
    'Bash',
    'Write',
    'Edit',
    'NotebookEdit',
    'WebFetch',
    'WebSearch',
    'Task',
    'TodoWrite',
]


# ── PreToolUse enforcement (PURE — unit-tested directly, no SDK) ──────────────


class _Decision:
    """Result of evaluating one PreToolUse event. `allow` gates execution;
    `reason` is the deny feedback shown to the model (verbatim cap message for a
    cap deny); `status_name` is the BARE tool name to emit a {status} frame for
    (None when no status should fire)."""

    __slots__ = ('allow', 'reason', 'status_name')

    def __init__(self, allow, reason=None, status_name=None):
        self.allow = allow
        self.reason = reason
        self.status_name = status_name


def evaluate_pretooluse(tool_name, state, tool_call_cap, cap_message, allowed=None):
    """Pure decision for a single PreToolUse event. Mutates `state['count']`.

    Default-deny: any tool NOT in `allowed` (default `_ALLOWED_TOOLS`) is denied
    ('Tool not permitted.') and does NOT count toward the cap or emit a status.
    For an allowed tool: deny the (cap+1)-th call with the VERBATIM `cap_message`
    so the model summarises; otherwise allow, increment the count, and request a
    {status} frame (bare tool name).

    `allowed` is a PER-TURN set (§9c) so an editing turn can carry write authority
    that a read-only turn does not. It stays default-deny either way: the caller
    widens the set explicitly or the tool is refused, and a tool the CLI grows
    tomorrow is denied without anyone enumerating it."""
    if tool_name not in (allowed if allowed is not None else _ALLOWED_TOOLS):
        return _Decision(False, reason='Tool not permitted.')
    if state['count'] >= tool_call_cap:
        return _Decision(False, reason=cap_message)
    state['count'] += 1
    return _Decision(True, status_name=tool_name.split('__')[-1])
