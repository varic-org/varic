"""The runtime seam (Slice 1, docs/private/QM_SLICE_1_RUNTIME_SEAM.md).

One interface between the runner's stages and whatever agent CLI executes them.
Shape ported from yc-software/qm src/harness/harness.ts (MIT): a runtime DECLARES
its capabilities on a frozen profile and callers ask the profile — nobody branches
on a runtime id (the D7 invariant in docs/private/MULTI_RUNTIME_HARNESS_PLAN.md). Optional
behaviour is an absent capability, never a stub that raises.

Resolution rules (ported from qm's harness-router): an EXPLICITLY requested
runtime that isn't registered raises — the caller asked for something specific
and must hear "no". An inherited/None request falls back to the default —
a misconfigured default must not break runs. Two failure modes, two causes.

Pure stdlib. The runner is imported both as a package (`runner.main`) and flat
(`import main` from services/runner/), so this module has no sibling imports.
"""

import dataclasses


@dataclasses.dataclass(frozen=True)
class RuntimeProfile:
    """Static, declarative description of one runtime adapter.

    capabilities is an open vocabulary; current values:
      'tool-restriction'  — the CLI can restrict/disable its built-in tools per call
      'cost-reporting'    — the terminal event carries a dollar cost
      'images'            — the CLI accepts image input headlessly
      'reasoning-effort'  — a per-call reasoning-effort ladder exists
      'fast-mode'         — a faster-output mode exists for supported models
      'llm-proxy'         — the CLI can be pointed at another base URL, so a box job reaches
                            its model through Varic's proxy with a job token (R435)
      'stdin-prompt'      — with no prompt argument the CLI reads the prompt from stdin
    Unknown queries return False rather than raising — callers may probe freely.

    A DECLARATION IS A PROMISE THE DISPATCHER COLLECTS. `main.run_model` calls
    `require_capability` before honouring a `tools=` restriction, so a profile that
    claims a capability its adapter does not implement fails loudly on the first
    call instead of degrading on one dialect. Declare nothing you have not wired."""

    id: str
    control_transport: str  # 'cli-stream-json' | 'http' | 'cli-jsonl'
    capabilities: frozenset = frozenset()

    def can(self, capability: str) -> bool:
        return capability in self.capabilities


class RuntimeCapabilityMissing(RuntimeError):
    """A caller asked a runtime to honour behaviour its profile does not declare.

    Raised at DISPATCH, before the child is spawned. The point is the failure mode:
    for a year `can()` had exactly one production consumer (mark_assets), so a
    profile could declare `tool-restriction` it did not implement and the only
    symptom was a "read-only" stage quietly holding write + shell on that dialect
    (the B1/B2 incident). A declaration nobody asks is documentation; a declaration
    the dispatcher asks is a contract, and a contract that is broken must be LOUD.
    """


def require_capability(profile, capability: str, *, request: str) -> None:
    """Refuse, by name, when `request` needs a capability `profile` does not declare.

    The refusal names the runtime, the capability and what the caller was trying to
    do, because the alternative — dropping the argument — is a silent behaviour
    change on one dialect only, which is exactly how thirty divergences accumulated
    under a green suite."""
    if profile.can(capability):
        return
    raise RuntimeCapabilityMissing(
        f'the {profile.id!r} runtime does not declare {capability!r}, so {request} '
        f'cannot be honoured on it (declared: {sorted(profile.capabilities)}). '
        f'Implement it in the adapter and declare it on the profile, or refuse the '
        f'stage for this dialect — never drop the argument.'
    )


@dataclasses.dataclass
class RuntimeResult:
    """What every runtime returns from run(). `lines` is the raw output exactly as
    streamed/captured — existing parse helpers keep working on it unchanged; the
    typed fields are the seam's contract for new callers (adapters #2/#3).

    cost_usd is None when the runtime doesn't report dollars (a legitimate state:
    subscription runs, and the Codex dialect never reports cost — the seam derives
    it from tokens x catalog pricing once Slice 3 pricing lands)."""

    lines: list
    exit_code: int
    usage: dict = dataclasses.field(default_factory=dict)
    turns: int = None
    cost_usd: float = None
    status: str = 'ok'  # 'ok' | 'error'
    error_kind: str = ''  # '' | 'infra' | 'agent' | 'auth' | 'timeout' | 'context'
    error_message: str = ''

    @property
    def text(self) -> str:
        return ''.join(self.lines)


_REGISTRY = {}
DEFAULT_RUNTIME_ID = 'claude'


def register_runtime(runtime) -> None:
    _REGISTRY[runtime.profile.id] = runtime


def get_runtime(runtime_id: str = None):
    """Resolve a runtime. Explicit-unknown raises; None inherits the default."""
    if runtime_id:
        rt = _REGISTRY.get(runtime_id)
        if rt is None:
            raise KeyError(
                f'runtime {runtime_id!r} is not available (registered: {sorted(_REGISTRY)})'
            )
        return rt
    return _REGISTRY[DEFAULT_RUNTIME_ID]


def registered_runtimes() -> list:
    return sorted(_REGISTRY)


def explain_no_text(runtime, lines) -> str:
    """Why a run that printed output has no assistant prose, when its own stream says:
    the failure the runtime reads off it, else the runtime's `explain_no_text` if it has
    one (optional, like any capability). '' means nobody can tell from the stream, and a
    caller may still treat the raw output as text."""
    lines = lines or []
    failure = runtime.classify_stream_failure(lines)[1]
    if failure:
        return failure
    explain = getattr(runtime, 'explain_no_text', None)
    return explain(lines) if explain else ''
