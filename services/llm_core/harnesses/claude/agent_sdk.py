"""Claude Agent SDK driver for LOCAL subscription chat (M7 Phase 2).

Local chat authenticates via the user's Claude subscription (an OAuth token
carried by the bundled `claude` CLI), NOT a metered Anthropic API key. So chat
runs on `claude_agent_sdk` (which wraps the CLI) instead of the raw `anthropic`
Messages SDK.

HARD SANDBOX INVARIANT (M6 CRITICAL): file access goes ONLY through the existing
python `read_file`/`grep_code` in llm/tools.py, wrapped as in-process custom
Agent-SDK tools via `@tool` + an in-process MCP server. ALL tool calls are gated
by a DEFAULT-DENY PreToolUse hook — the SDK invokes a PreToolUse hook for EVERY
tool call regardless of allow/permission rules (claude_agent_sdk/types.py:1811:
`can_use_tool` is NOT invoked for allow-listed tools, so the cap/status/allowlist
must live in a hook, not in `can_use_tool`). The hook allows ONLY the two MCP
tools and denies everything else by default — no reliance on enumerating native
tool names. `setting_sources=[]` so no filesystem `.claude` config re-injects
tools, and `cwd` is confined to the project's repo_path.

The PreToolUse enforcement is split into a PURE, directly unit-testable function
(`evaluate_pretooluse`) so the cap-at-5 + verbatim-deny + status-emit +
default-deny semantics are tested without the SDK and without a re-implementing
fake. The hook callback is a thin async wrapper around it.

The whole SDK interaction is built behind `_runner_factory` (set_runner_factory)
so tests inject a deterministic fake without a live subscription. Chat, extract,
and the rulebook scan all drive this one runner.

Async→sync bridge: the SDK is async; chat_stream/chat_oneshot are sync generators
consumed by FastAPI StreamingResponse. We run the async loop to completion in a
worker thread (so a running event loop in the host process can't conflict),
collecting status callbacks and the final text, then the caller emits the SSE
frames — keeping the byte shapes identical to the legacy anthropic path.
"""

import hashlib
import logging
import math
import os
import time

from ...runtime.scrub import (
    _CLI_SUBPROCESS_ERROR_TYPES,  # noqa: F401  (re-exported: read by the suite)
    _LEAKY_WORDS,  # noqa: F401  (re-exported: read by the suite)
    _LOG_DETAIL_LIMIT,  # noqa: F401  (re-exported: read by the suite)
    _TOKEN_RE,  # noqa: F401  (re-exported: read by the suite)
    log_detail,  # noqa: F401  (re-exported: reached through this module tree-wide)
    sanitize_authored,  # noqa: F401  (re-exported: reached through this module)
    sanitize_error,  # noqa: F401  (re-exported: reached through this module tree-wide)
    scrub_text,  # noqa: F401  (re-exported: reached through this module tree-wide)
)
from . import toolset, turnkit

