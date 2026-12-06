// The harness wire shapes (`/api/devtools/harnesses/`): split out of projectTypes.ts at the
// file-size ceiling; `HarnessList`, the list's own answer, stays there with the rosters it carries.
// User-configurable harness: which models run each agent on a ticket run.
// Replaces the fixed intelligence-level tiers in Settings.
export type HarnessAgentKey = 'sherlock' | 'bughunter' | 'architect' | 'auditor'

export interface HarnessModel {
  id: string
  name: string
  // Added 2026-08-05 for the model picker. Optional so an older backend that
  // returns only {id, name} still typechecks and still renders.
  provider?: string
  /** 'claude' | 'codex' | 'pi' | 'endpoint' — which CLI runs it. Caption only. */
  runtime?: string
  capabilities?: string[]
  /** The model's own effort ladder, weakest → strongest (codex:
      low/medium/high/xhigh). Empty/absent = no runtime effort knob → the
      picker draws no thinking row (FB-19). */
  reasoning_levels?: string[]
  /** Tokens (picker detail meta line, "200k context"). 0/absent = unknown. */
  context_window?: number
  /** The level the model runs on when nothing is armed — the picker's
      "({Provider} default)" Reasoning-card marker. ''/absent = no marker. */
  default_reasoning_level?: string
  /** Legacy short names ('opus', 'haiku') older workflow nodes were saved with.
      Lets the builder label a stored alias without a hand-copied map. */
  aliases?: string[]
  /** 'cheap' | 'mid' | 'best' | 'frontier'. Lets the UI say what a vendor's crew
      is made of by reading the catalog, instead of a second copy of the tier
      table here that rots the moment a model is added. */
  tier?: string
  /** A My model row's server: 'team' for the team's (through Varic), '' for this computer's or
      the project's own. */
  source?: string
}

export interface Harness {
  // Builtin slug ('fast'/'balanced'/'quality') or a custom hex id — NOT numeric.
  id: string
  name: string
  description: string
  is_builtin: boolean
  worker_model: string
  review_model: string
  /** Per-slot reasoning effort (FB-19). null/absent = unset — the model runs on
      its own default. Only ever a value from that model's reasoning_levels. */
  worker_effort?: string | null
  review_effort?: string | null
  premap_enabled: boolean
  arch_review_enabled: boolean
  // Absent key = that agent inherits the review model.
  agent_models: Partial<Record<HarnessAgentKey, string>>
  /** Set only on the three VENDOR built-ins ('anthropic' | 'openai' | 'google').
      Lets a picker show a connection status per row and default from what the
      user connected. Empty on legacy tier harnesses and on customs. */
  provider?: string
  /** Whether a human picks this by hand. False for the legacy Fast/Balanced/
      Quality (still resolvable, so old projects keep working) and for quick_fix,
      which the comment-fix workflow stamps per ticket. */
  listed?: boolean
  /** A TEAM harness: its workspace's, seen and changed by every member, and the only custom
      harness that may be the team's default. */
  team?: boolean
}

export interface HarnessInput {
  /** Makes a TEAM harness of that workspace (on the Varic server). Absent: the caller's own. */
  workspace_id?: number
  name: string
  description: string
  worker_model: string
  review_model: string
  /** '' clears a stored effort (the slot's model has no thinking levels or the
      user never picked one); a value must be in the model's reasoning_levels. */
  worker_effort: string
  review_effort: string
  premap_enabled: boolean
  arch_review_enabled: boolean
  agent_models: Partial<Record<HarnessAgentKey, string>>
}
