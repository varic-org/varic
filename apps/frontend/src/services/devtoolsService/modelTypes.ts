// `GET /api/devtools/models/`: the catalog rows a scope may pick, and the model its pickers open on.
export interface ModelEntry {
  id: string
  name: string
  provider?: string
  /** 'claude' | 'codex' | 'pi' | 'endpoint' — which CLI runs it. Caption only. */
  runtime?: string
  capabilities?: string[]
  /** The model's own effort ladder, weakest → strongest (codex:
      low/medium/high/xhigh). Empty/absent = no runtime effort knob → the
      picker draws no thinking row. */
  reasoning_levels?: string[]
  /** Tokens (picker detail meta line, "200k context"). 0/absent = unknown. */
  context_window?: number
  /** The level the model runs on when nothing is armed — the picker's
      "({Provider} default)" Reasoning-card marker. ''/absent = no marker. */
  default_reasoning_level?: string
  /** Short names ('opus', 'haiku') workflow nodes may be saved with. Lets the builder
      label a stored alias without a hand-copied map. */
  aliases?: string[]
  /** 'cheap' | 'mid' | 'best' | 'frontier'. Lets the UI say what a vendor's crew
      is made of by reading the catalog, instead of a second copy of the tier table. */
  tier?: string
}

export interface ModelList {
  models: ModelEntry[]
  /** The model this scope's pickers open on: the project's, else its workspace's; '' when none. */
  model: string
  /** What a chat send naming no model runs on — `model` when chat can answer on it here, else
      that provider's cheapest model that can. '' = nothing here can answer: the composer does not send. */
  chat_default_model: string
  /** `model !== ''`: no surface without its own pick may run when false. */
  ai_chosen: boolean
  /** Whose key acts per provider: the project's or the workspace's. */
  key_sources?: Record<string, import('../../utils/keyLookup').KeySource>
  /** The `runtime` values whose chat turn APPLIES the effort level a send carries
      (`devtools/api/chat_modes.py` `chat_effort_runtimes`). A laddered row outside it draws
      no dial in chat. */
  chat_effort_runtimes?: string[]
  /** The `runtime` values a chat turn runs on THIS server for THIS scope — the chat picker's
      roster (`devtools/api/chat_modes.py` `chat_runtimes`). */
  chat_runtimes?: string[]
  /** The same for a workflow agent step (`agent_runtimes`): a gateway only where steps are lit. */
  agent_runtimes?: string[]
}
