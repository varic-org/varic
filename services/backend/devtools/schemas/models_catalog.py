"""The model catalog every picker draws (`GET /models/`); re-exported from devtools.schemas."""

from ninja import Schema


class ModelCatalogEntryOut(Schema):
    id: str
    name: str
    provider: str = ''
    # 'claude' | 'codex' | 'pi' | 'endpoint' — which CLI executes it. Shown as a quiet
    # caption; never a thing the user chooses.
    runtime: str = 'claude'
    # e.g. ['images', 'fast-mode'].
    capabilities: list[str] = []
    # The model's per-call effort ladder, weakest→strongest, exactly as its runtime flag
    # accepts the values. [] = no runtime knob: the picker draws no thinking row.
    reasoning_levels: list[str] = []
    # Short names ('opus', 'haiku') a stored workflow step may carry for this model.
    aliases: list[str] = []
    # 'cheap' | 'mid' | 'best' | 'frontier': the model's slot in its vendor's line-up.
    tier: str = ''
    # The picker's detail pane: the context line (0 = unknown) and the vendor's own
    # reasoning level ('' = none).
    context_window: int = 0
    default_reasoning_level: str = ''


class ModelListOut(Schema):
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
    # The model this scope's pickers open on (`ai_model.of`): the project's, else its
    # workspace's; '' before a project exists and when none is chosen.
    model: str = ''
    # What a chat send that names no model runs on (`api.chat_modes.chat_default_model`):
    # `model` when chat answers on it here, else its provider's cheapest that does; ''.
    chat_default_model: str = ''
    # False when no model is chosen (R577): a send naming none is refused with NO_AI, while
    # a model picked by name still runs.
    ai_chosen: bool = False
    # Which step each provider's acting key comes from: 'project' or 'workspace'.
    key_sources: dict[str, str] = {}
