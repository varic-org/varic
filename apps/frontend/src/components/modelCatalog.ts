// The ONE projection from a raw GET /harnesses/ model row to the picker's
// CatalogModel — and it is spread-then-default, never a field-by-field pick.
//
// Three separate hand-written picks existed before this (HarnessSection's
// asCatalog, WorkflowsTab's asWorkflowCatalog, an inline map in ChatTab) and one
// of them silently dropped default_reasoning_level, so workflow agent nodes could
// never render the "(Anthropic default)" marker. Nobody noticed because a pick
// that forgets a field compiles perfectly. The spread is the structural fix: a
// new catalog field reaches every surface with zero code changes.
//
// The CATALOG_ROW brand turns that from a convention into a COMPILE error. The
// repo has no frontend test framework, so tsc is the only durable gate — any row
// built by hand fails typecheck with "Property '[CATALOG_ROW]' is missing", and
// the only way to mint one is to call toCatalogModels, which spreads.
//
// The only permitted transformation here is defaulting genuinely-absent fields.
// No picking, no renaming, no filtering.

const CATALOG_ROW: unique symbol = Symbol('catalogRow')

export interface CatalogModel {
  id: string
  name: string
  /** The vendor that owns the model — groups the picker's left list. */
  provider: string
  /** 'claude' | 'codex' | 'pi' | 'endpoint' — which CLI runs it. Never shown. */
  runtime: string
  /** Model-level flags: 'images', 'fast-mode', 'thinking-toggle', 'thinking-always'. */
  capabilities: string[]
  /** The model's OWN effort ladder, weakest → strongest, exactly as its runtime
      flag accepts the values (codex: low/medium/high/xhigh). Empty/absent = no
      runtime effort knob exists → no Reasoning section. */
  reasoning_levels?: string[]
  /** Tokens. 0/absent = unknown — the detail meta line omits it. */
  context_window?: number
  /** The level the model runs on. Every laddered row declares one (enforced by
      infra/scripts/gen_model_catalog.py --check), so the dial always has a level
      to arm and never has to invent one. */
  default_reasoning_level?: string
  /** A My model row's server: 'team' when the team's serves it (through Varic), else absent. */
  source?: string
  /** Stamped only by toCatalogModels(). Do not write by hand. */
  readonly [CATALOG_ROW]: true
}

/** The wire shape. Everything but id/name is optional — an older backend that
    returns only {id, name} still typechecks and still renders. */
export interface RawModelRow {
  id: string
  name: string
  provider?: string
  runtime?: string
  capabilities?: string[]
  reasoning_levels?: string[]
  context_window?: number
  default_reasoning_level?: string
  source?: string
}

// The spread comes FIRST so the explicit defaults win only where the field is
// genuinely absent — and so every field the row carries survives verbatim,
// including ones this file has never heard of.
export function toCatalogModels(rows: readonly RawModelRow[]): CatalogModel[] {
  return rows.map(m => ({
    ...m,
    provider: m.provider ?? '',
    runtime: m.runtime ?? 'claude',
    capabilities: m.capabilities ?? [],
    [CATALOG_ROW]: true as const,
  }))
}