# ── domain siblings (2026-08-21: 2,736 lines, split under the 500-line ratchet) ─
# RE-EXPORTED, not merely imported. The suite and the rest of the tree reach these
# BY MODULE ATTRIBUTE — `agent_sdk._read_file_tool`, `agent_sdk._WARM_SESSIONS`,
# `agent_sdk.CLAUDE_ONLY_RUN_TURN_PARAMS`, `agent_sdk._EDIT_TOOL` and ~40 more —
# so the surface of this module has to stay identical to the single-file version.
#
# The siblings never import THIS module at module scope (that would be a cycle);
# anything they need from here they reach late-bound through `sdk_ns.sdk`, which
# is also what keeps the suite's patches on `COMPLETION_STALL_S`,
# `_DISCONNECT_TIMEOUT_S`, `_kill_cli_subprocess` and `_start_race_side` visible
# from a sibling — a by-value import would freeze those at import time and leave
# the tests green while pinning nothing.
from .auth import (
    _AUTH_FAILURE_PATTERNS,  # noqa: F401  (re-export)
    _AUTH_REPLY_MAX_CHARS,  # noqa: F401  (re-export)
    AUTH_EXPIRED_MESSAGE,  # noqa: F401  (re-export)
    AUTH_EXPIRED_MESSAGE_CODEX,  # noqa: F401  (re-export)
    AuthExpired,
    NoProjectCredential,  # noqa: F401  (re-export)
    _allow_ambient,  # noqa: F401  (re-export)
    _kill_cli_subprocess,
    _sdk_env,
    detect_auth_failure,  # noqa: F401  (re-export)
    raise_if_auth_failure,
)
from .hedge import (
    _HEDGE_LOSER_JOIN_S,  # noqa: F401  (re-export)
    _HEDGE_OFF_VALUES,  # noqa: F401  (re-export)
    HEDGE_TRIGGER_S,  # noqa: F401  (re-export)
    _hedge_enabled,
    _hedge_key,  # noqa: F401  (re-export)
    _hedge_side_body,  # noqa: F401  (re-export)
    _hedge_trigger_s,  # noqa: F401  (re-export)
    _HedgeRace,  # noqa: F401  (re-export)
    _race_side_body,  # noqa: F401  (re-export)
    _RaceSide,  # noqa: F401  (re-export)
    _reap_race_loser,  # noqa: F401  (re-export)
    _start_race_side,  # noqa: F401  (re-export)
    _warm_hedged_call,
    _warm_shutdown,  # noqa: F401  (re-export)
)
from .permissions import (
    _ALLOWED_TOOLS,  # noqa: F401  (re-export)
    _ALLOWED_TOOLS_WITH_EDIT,  # noqa: F401  (re-export)
    _DIFF_TOOL,  # noqa: F401  (re-export)
    _EDIT_TOOL,  # noqa: F401  (re-export)
    _MCP_SERVER_NAME,  # noqa: F401  (re-export: reached as agent_sdk._MCP_SERVER_NAME)
    _NATIVE_TOOLS_DISABLED,  # noqa: F401  (re-export)
    CLAUDE_ONLY_RUN_TURN_PARAMS,  # noqa: F401  (re-export)
    _Decision,  # noqa: F401  (re-export)
    allowed_tools,  # noqa: F401  (re-export: reached as agent_sdk.allowed_tools)
    evaluate_pretooluse,  # noqa: F401  (re-export)
)
from .result import (
    ModelRefused,
    TurnResult,
    turn_result,  # noqa: F401  (re-export)
    usage_tokens,  # noqa: F401  (re-export)
)
from .select import (
    _accepts_kwarg,  # noqa: F401  (re-export)
    _log_hedge,  # noqa: F401  (re-export)
    _LoggedRunner,  # noqa: F401  (re-export)
    _pick_arg,  # noqa: F401  (re-export)
    get_runner,  # noqa: F401  (re-export)
)
from .status import (
    _MATCH_LINE_RE,  # noqa: F401  (re-export)
    _RESULT_MARKERS,  # noqa: F401  (re-export)
    _TOOL_ARG_CHARS,  # noqa: F401  (re-export)
    _clip,  # noqa: F401  (re-export)
    _diff_result_status,  # noqa: F401  (re-export)
    _emit_result_status,  # noqa: F401  (re-export)
    _log_tool_call,  # noqa: F401  (re-export)
    _outcome_marker,  # noqa: F401  (re-export)
    _pattern_fingerprint,  # noqa: F401  (re-export)
    _tool_result_detail,  # noqa: F401  (re-export)
    _tool_result_status,  # noqa: F401  (re-export)
    thinking_status,  # noqa: F401  (re-export)
)
from .stream import (
    WarmStreamDesync,  # noqa: F401  (re-export)
    _drive_completion,
    _run_coro_blocking,
)
from .tools import (
    _DIFF_NO_CONTEXT,  # noqa: F401  (re-export)
    _DIFF_PATCH_CHARS,  # noqa: F401  (re-export)
    _DIFF_STALE,  # noqa: F401  (re-export)
    _DIFF_TOOL_DESCRIPTION,  # noqa: F401  (re-export)
    _diff_summary_text,  # noqa: F401  (re-export)
    _edit_file_tool,  # noqa: F401  (re-export: reached as agent_sdk._edit_file_tool)
    _get_diff_tool,  # noqa: F401  (re-export: reached as agent_sdk._get_diff_tool)
    _grep_code_tool,  # noqa: F401  (re-export: reached as agent_sdk._grep_code_tool)
    _read_file_tool,  # noqa: F401  (re-export: reached as agent_sdk._read_file_tool)
)
from .warm import (
    _WARM_LOCK,
    _WARM_SESSIONS,  # noqa: F401  (re-export)
    _WARM_STATS,
    WarmCallCancelled,  # noqa: F401  (re-export)
    _build_warm_client,  # noqa: F401  (re-export)
    _transport_alive,  # noqa: F401  (re-export)
    _warm_acquire,
    _warm_evict,
    _WarmSDKSession,  # noqa: F401  (re-export)
    set_warm_client_factory,  # noqa: F401  (re-export)
    warm_stats,  # noqa: F401  (re-export)
)

