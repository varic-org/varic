"""The parts of one agentic turn that do not care how long the client lives.

Lifted out of `agent_sdk._run_async` so the one-shot runner (connect, one query,
disconnect) and the persistent session (`session.py`: one client, a query per message)
gate, tally and assemble a turn identically. What stays in each caller is only its own
client lifecycle.

`Turn` is the per-turn state: the default-deny PreToolUse gate (`hook`), the allowed-call
tally, the frame clock behind "Thought for <n>s", and the assembled rounds. A session keeps
ONE `Turn` for the life of its client -- the hook is registered once at connect -- and
`reset`s it before every message, so each message gets its own cap and its own tally.
"""

import logging
import shutil
import time

from ...catalog.model_catalog_gen import vendor_model
from . import toolset
from .auth import ApiKey, _sdk_env
from .permissions import _NATIVE_TOOLS_DISABLED, evaluate_pretooluse
from .result import raise_if_errored, turn_result, usage_tokens
from .status import thinking_status

_log = logging.getLogger('orchestrator.agent_sdk')


def _decision(allow, reason=None):
    out = {'hookEventName': 'PreToolUse', 'permissionDecision': 'allow' if allow else 'deny'}
    if reason:
        out['permissionDecisionReason'] = reason
    return {'hookSpecificOutput': out}


class Turn:
    """One turn's gate and tally. `tool_results` opts in to the reserved-name
    ('tool_result', ...) frames on `on_status` -- chat only, so a non-chat collector keeps a
    byte-identical callback stream."""

    def __init__(
        self,
        tool_call_cap,
        cap_message,
        on_status,
        on_delta,
        tool_results=False,
        on_round=None,
        on_tool=None,
    ):
        self.cap_message = cap_message
        self.on_status = on_status
        self.on_delta = on_delta
        # `on_tool(tool_use_id)` as a call is let through, `on_round(text, tool_use_ids)` per
        # message: the CLI delivers a message only after its tools ran, and these let a caller
        # put its words back in front of what they did.
        self.on_round = on_round
        self.on_tool = on_tool
        self._results = bool(tool_results and on_status is not None)
        self.allowed = []
        self.source_names = {}
        self.sources = None
        #: A metered key rather than a subscription: which auth copy a rejection gets.
        self.api_key = False
        self.reset(tool_call_cap)

    def reset(self, tool_call_cap) -> None:
        self.cap = tool_call_cap
        self.state = {'count': 0}
        # {bare_tool_name: count}, tallied only for calls the hook actually ALLOWS.
        self.tool_calls: dict[str, int] = {}
        self.pieces: list = []
        self.tokens = (None, None, None)
        #: The CLI's name for an API error this turn hit (`AssistantMessage.error`).
        self.cli_error = None
        # The structured cap notice fires at most ONCE per turn.
        self.cap_notified = False
        # The moment of the LAST emitted frame -- what 'Thought for <n>s' measures against.
        self.last_frame = time.monotonic()

    def bind(self, allowed, source_names, sources) -> None:
        """What `toolset.register` derived: the allowlist and the source-call names."""
        self.allowed, self.source_names, self.sources = allowed, source_names, sources

    @property
    def result_cb(self):
        """After a tool RUNS, its compact outcome line rides `on_status` as 'tool_result'."""
        return self._on_tool_result if self._results else None

    def _on_tool_result(self, status_text, detail, tool):
        self.last_frame = time.monotonic()
        self.on_status('tool_result', {'text': status_text, 'detail': detail, 'tool': tool})

    async def hook(self, hook_input, tool_use_id, context):  # noqa: ARG002
        """Fires for EVERY tool call: default-deny gate + cap + status. The decision is the
        pure `evaluate_pretooluse`; this translates it into the SDK's shape."""
        tool_name = (hook_input or {}).get('tool_name', '')
        if tool_name in self.source_names:
            # A SOURCE call, by membership: the runtime counts and caps its own calls.
            withdrawn = self.sources.withdrawn(self.source_names[tool_name])
            if not withdrawn and self.on_tool is not None:
                self.on_tool(tool_use_id)
            return _decision(not withdrawn, withdrawn or None)
        decision = evaluate_pretooluse(
            tool_name, self.state, self.cap, self.cap_message, allowed=self.allowed
        )
        if decision.allow:
            if self.on_tool is not None:
                self.on_tool(tool_use_id)
            if decision.status_name is not None:
                name = decision.status_name
                self.tool_calls[name] = self.tool_calls.get(name, 0) + 1
                if self.on_status is not None:
                    self.last_frame = time.monotonic()
                    self.on_status(name, (hook_input or {}).get('tool_input', {}) or {})
            return _decision(True)
        _log.info(
            'tool %s DENIED after %d call(s): %s',
            tool_name or '?',
            self.state.get('count', 0),
            decision.reason,
        )
        if decision.reason == self.cap_message and self._results and not self.cap_notified:
            self.cap_notified = True
            self.last_frame = time.monotonic()
            self.on_status('cap_notice', {'cap': self.cap})
        return _decision(False, decision.reason)

    def take(self, message) -> None:
        """Fold one streamed message into the turn. ONE entry per AssistantMessage: blocks
        inside a message are one contiguous prose run, separate messages are separate rounds
        of the tool loop and join with '\\n\\n' in the result."""
        from claude_agent_sdk import (
            AssistantMessage,
            ResultMessage,
            TextBlock,
            ThinkingBlock,
            ToolUseBlock,
        )

        if isinstance(message, ResultMessage):
            self.tokens = usage_tokens(getattr(message, 'usage', None))
            raise_if_errored(message, self.cli_error, self.api_key)
            return
        if not isinstance(message, AssistantMessage):
            return
        if message.error:
            # The API's refusal, as text: never a round, never streamed (`raise_if_errored`).
            self.cli_error = message.error
            return
        thought_elapsed = time.monotonic() - self.last_frame
        said, thinking_texts, thought, tool_ids = [], [], False, []
        for block in message.content:
            if isinstance(block, TextBlock) and block.text:
                said.append(block.text)
            elif isinstance(block, ToolUseBlock):
                tool_ids.append(block.id)
            elif isinstance(block, ThinkingBlock):
                # At most one 'thinking' liveness status per message, so the pill does not
                # flicker; the content ships only on the chat pipe, as a resolved step.
                if not thought and self.on_status is not None:
                    thought = True
                    self.on_status('thinking', {})
                text = getattr(block, 'thinking', '') or ''
                if text:
                    thinking_texts.append(text)
        if thinking_texts and self._results:
            self.last_frame = time.monotonic()
            self.on_status(
                'thinking_done',
                {'text': thinking_status(thought_elapsed), 'detail': '\n\n'.join(thinking_texts)},
            )
        if said:
            round_text = ''.join(said)
            self.pieces.append(round_text)
            if self.on_delta is not None:
                self.last_frame = time.monotonic()
                self.on_delta(round_text)
        if self.on_round is not None and (said or tool_ids):
            self.on_round(''.join(said), tool_ids)

    def log_done(self, model) -> None:
        _log.info(
            'turn done (model=%s): %d tool call(s) %s, %d answer chars',
            model,
            sum(self.tool_calls.values()),
            self.tool_calls or '{}',
            len('\n\n'.join(self.pieces)),
        )

    def result(self):
        return turn_result(self.pieces, *self.tokens, self.tool_calls)


