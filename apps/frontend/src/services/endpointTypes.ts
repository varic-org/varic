// "Your server" wire shapes, split out of endpointService.ts so the calls and the shapes
// they carry sit in siblings — the connectionService/connectionTypes convention. API types,
// so they stay beside their service rather than moving to src/types/.
// mirrors services/backend/devtools/schemas/endpoint.py — EndpointTestIn / EndpointWriteIn /
// EndpointStatusOut.

/**
 * WHAT A READ MAY SAY ABOUT A SERVER CONNECTION — presence and non-secrets only.
 *
 * `host` is `scheme://host[:port]`, NOT the address as typed: the orchestrator drops the
 * userinfo and the path on the way out, because `https://user:tok@box/v1` puts a secret
 * inside the field that is supposed to be the safe half. So this is a label to show, never
 * a value to put back in the URL input.
 *
 * `connected` is the ADDRESS, not the key. A keyless llama-server is a fully connected
 * server, which is why `token_set` is a genuinely independent flag rather than a detail of
 * `connected` — an empty one here is the keyless case, not a half-finished setup.
 */
/**
 * What the connect MEASURED about one model — `credentials_core/compat.py`'s record, keyed by
 * model id. Every field is the server's own answer or null: `window` is the served context
 * (never the trained one), `needs` is whether a fixed simple question finished inside the
 * bounded probe budget (`fits` / `exceeded` / `slow`), and `verdict` is the fit the SERVER
 * side computed from the budget formula (`ok` / `tight` / `exceeded` / `slow`) — computed
 * there so this side never re-derives the arithmetic in a second language. A model absent
 * from the record is unknown, and unknown says nothing.
 */
export interface ModelCompat {
  tools: string
  window: number | null
  window_source: string | null
  accepts: string[]
  needs: string | null
  needs_tokens: number | null
  verdict: string | null
}

export interface EndpointCompat {
  measured_at?: string
  models: Record<string, ModelCompat>
}

export interface EndpointStatus {
  connected: boolean
  host: string
  /** Discovered at validation time, in the order the server listed them. Model IDS ONLY —
   *  this list is the whole reason nobody has to type one. */
  models: string[]
  /**
   * Which of `models` the server said can only EMBED — bare ids, the same spelling, a subset.
   * Empty is "the server classified nothing", which is every model usable; it is never a
   * guess, and the name is never read (`ModelPicker/catalog.ts` says why).
   *
   * REQUIRED, NOT OPTIONAL, AND THAT IS THE POINT. `endpointService.statusOf` hand-enumerates
   * this shape for the desktop bridge lane — it is the one place in either lane that does —
   * so a required field makes tsc fail the day someone forgets it there. Optional, the
   * enumeration would compile while dropping the field, and the pane would tell the truth in
   * a browser and lie in the desktop app.
   */
  embedding_models: string[]
  /**
   * What the server answered when the probe handed it a TOOL — `'tools'`, `'no-tools'`, or
   * `'unknown'`. A property of the SERVER, not of a model: a box can serve this whole wire
   * and still hand a tool call back as ordinary text, and a turn that offered tools then
   * completes having read nothing.
   *
   * Only `'no-tools'` is ever acted on (`ModelPicker/catalog.ts` says why, and owns the
   * spelling). REQUIRED for `embedding_models`' reason, one field over: `statusOf`
   * hand-enumerates this shape, and an optional field would let the enumeration
   * compile while dropping it.
   */
  tool_support: string
  /** The compatibility record the connect stored. REQUIRED for `tool_support`'s reason:
   *  `statusOf` hand-enumerates this shape, and an optional field would let it compile while
   *  dropping the record on the desktop lane. `{ models: {} }` is the floor — nothing measured. */
  compat: EndpointCompat
  /** Whether a key is stored, never which. */
  token_set: boolean
  /** Test server results PER MODEL (D2) — statuses only. REQUIRED for `compat`'s reason;
   *  `{}` is no record: every model untested (E1). */
  checks: CheckRecord | Record<string, never>
}

/** What both the test and the save send. The same two fields on purpose — the save re-probes
 *  with them, so a client that skipped Test cannot store an address nobody reached. */
export interface EndpointIn {
  base_url: string
  token: string
  /**
   * THE FALLBACK FOR DISCOVERY, not a setting — and optional because almost nobody needs it.
   * The server's own listing is what spares everyone typing a model id, and it wins wherever
   * there is one; this is read only by a server that produced none. Sent on every probe once
   * the form has it, because a client that sent it only while a field was visible would drop
   * it the moment anything reset that state.
   */
  model?: string
  /** The finished Test server run a save stands on (R553). Absent, the server adopts the
   *  newest matching run of this person's, or answers 409 "test first". */
  check_run_id?: string
}

// ── Test server (R552–R554): `services/backend/devtools/endpoint_checks.py` ─────────────

export type CheckStatus = 'passed' | 'failed' | 'unsupported' | 'inconclusive' | 'skipped'
export type CheckTier = 'required' | 'recommended' | 'optional'
export type CheckRunState = 'queued' | 'running' | 'done' | 'failed' | 'cancelled'
export type CheckVerdict = 'ready' | 'ready_with_warnings' | 'not_ready' | 'stopped'
export type CheckWarningKind =
  | 'unconfirmed' | 'time_ran_out' | 'partial' | 'recommended'

/** One request a check made: what was sent and what came back, already redacted and capped
 *  server-side. Never a header, never a raw body. */
export interface CheckRequest {
  label: string
  sent: string
  got: string
  status: number | null
  ms: number | null
  first_ms: number | null
}

export interface CheckRow {
  id: string
  title: string
  tier: CheckTier
  status: CheckStatus
  reason: string
  /** n/3 checks: cases passed, of how many. Null for single-case checks. */
  passed: number | null
  total: number | null
  cases: { ok: boolean | null; note: string }[]
  requests: CheckRequest[]
  note: string
  features: string
  explain: string
  seq: number
}

/** The checks as listed before any run (`GET …/endpoint/checks/catalog/`). */
export interface CheckInfo {
  id: string
  title: string
  tier: CheckTier
  features: string
  explain: string
}

/** A page of a run. The roll-up fields arrive once it has ended. */
export interface CheckRun {
  run_id: string
  state: CheckRunState
  seq: number
  tested_model: string
  requested_model: string
  rows: CheckRow[]
  error: string
  verdict: CheckVerdict | ''
  /** Every required check that keeps Save shut: failed, or not reached before the clock. */
  blocking: string[]
  /** The part of `blocking` the clock never reached (D1): "test again" rather than "fix". */
  unfinished: string[]
  /** The part of `blocking` that is "Calls a tool"/"Runs agents" timing out (E3). */
  unconfirmed: string[]
  warnings: { id: string; kind: CheckWarningKind }[]
  models: string[]
  embedding_models: string[]
  needs_model: boolean
  requests: number
  min_window: number
  wire: string
  /** Seconds the run has sat queued with nothing picking it up (0 once it runs). */
  queued_s: number
  /** What the run is waiting on right now ("Your server is loading the model…"), or ''. */
  note: string
  /** The server accepted this plain-http address to an allowed private host (R797 §5), or ''. */
  http_note: string
}

export interface CheckRecord {
  v: number
  models: Record<string, CheckSummary>
}

export interface CheckSummary {
  v: number
  run_at: string
  tested_model: string
  verdict: CheckVerdict
  min_window: number
  blocking: string[]
  statuses: Record<string, { status: CheckStatus; passed: number | null; total: number | null }>
}
