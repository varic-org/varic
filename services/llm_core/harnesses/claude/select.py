"""Which runner drives this model, and the [llm] transparency wrapper around it.

Split out of agent_sdk.py (500-line file-size ratchet). `get_runner` dispatches on
the model's catalog dialect (claude / codex); `_LoggedRunner` wraps
whatever comes back so every exchange — real SDK driver or test fake — emits the
'[llm] ' lines.

`_runner_factory` and `set_runner_factory` deliberately did NOT come along: the
suite both SETS it (agent_sdk.set_runner_factory, ~90 call sites) and READS it
(test_chat_branch_scope_untouched.py calls `agent_sdk_mod._runner_factory()`
directly), so
the live binding has to stay on agent_sdk. `get_runner` reaches it through `sdk`
at call time for the same reason it reaches `_AgentSDKRunner` that way — the class
stays in agent_sdk.py (a single 674-line unit, not a seam to split).
"""

import inspect

from ...runtime import llm_log
from .ns import sdk


def _pick_arg(args, kwargs, name, idx, default=None):
    if name in kwargs:
        return kwargs[name]
    return args[idx] if len(args) > idx else default


def _accepts_kwarg(fn, name) -> bool:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return True
    if name in params:
        return True
    return any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())


class _LoggedRunner:
    """The [llm] transparency seam (R34): wraps ANY runner — the real SDK driver or a
    test fake — so every model exchange (chat turns, extractions, twin/draw/gate
    completions) emits the '[llm] ' log lines regardless of which implementation
    serves it. Accepts and STRIPS the `purpose` kwarg before delegating, so existing
    runner fakes (which don't know it) keep working unchanged. Hooks `on_progress`
    (when the caller supplied one) to emit the throttled '…' progress line; the hook
    is dropped (not injected) for runners whose run_completion can't take the kwarg."""

    def __init__(self, inner):
        self._inner = inner

    def run_turn(self, *args, purpose='chat', **kwargs):
        # (prompt, system, model, project_root, tool_call_cap, cap_message,
        #  on_status, on_delta, oauth_token=None, attachments=None)
        ex = llm_log.Exchange(
            purpose,
            _pick_arg(args, kwargs, 'model', 2),
            _pick_arg(args, kwargs, 'prompt', 0),
            _pick_arg(args, kwargs, 'attachments', 9),
        )
        try:
            result = self._inner.run_turn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 — logged, then re-raised untouched
            ex.failed(exc)
            raise
        ex.ok(result.text)
        return result

    def run_completion(self, *args, purpose='chat', **kwargs):
        # (prompt, system, model, oauth_token=None, attachments=None, on_progress=None,
        #  auth_mode='subscription', *, on_status=None)
        ex = llm_log.Exchange(
            purpose,
            _pick_arg(args, kwargs, 'model', 2),
            _pick_arg(args, kwargs, 'prompt', 0),
            _pick_arg(args, kwargs, 'attachments', 4),
        )
        supplied = kwargs.get('on_progress')
        if supplied is None:
            # An explicit on_progress=None must not reach a runner without the kwarg —
            # dropping it is behavior-identical (None is the default everywhere).
            kwargs = {k: v for k, v in kwargs.items() if k != 'on_progress'}
        elif _accepts_kwarg(self._inner.run_completion, 'on_progress'):

            def _hooked(elapsed_s, chars, _orig=supplied, _ex=ex):
                _ex.progress(elapsed_s, chars)
                _orig(elapsed_s, chars)

            kwargs = {**kwargs, 'on_progress': _hooked}
        else:  # older fake without the kwarg — never break the call over logging
            kwargs = {k: v for k, v in kwargs.items() if k != 'on_progress'}
        # THE SAME SHIM FOR on_status, and it is not symmetry for its own sake. C4 added
        # this kwarg (the CLI drivers' image-drop notice); a runner without it raised
        # TypeError, which `preview_core.snapshot_edit_prompt.generate_ops` swallows
        # into `return []` — so the user read "couldn't apply — say it differently",
        # a wrong answer rather than an error. Nothing is hooked on the way through:
        # the seam logs model exchanges, and a dropped-image notice is the runner's
        # sentence to make, not this layer's.
        if kwargs.get('on_status') is None or not _accepts_kwarg(
            self._inner.run_completion, 'on_status'
        ):
            kwargs = {k: v for k, v in kwargs.items() if k != 'on_status'}
        try:
            result = self._inner.run_completion(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 — logged, then re-raised untouched
            ex.failed(exc)
            raise
        ex.ok(result.text)
        _log_hedge(ex, result)
        return result


def _log_hedge(ex, result) -> None:
    """Record the per-call HEDGE fact on the [llm] transparency record (T-201).

    The bool itself always rides on `TurnResult.hedged` for programmatic
    consumers; this adds one human-readable line to the same '[llm] ' stream the
    desktop Debug drawer sources — emitted ONLY when a hedge actually fired, so an
    un-hedged call's record is byte-identical to before. The line carries the race
    outcome and nothing else: no prompt, no token, no argv, no stream content, so
    the sanitize invariants hold by construction. Best-effort, exactly like every
    other emission in llm_log — logging may never break a completion."""
    try:
        if not getattr(result, 'hedged', False):
            return
        # llm_log's emitter (its prefix + per-line lock + stream contract) rather
        # than a second printer — the module itself is deliberately untouched.
        llm_log._emit(
            [
                f'↯ #{ex.id} {ex.purpose} · hedged · '
                f'winner={getattr(result, "hedge_winner", None) or "?"}'
            ]
        )
    except Exception:  # noqa: BLE001 — the log may never break the call
        pass


def get_runner(
    project=None, model=None, effort=None, thinking=False, turn_ceiling_s=None, tool_results=False
):
    """Dispatch on the MODEL's dialect (catalog data, dialect_for): a codex model
    gets a CodexRunner bound to `project` (its codex_auth credential); a claude
    model — including no model at all — keeps today's _AgentSDKRunner, so a
    zero-argument call is byte-identical to before this parameter existed.

    `effort` (FB-19 round 2) rides the runner's CONSTRUCTOR, never run_turn —
    the run_turn/run_completion signatures are frozen (positional parity with
    _LoggedRunner/_pick_arg/tape), and __init__ is the one seam `project`
    already uses for exactly this reason. It is gated HERE against the model's
    own catalog ladder (silent-degrade for off-ladder/unknown/ladderless, the
    runner-side contract), so a constructed runner only ever carries a value
    its model accepts.

    `thinking` (extended-thinking toggle, 2026-08-10) rides the constructor the
    same way, gated HERE on the model's 'thinking-toggle' catalog capability —
    silent-degrade to off for non-capable models (codex rows never carry the
    capability, so CodexRunner never sees it). On → the SDK's adaptive thinking
    config on the run_turn options; off/absent → the request is byte-identical.

    `turn_ceiling_s` (live chat pipe, 2026-08-15) rides the constructor for the
    same frozen-signature reason: a wall-clock ceiling on ONE run_turn. None
    (the default) is unbounded — every non-chat consumer (rulebook scan,
    preview edit) stays byte-identical. Chat passes CHAT_TURN_CEILING_S.

    `tool_results` (live chat pipe): opt-in for the reserved-name
    ('tool_result', …) on_status frames — chat only, so preview's agent-edit
    on_status collector keeps a byte-identical stream. Forwarded to BOTH
    dialects since D3 (`docs/private/PROVIDER_PARITY_PLAN.md`), but it does not mean the
    same amount on each: codex has no tool-result access (statuses only), so there
    the flag gates exactly one frame — the `cap_notice` its runaway stop emits. What it must never mean anywhere is "reserved chat names leak
    into a non-chat collector", which is why it is a flag and not an
    `on_status is not None` test.

    ANY OTHER DIALECT RAISES. It used to fall through the else onto the Claude
    Agent SDK, which meant a third cataloged dialect would execute on Anthropic's
    runner using the project's Anthropic credential and report success — the
    wrong-vendor shape this whole seam exists to make impossible, arriving
    silently. `pi` and `endpoint` are cataloged and have no runner here (Gemini and a
    project's own server run through Varic's own HTTP tool loop instead). Refusing by name is the same lookup-or-fail discipline the runner's own
    runtime seam uses.

    The injected _runner_factory ALWAYS wins and NEVER dispatches: tests keep
    their deterministic fake regardless of model. Tape + _LoggedRunner wraps
    apply to every path, unchanged."""
    if sdk._runner_factory is not None:
        inner = sdk._runner_factory()
    else:
        from ...catalog import model_catalog_gen as _catalog

        if effort and effort not in _catalog.reasoning_levels(model or ''):
            effort = None
        if thinking and 'thinking-toggle' not in _catalog.capabilities(model or ''):
            thinking = False
        dialect = _catalog.dialect_for(model) if model else 'claude'
        if dialect == 'codex':
            from ..codex.runner import CodexRunner

            inner = CodexRunner(
                project,
                effort=effort,
                turn_ceiling_s=turn_ceiling_s,
                tool_results=tool_results,
            )
        elif dialect == 'claude':
            inner = sdk._AgentSDKRunner(
                effort=effort,
                thinking=thinking,
                turn_ceiling_s=turn_ceiling_s,
                tool_results=tool_results,
            )
        else:
            raise ValueError(
                f'no orchestrator runner for the {dialect!r} dialect '
                f'(model {model!r}). Ticket runs execute it through the runner; '
                f'this path has no adapter and must not silently borrow the '
                f"Claude SDK — that would run one vendor on another's credential."
            )
    # Tapes (Slice 5, QM_SLICE_5_TAPES.md): env-gated record/shadow/serve wrap —
    # a no-op without VARIC_TAPE_MODE, so the default path is unchanged.
    from ...runtime import tape as _tape

    inner = _tape.wrap_if_enabled(inner)
    return _LoggedRunner(inner)