def cli_path(oauth_token):
    """The claude the SDK runs: a box's pinned CLI, else the `claude` on PATH. Never None —
    with its `_bundled` copy dropped at install, the SDK would fall back to whatever claude
    lives in ~/.local/bin and the like; a bare `claude` that is not on PATH fails loudly."""
    return getattr(oauth_token, 'cli_path', '') or shutil.which('claude') or 'claude'


def options(
    turn,
    *,
    system,
    model,
    max_turns,
    project_root=None,
    read_scope=None,
    diff_context=None,
    allow_edits=False,
    tools=None,
    sources=None,
    database=None,
    outputs=None,
    oauth_token=None,
    effort=None,
    thinking=False,
):
    """The agentic turn's `ClaudeAgentOptions`: the in-process MCP servers `toolset.register`
    builds (bound to `turn`), the authoritative default-deny PreToolUse hook, and every
    built-in tool disabled. Registration lives HERE, beside `mcp_servers=`, so the guard in
    test_no_vendor_mcp_client can see the servers are the SDK factory's."""
    from claude_agent_sdk import (
        ClaudeAgentOptions,
        HookMatcher,
        ThinkingConfigAdaptive,
        create_sdk_mcp_server,
        tool,
    )

    servers, allowed, source_names = toolset.register(
        tool,
        create_sdk_mcp_server,
        project_root,
        turn.result_cb,
        read_scope,
        diff_context,
        allow_edits=allow_edits,
        tools=tools,
        sources=sources,
        database=database,
        outputs=outputs,
    )
    turn.bind(allowed, source_names, sources)
    turn.api_key = isinstance(oauth_token, ApiKey)
    return ClaudeAgentOptions(
        cli_path=cli_path(oauth_token),
        system_prompt=system,
        model=vendor_model(model),
        mcp_servers=servers,
        allowed_tools=allowed,  # MCP tools skip the interactive prompt...
        disallowed_tools=_NATIVE_TOOLS_DISABLED,
        setting_sources=[],  # no filesystem .claude config re-injection
        cwd=project_root or None,
        # ...but the hook is the AUTHORITATIVE gate: matcher=None matches every call.
        hooks={'PreToolUse': [HookMatcher(matcher=None, hooks=[turn.hook])]},
        permission_mode='default',
        max_turns=max_turns,
        env=_sdk_env(oauth_token),
        # `--tools ""` disables ALL built-in tools (Read/Grep/Bash/... AND ToolSearch), which
        # would otherwise gate the MCP tools behind a discovery step the hook blocks.
        extra_args={'tools': ''},
        # Passed only when armed, so an unset selector leaves the request byte-identical.
        **({'effort': effort} if effort else {}),
        **({'thinking': ThinkingConfigAdaptive(type='adaptive')} if thinking else {}),
    )