_log = logging.getLogger('orchestrator.agent_sdk')
# NO-PROGRESS ceiling on the tool-free preview/extract completion — bounds the gap
# since OUTPUT last accumulated (assembled text/thinking chars), never the total
# duration. "Silence ≠ slowness" still holds — an actively-streaming completion can
# run arbitrarily long (the Step-0 spike proved a 180s TOTAL cap killed a live
# generation at exactly 180s). FB-14 added "motion ≠ progress": bookkeeping events
# (init, message_start, pings, the CLI's internal API-retry churn) do NOT re-arm the
# clock — a completion that chats without producing a single output char trips just
# like a mute one. ONLY guards run_completion — run_turn (agentic chat) is
# legitimately long and unbounded.
COMPLETION_STALL_S = 180
# Absolute backstop around the whole completion — pure runaway insurance for the
# retry-after-partial-output churn where each CLI-internal retry streams fresh chars
# and re-arms the stall clock forever (FB-14's 7-min fresh-install hang, scaled up).


def _env_seconds(name: str, default: int, floor: int) -> int:
    """A seconds knob from the env, hardened: garbage falls back to the default and a
    sub-floor value clamps up — a bad export must never kill startup or make every
    completion trip instantly. One WARNING either way."""
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        val = int(raw)
    except ValueError:
        _log.warning('%s=%r is not an integer — using %ds', name, raw, default)
        return default
    if val < floor:
        _log.warning('%s=%r is below the %ds floor — using %ds', name, raw, floor, floor)
        return floor
    return val


def _env_int(name: str, default: int, floor: int) -> int:
    """_env_seconds' hardening semantics for a unitless count knob (garbage →
    default, sub-floor → floor, one WARNING either way)."""
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        val = int(raw)
    except ValueError:
        _log.warning('%s=%r is not an integer — using %d', name, raw, default)
        return default
    if val < floor:
        _log.warning('%s=%r is below the %d floor — using %d', name, raw, floor, floor)
        return floor
    return val


def _env_float(name: str, default: float, floor: float) -> float:
    """_env_seconds' hardening semantics for a knob that may be SUB-SECOND (the
    hedge trigger: production wants 15s, tests want fractions). Garbage → default,
    sub-floor → floor, one WARNING either way.

    float() also accepts 'nan'/'inf', and BOTH slip every ordinary comparison
    (nan < floor is False; inf < floor is False). A NaN timeout makes
    Condition.wait_for() wait out its predicate forever, so a typo'd export would
    SILENTLY disable the knob's whole feature instead of falling back to the
    default. Non-finite is garbage — treat it as such."""
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        val = float(raw)
    except ValueError:
        _log.warning('%s=%r is not a number — using %ss', name, raw, default)
        return default
    if not math.isfinite(val):
        _log.warning('%s=%r is not a finite number — using %ss', name, raw, default)
        return default
    if val < floor:
        _log.warning('%s=%r is below the %ss floor — using %ss', name, raw, floor, floor)
        return floor
    return val


COMPLETION_TOTAL_S = _env_seconds('VARIC_COMPLETION_TOTAL_S', 3600, 60)
_COMPLETION_TRACE_S = 60  # stream-activity trace cadence (one INFO line)

