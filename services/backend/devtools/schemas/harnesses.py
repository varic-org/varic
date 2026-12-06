"""User-configurable model bundles and the model catalog they pick from.

Moved verbatim out of devtools/api/__init__.py; re-exported from devtools.schemas.
"""

from ninja import Schema


class ModelCatalogEntryOut(Schema):
    id: str
    name: str
    # Additive (2026-08-05) — what the model picker needs to group and gate the
    # list. Defaulted so an older UI reading only {id, name} is unaffected.
    provider: str = ''
    # 'claude' | 'codex' | 'pi' | 'endpoint' — which CLI executes it. Shown as a quiet
    # caption; never a thing the user chooses.
    runtime: str = 'claude'
    # e.g. ['images', 'fast-mode'].
    capabilities: list[str] = []
    # The model's per-call effort ladder, weakest→strongest, exactly as its
    # runtime flag accepts the values (codex gpt-5.6, live-proven 2026-08-10:
    # none/low/medium/high/xhigh/max). [] = no runtime knob exists — the picker
    # draws no thinking row (FB-19 replaced the boolean 'reasoning-effort'
    # capability with this list).
    reasoning_levels: list[str] = []
    # Additive (2026-08-08) — the LEGACY short names ('opus', 'haiku') that
    # workflow agent nodes were saved with before they stored real catalog ids.
    # Shipped so the builder can render a stored 'opus' as "Opus 4.8" from live
    # data instead of a hand-copied map that silently rots when an id changes.
    aliases: list[str] = []
    # Additive (2026-08-09) — 'cheap' | 'mid' | 'best' | 'frontier'. Lets the UI
    # describe a vendor's crew from the catalog instead of a second copy of the
    # tier table in TypeScript that rots when a model is added. Defaulted, so an
    # older UI reading only {id, name} is unaffected.
    tier: str = ''
    # Additive (2026-08-10) — picker detail pane. context_window feeds the meta
    # line ("200k context"; 0 = unknown, no line); default_reasoning_level feeds
    # the "({Provider} default)" Reasoning-card marker ('' = no marker).
    context_window: int = 0
    default_reasoning_level: str = ''
    # Additive (2026-10-23) — a My model row's server: 'team' for the team's (through Varic),
    # '' for this computer's or the project's own. The picker labels the row by it.
    source: str = ''


class HarnessOut(Schema):
    id: str
    name: str
    description: str = ''
    is_builtin: bool
    worker_model: str
    review_model: str
    # Per-slot reasoning effort (FB-19). None = unset (the model's own default);
    # only ever a value from the slot model's catalog reasoning_levels.
    worker_effort: str | None = None
    review_effort: str | None = None
    premap_enabled: bool
    arch_review_enabled: bool
    agent_models: dict[str, str] = {}
    # Additive (2026-08-09) — see the orchestrator mirror. `provider` is set only
    # on the vendor built-ins; `listed` is False for the legacy tier harnesses
    # (still resolvable so old projects keep working) and for quick_fix.
    provider: str = ''
    listed: bool = True
    # A TEAM harness: its workspace's, seen and changed by every member (`harness/scope.py`).
    team: bool = False


class HarnessListOut(Schema):
    harnesses: list[HarnessOut]
    models: list[ModelCatalogEntryOut]
    # The `runtime` values a chat turn runs on this server for this project
    # (`api.chat_modes.chat_runtimes`). The chat picker offers a row only when its runtime
    # is in here, so it never offers one the stream route refuses.
    chat_runtimes: list[str]
    # The subset of those whose chat turn applies the effort a send carries
    # (`api.chat_modes.chat_effort_runtimes`). A laddered row outside it draws no dial.
    chat_effort_runtimes: list[str]
    # The `runtime` values a workflow agent step runs on this server
    # (`api.chat_modes.agent_runtimes`): the step's picker offers a row only when its runtime
    # is in here, and a gateway (named by its own id) only where steps are switched on for it.
    agent_runtimes: list[str]
    # The model a send that names none runs on for this project — what the picker's
    # "Project default" row shows (`api.chat_modes.chat_default_model`). '' before a
    # project exists, and when nothing the project has connected can answer.
    chat_default_model: str = ''
    # False when the project chose no AI (R577): its "Project default" is refused with
    # NO_AI, while a model picked by name still runs. False before a project exists.
    ai_chosen: bool = False
    # Which step each provider's acting key comes from: 'project', 'workspace' (on the desktop,
    # "just me, on this computer") or 'team' (the hosted workspace's, through its pass).
    key_sources: dict[str, str] = {}
    # The hosted workspace whose team pass this computer holds; null off the desktop.
    team_workspace: dict | None = None


class HarnessCreate(Schema):
    name: str
    description: str = ''
    worker_model: str
    review_model: str
    # '' and None both mean "no effort set" — the UI sends '' when the picked
    # model has no thinking levels, which must clear a previously stored value.
    worker_effort: str | None = None
    review_effort: str | None = None
    premap_enabled: bool = False
    arch_review_enabled: bool = False
    agent_models: dict[str, str] = {}
    # Makes a TEAM harness of that workspace (any member; the Varic server only). None: the
    # caller's own.
    workspace_id: int | None = None


class HarnessUpdate(Schema):
    name: str | None = None
    description: str | None = None
    worker_model: str | None = None
    review_model: str | None = None
    # None = field not being updated (PUT partial); '' = clear the effort.
    worker_effort: str | None = None
    review_effort: str | None = None
    premap_enabled: bool | None = None
    arch_review_enabled: bool | None = None
    agent_models: dict[str, str] | None = None
