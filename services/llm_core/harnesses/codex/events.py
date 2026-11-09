"""codex `exec --json` JSONL → the facts the orchestrator's runner interface needs.

Kept PURE (no subprocess, no threads, no I/O) so the event vocabulary can be tested
against recorded fixtures rather than by paying for a live run — the decoder is where
version drift will bite, and it is the part a pinned-CLI bump must re-verify.

Vocabulary measured against codex-cli 0.144.5, not read from docs:

    thread.started / turn.started / item.started / item.updated
    item.completed / turn.completed / turn.failed

with item["type"] one of agent_message, reasoning, command_execution, file_change,
mcp_tool_call, web_search, todo_list.

Two measured facts drive the whole design:

* THE DISCRIMINATOR IS item["type"], NOT item["item_type"]. `item_type` does not
  exist and reads as None, so a parser keying on it silently sees zero messages and
  reports an empty answer — indistinguishable from the model saying nothing.

* THERE ARE NO TOKEN DELTAS. A 200-word generation arrives as ONE item.completed;
  `item.updated` is never emitted for agent_message at any effort. So text cannot be
  streamed, and anything that needs liveness must key off item.started for the
  tool-ish item types instead. Do not synthesize deltas here — a fabricated stream
  misrepresents what the model is doing and would be quoted later as evidence.
"""

import json
import shlex

from ...sources import stdio_proxy

# Tool-ish items whose START is a genuine liveness signal (the model is doing
# something observable). agent_message/reasoning are excluded: they only ever land
# COMPLETED, so their start carries no information.
_ACTIVITY_ITEMS = ('command_execution', 'file_change', 'mcp_tool_call', 'web_search')

# codex item type -> the bare tool name the chat layer already knows how to render.
# `chat._tool_status_text` switches on these names, so mapping here keeps the vendor
# vocabulary out of the UI layer entirely.
_STATUS_NAMES = {
    'command_execution': 'run_command',
    'file_change': 'apply_patch',
    'web_search': 'web_search',
}


class CodexStream:
    """Accumulates decoded facts across one `codex exec --json` invocation.

    Feed it stdout lines as they arrive; read the accumulated state at the end.
    Unparseable lines are ignored by design: codex writes human-readable notices to
    stdout alongside the JSONL, and a stray line must never abort a paid run.
    """

    def __init__(self):
        self.messages = []  # every agent_message text, in order
        self.statuses = []  # (bare_tool_name, tool_input_dict) from item.started
        self.usage = {}  # raw usage dict from turn.completed
        self.failure = ''  # turn.failed message, if any
        self.chars = 0  # observable output so far — drives on_progress
        self.thread_id = ''

    # -- feeding ---------------------------------------------------------------
    def feed(self, line):
        """One stdout line → list of (kind, payload) facts new to this line.

        Returns the facts rather than invoking callbacks so the caller owns all
        side effects; a decoder that calls user code is a decoder that can't be
        tested without mocks."""
        line = (line or '').strip()
        if not line.startswith('{'):
            return []
        try:
            ev = json.loads(line)
        except ValueError:
            return []
        if not isinstance(ev, dict):
            return []
        kind = ev.get('type') or ''
        item = ev.get('item')
        item = item if isinstance(item, dict) else {}
        out = []

        if kind == 'thread.started':
            self.thread_id = ev.get('thread_id') or ev.get('id') or ''

        elif kind == 'item.started':
            itype = item.get('type') or ''
            if itype in _ACTIVITY_ITEMS:
                name, payload = _status_for(itype, item)
                self.statuses.append((name, payload))
                out.append(('status', (name, payload)))

        elif kind == 'item.completed':
            itype = item.get('type') or ''
            if itype == 'agent_message':
                text = item.get('text')
                if isinstance(text, str) and text:
                    self.messages.append(text)
                    self.chars += len(text)
                    out.append(('message', text))
            elif itype in _ACTIVITY_ITEMS:
                # A completed command still advances liveness even when its start
                # was missed (codex emits both, but a dropped line must not stall).
                self.chars += 1
                out.append(('activity', itype))

        elif kind == 'turn.completed':
            usage = ev.get('usage')
            if isinstance(usage, dict) and usage:
                # ACCUMULATE across turn.completed events, mirroring the runner's
                # extract_codex_usage. Every recorded exec stream shows exactly one
                # per invocation, but the wire format doesn't forbid more — and
                # last-wins would silently drop earlier turns' tokens from usage
                # and cost. Only the counters tokens()/cached_input() read are
                # kept; summing arbitrary vendor fields would corrupt any that
                # aren't per-turn counts.
                for key in (
                    'input_tokens',
                    'output_tokens',
                    'cached_input_tokens',
                    'reasoning_output_tokens',
                ):
                    v = usage.get(key)
                    if isinstance(v, int):
                        self.usage[key] = (self.usage.get(key) or 0) + v

        elif kind == 'turn.failed':
            err = ev.get('error')
            if isinstance(err, dict):
                self.failure = str(err.get('message') or '').strip()
            elif err:
                self.failure = str(err).strip()
            if not self.failure:
                self.failure = 'codex reported a failed turn'
            out.append(('failed', self.failure))

        return out

    # -- reading ---------------------------------------------------------------
    def turn_text(self):
        """Every message, in order — one entry per round of codex's own tool loop.

        Matches the Claude path, which joins its assistant blocks with the same
        separator, so a caller cannot tell the runtimes apart by shape."""
        return '\n\n'.join(self.messages)

    def completion_text(self):
        """The LAST message only.

        A tool-free completion is asked for JSON and codex often emits a conversational
        preamble as its own earlier agent_message. Joining them welds prose in front of
        the payload and every downstream json.loads fails on a run that actually
        succeeded. The final message is the answer; the preamble is narration."""
        return self.messages[-1] if self.messages else ''

    def tokens(self):
        """(input, output) — or (None, None) when codex reported nothing.

        reasoning_output_tokens is FOLDED INTO OUTPUT because OpenAI bills it as
        output. Dropping it under-reports real spend, and on a high-effort run the
        gap is not marginal (measured: 1002 reasoning vs 1304 output on one probe).

        cached_input_tokens is deliberately NOT subtracted here: for codex it is a
        SUBSET of input_tokens. It is surfaced separately via cached_input() so the
        pricing seam (llm/pricing.compute_cost_usd) can bill the cached part once
        at the cache-read rate — subtracting here too would double-discount."""
        if not self.usage:
            return None, None
        tin = self.usage.get('input_tokens')
        tout = self.usage.get('output_tokens')
        reasoning = self.usage.get('reasoning_output_tokens') or 0
        if isinstance(tout, int):
            tout = tout + (reasoning if isinstance(reasoning, int) else 0)
        return (tin if isinstance(tin, int) else None, tout if isinstance(tout, int) else None)

    def cached_input(self):
        """cached_input_tokens summed across turns, or None when never reported.

        A SUBSET of input_tokens (codex's own telemetry derives non_cached_input
        from the two) billed at ~1/10 the input rate — dropping it over-reports
        cost ~4-9x on warm turns, so it rides TurnResult.tokens_cached_input."""
        v = self.usage.get('cached_input_tokens')
        return v if isinstance(v, int) else None