# Wall-clock ceiling for one agentic CHAT turn (run_turn), armed by chat through
# the runner CONSTRUCTOR (the run_turn signature is frozen) — every other
# run_turn consumer (rulebook scan, preview edit turn) constructs without it and
# stays unbounded, byte-identical.
#
# WHY 900s, RE-DERIVED FOR THE CURRENT CAP (2026-08-17). The original number was
# justified against a cap-5 turn — tens of seconds to ~2 minutes on
# opus-with-thinking, so ~10x headroom. The tool-call cap is 40 now, and that
# arithmetic no longer holds: a turn that genuinely uses its budget can run 8x
# longer than the one this was sized for, so 900s is no longer ~10x headroom over a
# healthy turn — on the slowest models it is closer to 2-3x.
#
# It is kept at 900s ANYWAY, deliberately, because the ceiling is a WEDGE detector
# and not a budget: the thing it exists to catch is a CLI that has stopped making
# progress at all (FB-14 — before this the chat turn's only bound was
# _run_coro_blocking's ~65-min join cap, which abandons the thread and leaves the
# subprocess running). A turn still emitting frames at 899s is alive, and killing it
# would be the ceiling doing harm. The honest consequence of the narrower margin is
# that a genuinely slow 40-round turn on a slow model CAN now be cut off where a
# 5-round turn never could — raise `VARIC_CHAT_TURN_CEILING_S` (clamped below the
# join cap) if that is ever observed, rather than assuming the old headroom.
#
# CLAMPED below _run_coro_blocking's join cap (COMPLETION_TOTAL_S + 300): the
# ceiling only tears the subprocess down if it trips while the join is still
# waiting — past the join cap the thread is ABANDONED and nothing kills the CLI,
# which is precisely the failure the ceiling exists to prevent. Clamping to
# COMPLETION_TOTAL_S leaves the +300s margin for bounded teardown.
_CHAT_TURN_CEILING_MAX_S = COMPLETION_TOTAL_S
_raw_chat_ceiling = _env_seconds('VARIC_CHAT_TURN_CEILING_S', 900, 60)
if _raw_chat_ceiling > _CHAT_TURN_CEILING_MAX_S:
    _log.warning(
        'VARIC_CHAT_TURN_CEILING_S=%s exceeds the %ss teardown-safe maximum — clamping',
        _raw_chat_ceiling,
        _CHAT_TURN_CEILING_MAX_S,
    )
CHAT_TURN_CEILING_S = min(_raw_chat_ceiling, _CHAT_TURN_CEILING_MAX_S)


_DISCONNECT_TIMEOUT_S = 30  # teardown bound — a wedged disconnect() may not hold the caller


# ── multimodal query shaping (F12: attach-turn image/file blocks) ────────────
# claude_agent_sdk client.query() accepts `str | AsyncIterable[dict]`. A no-attachment
# turn keeps the bare-string path (unchanged behavior). An attach turn sends the
# AsyncIterable content-block form: one user message whose `content` is a block list
# (leading text block + the turn's attachment blocks). Attachment bytes ride ONLY this
# turn — later turns fold text alone (chat._build_prompt), so nothing re-emits base64.


def _build_user_content(prompt: str, attachment_blocks: list) -> list:
    """content list = leading text block + this turn's attachment blocks (verbatim)."""
    return [{'type': 'text', 'text': prompt}, *attachment_blocks]


def _query_arg(prompt: str, attachment_blocks):
    """The argument for client.query(): the bare `prompt` string when there are no
    attachments; otherwise an async-generator yielding one content-block user message."""
    if not attachment_blocks:
        return prompt
    content = _build_user_content(prompt, attachment_blocks)

    async def _gen():
        yield {
            'type': 'user',
            'message': {'role': 'user', 'content': content},
            'parent_tool_use_id': None,
        }

    return _gen()


# ── injectable seam (tests fake this; no live subscription needed) ───────────

_runner_factory = None


def set_runner_factory(factory) -> None:
    """factory() -> a Runner instance. A Runner exposes:
        run_turn(prompt, system, model, project_root, tool_call_cap,
                 cap_message, on_status, on_delta, oauth_token=None,
                 attachments=None) -> TurnResult
    (attachments: this turn's image/file content-blocks, or None for text-only)

    The default Runner drives the real Claude Agent SDK over the subscription
    token. Tests inject a replay Runner so the suite stays offline."""
    global _runner_factory
    _runner_factory = factory


class _AgentSDKRunner:
    """Drives claude_agent_sdk for one turn. `run_turn` is the agentic chat path
    (custom read_file/grep_code tools, per-turn cap + default-deny PreToolUse
    hook); `run_completion` is the TOOL-FREE path (extract) — one completion, zero
    tools, no hook. Both share `_run_coro_blocking` and the SDK plumbing.

    `effort` (FB-19 round 2) is bound at construction (the frozen signatures
    leave no argument slot — same rule as CodexRunner's `project`), already
    validated against the model's catalog ladder by get_runner. Applied on the
    agentic run_turn path only (chat); the completion paths (extract, preview,
    scan) are constructed without one and stay byte-identical.

    `thinking` (2026-08-10) is bound the same way, already gated on the model's
    'thinking-toggle' catalog capability by get_runner. True → adaptive
    extended thinking on the run_turn options; False → field untouched.

    `turn_ceiling_s` (live chat pipe): wall-clock bound on ONE run_turn's
    receive loop. None = unbounded (every non-chat consumer).

    `tool_results` (live chat pipe): opt-in for the reserved-name
    ('tool_result', {...}) frames on the on_status channel. Off by default so a
    non-chat caller that passes on_status (preview's agent-edit collector) keeps
    its callback stream byte-identical — the widened vocabulary reaches only the
    consumer that understands it (chat's _tool_status_text)."""

    def __init__(self, effort=None, thinking=False, turn_ceiling_s=None, tool_results=False):
        self._effort = effort
        self._thinking = thinking
        self._turn_ceiling_s = turn_ceiling_s
        self._tool_results = tool_results

    def run_turn(
        self,
        prompt,
        system,
        model,
        project_root,
        tool_call_cap,
        cap_message,
        on_status,
        on_delta,
        oauth_token=None,
        attachments=None,
        allow_edits=False,
        diff_context=None,
        read_scope=None,
        tools=None,
        sources=None,
        database=None,
        outputs=None,
    ) -> TurnResult:
        """`allow_edits` (§9c) — register the `edit_file` tool for THIS turn and widen the
        default-deny set to match. Trailing and defaulted False, so every existing caller is
        byte-identical: a read-only turn cannot write, and cannot be made to by a prompt.

        `diff_context` (chat modes slice 3) does the same for `get_diff`: a dict describing
        the stream whose diff this turn may read, or None for every other turn — which is
        every turn that is not a Review, and which therefore has no such tool at all.
        Trailing and defaulted for the same signature-parity reason.

        This runner is the ONLY one that can take it, and a Review turn is refused at the
        door on the other two (chat.assert_mode_runtime) rather than run without the diff
        it is named for — CLAUDE_ONLY_RUN_TURN_PARAMS carries the whole reasoning.

        `read_scope` (refscope.ReadScope, 2026-08-16) points read_file and grep_code at a
        stream's BRANCH instead of the user's working checkout — out of git, no checkout and
        no worktree, so the folder the user is typing in is untouched. None (every non-stream
        turn) keeps the checkout. Claude-only for diff_context's reason.

        `tools` (workflow tool steps, WORKFLOW_PRIMITIVES_PLAN P1) NARROWS the turn to a
        subset of the names `allow_edits`/`diff_context` would otherwise permit — the catalog
        ids a workflow step selected; None is every existing caller unchanged. It narrows ONE
        list, and that list is both the registration and the default-deny gate (see
        `allowed_tools`): a tool left out is denied, not merely unadvertised.

        `sources`, `database` and `outputs` are the turn's `SourcesRuntime`,
        `chat_tool.Databases` and `outputs.Outputs` (OWNED_MCP_CLIENT §D4; GENERAL_CHAT_SPLIT
        Phases 3-4), honoured here as in-process tools (`toolset.register`). All three are
        ORDINARY PARITY: codex honours them over varic's stdio proxy."""
        return _run_coro_blocking(
            lambda: self._run_async(
                prompt,
                system,
                model,
                project_root,
                tool_call_cap,
                cap_message,
                on_status,
                on_delta,
                oauth_token,
                attachments,
                allow_edits,
                diff_context,
                read_scope,
                tools,
                sources,
                database,
                outputs,
            )
        )

    def run_completion(
        self,
        prompt,
        system,
        model,
        oauth_token=None,
        attachments=None,
        on_progress=None,
        auth_mode='subscription',
        # codex's image-drop channel; unused here (this driver sends images).
        *,
        on_status=None,
    ) -> TurnResult:
        """TOOL-FREE single completion (extract + UX-preview). Zero tools registered,
        `extra_args={'tools': ''}` so the model can call nothing, max_turns=1,
        setting_sources=[] — collect only the final assistant text.

        `attachments` (UX preview): this turn's image content-blocks (a reference
        screenshot the model must ground on). The sandbox denies the Read tool, so
        grounding rides as an image block — same path as F12 chat attachments.

        `on_progress(elapsed_s, output_chars)` (FB-14): invoked whenever output content
        ACCUMULATES — the honest-liveness feed the preview scan heartbeat stamps from.
        VARIC_WARM_SDK=1 routes through the resident warm session; off is the cold path.

        `auth_mode` mirrors `_sdk_env`'s: this driver wraps the bundled `claude` CLI,
        so every orchestrator caller is 'subscription' (the api-key path went in Phases
        2-4). Explicit because it gates TTFT hedging (T-201): API-key callers would pay
        for duplicate tokens, so they never hedge."""
        if os.environ.get('VARIC_WARM_SDK') == '1':
            r = self._run_completion_warm(
                prompt, system, model, oauth_token, attachments, on_progress, auth_mode
            )
        else:
            r = self._cold_completion(prompt, system, model, oauth_token, attachments, on_progress)
        raise_if_auth_failure(getattr(r, 'text', '') or '')
        return r

    def _cold_completion(
        self, prompt, system, model, oauth_token, attachments, on_progress
    ) -> TurnResult:
        args = (prompt, system, model, oauth_token, attachments, on_progress)
        return _run_coro_blocking(lambda: self._run_completion_async(*args))

    def _run_completion_warm(
        self, prompt, system, model, oauth_token, attachments, on_progress, auth_mode='subscription'
    ) -> TurnResult:
        key = (model, hashlib.sha256((system or '').encode('utf-8')).hexdigest(), oauth_token or '')
        try:
            session = _warm_acquire(key, system, model, oauth_token)
        except Exception as exc:  # noqa: BLE001 — infra-shaped build/connect failure
            with _WARM_LOCK:
                _WARM_STATS['cold_fallbacks'] += 1
            _log.info('warm session build failed (%s) — falling back cold', type(exc).__name__)
            return self._cold_completion(
                prompt, system, model, oauth_token, attachments, on_progress
            )
        if not _hedge_enabled(auth_mode):
            # Cloud/API-key mode and VARIC_HEDGE=off take the ORIGINAL single-call
            # path — no race thread, no second session, byte-identical behavior.
            try:
                return session.run(prompt, attachments, model, on_progress)
            except Exception as exc:  # noqa: BLE001 — classified below, never wrapped
                return self._after_warm_failure(
                    exc, key, session, prompt, system, model, oauth_token, attachments, on_progress
                )
        result, error, hedge_winner, win_key, win_session = _warm_hedged_call(
            key, session, prompt, system, model, oauth_token, attachments, on_progress
        )
        if error is not None:
            # May re-raise (TimeoutError) or serve the answer cold. Either way the
            # duplicate request ALREADY went out, so the hedge fact is stamped on
            # whatever result comes back — a hedged call that ends cold must not
            # disappear from the per-call record and report itself as un-hedged.
            result = self._after_warm_failure(
                error,
                win_key,
                win_session,
                prompt,
                system,
                model,
                oauth_token,
                attachments,
                on_progress,
            )
        if hedge_winner is not None:
            result.hedged = True
            result.hedge_winner = hedge_winner
        return result

    def _after_warm_failure(
        self, exc, key, session, prompt, system, model, oauth_token, attachments, on_progress
    ) -> TurnResult:
        """The warm path's failure policy, applied to the session that served (or
        tried to serve) the answer. ANY in-flight failure poisons that session:
        unconsumed stream messages would corrupt the next receive on the shared
        subprocess, so it is evicted before anything else."""
        _warm_evict(key, session, type(exc).__name__)
        if isinstance(exc, (AuthExpired, ModelRefused)):
            # A refused credential is not a poisoned session: a cold retry fails identically
            # and doubles the wait before the user hears the fix. Fail fast, like TimeoutError.
            raise exc
        if isinstance(exc, TimeoutError):
            # Stall/ceiling trips re-raise as-is: preview.py special-cases
            # TimeoutError as no-retry, and a cold retry here would stack a
            # second hour-scale attempt under the caller's own retry policy.
            raise exc
        with _WARM_LOCK:
            _WARM_STATS['cold_fallbacks'] += 1
        _log.info(
            'warm query failed (%s) — gen=%d evicted, one cold fallback',
            type(exc).__name__,
            session.generation,
        )
        return self._cold_completion(prompt, system, model, oauth_token, attachments, on_progress)

    async def _run_completion_async(
        self, prompt, system, model, oauth_token=None, attachments=None, on_progress=None
    ) -> TurnResult:
        from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient

        options = ClaudeAgentOptions(
            cli_path=turnkit.cli_path(oauth_token),
            system_prompt=system,  # verbatim TICKET_EXTRACTION_LIST_PROMPT
            model=turnkit.vendor_model(model),
            allowed_tools=[],  # zero custom tools
            setting_sources=[],  # no filesystem .claude re-injection
            permission_mode='default',
            max_turns=1,  # one clean completion, no loop
            env=_sdk_env(oauth_token),  # per-project subscription token (or ambient)
            extra_args={'tools': ''},  # disable ALL built-in tools too
            # FEED for the progress detector (P1 §5 / F1, FB-14): with partials OFF a
            # max_turns=1 tool-free completion emits NOTHING between the early init
            # messages and the ONE final AssistantMessage (78.6s of message-level silence
            # measured on a real active generation), so any single generation longer than
            # the stall window still died — the exact case the detector exists for.
            # StreamEvent content_block_delta partials are what re-arm the clock (FB-14:
            # only their text/thinking CHARS count — bookkeeping events don't). Text
            # assembly below is untouched: StreamEvent matches neither isinstance branch,
            # and the complete AssistantMessage arrives at message end: assembled once.
            include_partial_messages=True,
        )
        import asyncio

        client = ClaudeSDKClient(options=options)

        async def _start():
            # connect + query under ONE stall bound — a wedge during subprocess
            # spawn/connect must trip too (R29: a preview can never silently hang).
            # disconnect() stays OUTSIDE, in the finally, so teardown runs uncancelled.
            await client.connect()
            # No attachments → bare-string (extract). Attach turn (UX preview) → the
            # content-block form carrying this turn's reference-screenshot image blocks.
            await client.query(_query_arg(prompt, attachments))

        try:
            (text, tok_in, tok_out, started, events, out_chars, _sid) = await _drive_completion(
                client, _start, model, on_progress
            )
        finally:
            # Reap even on a connect-phase stall. disconnect() is safe on a half-connected
            # client (it guards on self._query; the SDK's Query.close() handles "start()
            # never called"). BOUNDED (FB-14): a wedged disconnect() may neither hold the
            # caller past _DISCONNECT_TIMEOUT_S nor swallow/replace the in-flight error —
            # on any teardown failure, log and force-kill the CLI subprocess instead.
            try:
                await asyncio.wait_for(client.disconnect(), timeout=_DISCONNECT_TIMEOUT_S)
            except Exception as td_exc:  # noqa: BLE001 — teardown must never mask the real error
                _log.warning(
                    'completion teardown: disconnect() failed or timed out (%s) — '
                    'force-killing the CLI subprocess',
                    type(td_exc).__name__,
                )
                _kill_cli_subprocess(client)
        _log.info(
            'completion done (model=%s): %.0fs, %d events, %d output chars',
            model,
            time.monotonic() - started,
            events,
            out_chars,
        )
        return TurnResult(text, tok_in, tok_out)

    @staticmethod
    def _turn_ceiling_error(model, ceiling, started) -> TimeoutError:
        """Build the ceiling TimeoutError (the receive loop raises it). The finally
        around the loop runs the BOUNDED disconnect and force-kills the CLI
        subprocess if that wedges — the model actually STOPS, unlike
        _run_coro_blocking's abandon-the-thread join cap."""
        _log.warning(
            'chat turn exceeded the total ceiling (model=%s): %.0fs elapsed',
            model,
            time.monotonic() - started,
        )
        return TimeoutError(f'chat turn exceeded the total ceiling ({ceiling:.0f}s)')

    async def _run_async(
        self,
        prompt,
        system,
        model,
        project_root,
        tool_call_cap,
        cap_message,
        on_status,
        on_delta,
        oauth_token=None,
        attachments=None,
        allow_edits=False,
        diff_context=None,
        read_scope=None,
        tools=None,
        sources=None,
        database=None,
        outputs=None,
    ):
        import asyncio

        from claude_agent_sdk import ClaudeSDKClient

        # The gate, the tally and the round assembly are `turnkit.Turn`'s -- shared with the
        # persistent setup session, so the two cannot drift. What stays here is the one-shot
        # client lifecycle: connect, one query, a bounded receive, a bounded teardown.
        turn = turnkit.Turn(tool_call_cap, cap_message, on_status, on_delta, self._tool_results)
        # WHICH TOOLS THIS TURN REGISTERS lives in toolset.py, called by turnkit.options;
        # `allowed` is derived from the same walk as the registration, so the two can never
        # disagree.
        options = turnkit.options(
            turn,
            system=system,
            model=model,
            max_turns=toolset.max_turns(tool_call_cap, sources),  # bounded; see there
            project_root=project_root,
            read_scope=read_scope,
            diff_context=diff_context,
            allow_edits=allow_edits,
            tools=tools,
            sources=sources,
            database=database,
            outputs=outputs,
            oauth_token=oauth_token,
            effort=self._effort,
            thinking=self._thinking,
        )

        # Ceiling clock starts BEFORE connect: a wedged subprocess spawn is
        # exactly the failure the bound exists for. None = unbounded (non-chat).
        ceiling = self._turn_ceiling_s
        started = time.monotonic()

        client = ClaudeSDKClient(options=options)

        async def _start():
            # connect + query under the SAME deadline as the receive loop. Teardown stays in
            # the finally below, so it runs uncancelled.
            await client.connect()
            await client.query(_query_arg(prompt, attachments))

        try:
            if ceiling is not None:
                try:
                    await asyncio.wait_for(_start(), timeout=ceiling)
                except TimeoutError:
                    raise self._turn_ceiling_error(model, ceiling, started) from None
            else:
                await _start()
            # Manual __anext__ under the ceiling (chat has no stall detector on purpose:
            # agentic rounds are legitimately long and item liveness rides on_status).
            it = client.receive_response().__aiter__()
            while True:
                wait = None
                if ceiling is not None:
                    wait = ceiling - (time.monotonic() - started)
                    if wait <= 0:
                        raise self._turn_ceiling_error(model, ceiling, started)
                try:
                    message = await asyncio.wait_for(it.__anext__(), timeout=wait)
                except StopAsyncIteration:
                    break
                except TimeoutError:
                    raise self._turn_ceiling_error(model, ceiling, started) from None
                turn.take(message)
        finally:
            # INSIDE the finally: a turn that raises is precisely the one someone reads the
            # log to understand. Then the BOUNDED teardown (FB-14): a wedged disconnect()
            # may neither hold the caller nor mask the in-flight error -- force-kill instead.
            turn.log_done(model)
            try:
                await asyncio.wait_for(client.disconnect(), timeout=_DISCONNECT_TIMEOUT_S)
            except Exception as td_exc:  # noqa: BLE001 — teardown must never mask the real error
                _log.warning(
                    'turn teardown: disconnect() failed or timed out (%s) — '
                    'force-killing the CLI subprocess',
                    type(td_exc).__name__,
                )
                _kill_cli_subprocess(client)

        return turn.result()