# First shell token of a cat/grep/ls-shaped exploration command — codex funnels
# BOTH reading a file and editing the repo through the single run_command tool
# (there is no separate read_file/grep_code the way Claude's chat sandbox has),
# so without this a pure-exploration Codex turn tallies as 100% "action" in the
# local usage report. classify_command below is the disambiguator; it is a CHEAP
# heuristic (first token only, no real shell parsing) good enough to answer "is
# this turn mostly reading or mostly acting" — not a security boundary.
_READ_SHAPED_COMMANDS = frozenset(
    {
        'cat',
        'head',
        'tail',
        'less',
        'more',
        'grep',
        'egrep',
        'fgrep',
        'rg',
        'ag',
        'ls',
        'find',
        'tree',
        'wc',
        'file',
        'pwd',
        'stat',
    }
)

# codex-cli does not exec the model's command directly — every real
# command_execution measured against 0.144.5 arrives shaped
# '/bin/zsh -lc "<script>"' (verified against tests/fixtures/codex/agentic_turn.jsonl).
# A first-token check on the OUTER command would see 'zsh' for every single call and
# classify everything as 'write' — classify_command below peels the wrapper off first.
_SHELL_WRAPPERS = frozenset({'sh', 'bash', 'zsh', 'dash', 'ksh'})


def _first_command_token(command: str) -> str:
    """The first word of the ACTUAL command codex ran — unwrapping a
    `<shell> -c/-lc "<script>"` invocation to look at the script's own first
    word, not the shell that ran it. Falls back to the raw command's first
    token when it isn't shell-wrapped, or to '' when nothing parses."""
    try:
        tokens = shlex.split(command or '')
    except ValueError:
        tokens = (command or '').split()
    if not tokens:
        return ''
    binary = tokens[0].rsplit('/', 1)[-1].lower()
    if binary in _SHELL_WRAPPERS and len(tokens) >= 2:
        script = tokens[-1]
        try:
            inner = shlex.split(script)
        except ValueError:
            inner = script.split()
        tokens = inner
    return tokens[0] if tokens else ''


def classify_command(command: str) -> str:
    """'run_command:read' for a cat/grep/ls-shaped command, else 'run_command:write'.

    First-token-only (after unwrapping the shell, see _first_command_token):
    `cat foo.py | grep bar` classifies on `cat` (the command's own purpose), and
    a chained `cat x && rm y` classifies on `cat` too (a false-negative on the
    write half, not a crash) — this is a reporting label, not a permission
    check. An empty/unparseable command defaults to 'write' (the safer
    under-count for context-gathering)."""
    binary = _first_command_token(command).rsplit('/', 1)[-1].lower()
    return 'run_command:read' if binary in _READ_SHAPED_COMMANDS else 'run_command:write'


def _status_for(itype, item):
    """(bare_tool_name, tool_input_dict) for a tool-ish item.

    The payload MUST be a dict: chat._tool_status_text does .get('path') /
    .get('command') on it, and the tape records it structure-preserving. A bare
    string here would raise inside the status renderer, mid-turn, on a paid run."""
    name = _STATUS_NAMES.get(itype, itype)
    if itype == 'command_execution':
        return name, {'command': str(item.get('command') or '')}
    if itype == 'file_change':
        # codex reports either a single path or a changes[] list depending on the
        # patch shape; surface the first path so the UI can name the file.
        path = item.get('path')
        if not path:
            changes = item.get('changes')
            if isinstance(changes, list) and changes and isinstance(changes[0], dict):
                path = changes[0].get('path')
        return name, {'path': str(path or '')}
    if itype == 'mcp_tool_call':
        args = item.get('arguments')
        # `bare_tool` recovers the CATALOG name when this call was one of varic's own three
        # (Phase 2b): codex reports an MCP tool in its own spelling, and the chat layer's
        # status renderer switches on the bare name — without this, a person watching a
        # sourced codex turn reads plumbing where a Claude turn reads "Asking logs...".
        return stdio_proxy.bare_tool(item.get('tool') or 'mcp_tool_call'), (
            args if isinstance(args, dict) else {}
        )
    return name, {}
