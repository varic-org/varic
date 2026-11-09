// KEEP IN SYNC with the backend's ninja schemas for the extension ingest endpoint
// (services/backend/devtools/schemas/extension.py — the envelope + entry family).
// Hand-mirrored, same reasoning as src/types/target.ts.

import type { Rect, ScrollOffset, TargetPacket } from './target'

/**
 * TWO version numbers, and they are not the same thing.
 * - `envelope` drives BEHAVIOR. Breaking envelope changes only; expected to stay 1 for a
 *   long time. Never reject a higher minor, an unknown field, or an unknown enum value.
 * - `client` drives per-build BUG WORKAROUNDS. It is the extension build string.
 * Conflating them is how you end up unable to work around one broken build.
 */
export interface SchemaVersion {
  envelope: number
  client: string
}

// 2: superseded entries moved OUT of `entries` into their own array, so `entries` is the
// live set by construction rather than by seven readers each remembering to filter it.
export const ENVELOPE_VERSION = 2

/**
 * What this install can do. Declared, never feature-detected by field presence — that is
 * how the backend decides whether a question is even deliverable to this install.
 *
 * The negotiation machinery is DEFERRED past the proof of concept (nothing reads this
 * yet). The FIELD is kept because it cannot be added later without a store release,
 * and every packet already logged would lack it forever. General rule: defer the machinery,
 * keep the field — fields are cheap and unrecoverable, machinery is expensive and can be
 * added at any time.
 */
export type Capability =
  | 'answer_questions'
  | 'crops'
  | 'devtools_diff'
  | 'recapture'
  | 'region'

export type BranchSource = 'default' | 'remembered_per_domain' | 'user_selected'

export interface SitePointer {
  origin: string
  /** A HINT ONLY, never trusted. The backend resolves origin -> project itself and logs a
   * mismatch — which is how a designer marking up staging with the extension pointed at
   * prod gets caught. */
  project_hint?: number
  branch: string
  branch_source: BranchSource
}

export interface RouteHint {
  guess: string
  evidence: string[]
  confidence: 'low' | 'medium' | 'high'
}

export interface PageContext {
  url: string
  path: string
  query: Record<string, string>
  title: string
  route_hint?: RouteHint
  referrer: string
  lang: string
}

export interface Environment {
  viewport: { w: number; h: number }
  dpr: number
  zoom: number
  /** OQ-4: the CHOICE of unit stays open; the LABELING never was optional. Everything
   * geometric in this packet is CSS pixels, and the packet says so. */
  units: 'css-px'
  color_scheme: 'light' | 'dark'
  prefers_reduced_motion: boolean
  user_agent: string
  captured_at: string
}

export interface BuildHint {
  kind: 'meta' | 'global' | 'header' | 'asset' | 'sourcemap'
  name: string
  value: string
}

export interface AssetRef {
  asset_id: string
  role: 'viewport_screenshot' | 'crop' | 'element_screenshot'
  media_type: string
  w: number
  h: number
  bytes: number
  sha256: string
}

/** On the wire. `measure` is sent by Pick's Shift-click (no longer a mode of its own), and
 *  `draw` is read-only since 2026-10-13: nothing sends it, stored packets still carry it. */
export type CaptureMode =
  | 'pick'
  | 'measure'
  | 'region'
  | 'draw'
  | 'devtools_capture'

/**
 * Mode-specific payload. OPEN and unvalidated on purpose: a new capture mode is a new
 * `mode` string plus a new `intent` blob, and a backend that has never heard of it stores
 * it, logs it, and routes it to a generic handler. No 400.
 *
 * Deliberately NOT typed as a closed union — closing it here would make adding a mode a
 * Chrome Web Store release, which is the exact cost this schema exists to avoid.
 */
export interface EntryIntent {
  kind: string
  [key: string]: unknown
}

/**
 * One mark the designer made.
 *
 * NOTE ON WHAT IS ABSENT, so nobody adds it later: there is no `priority`, no `severity`
 * and no `effort`. Those are judgements the designer has no basis for and the resolver will
 * learn from data. A field that gets filled with a guess is worse than an absent one,
 * because the consumer cannot tell a guess from a signal.
 */
export interface PacketEntry {
  entry_id: string
  mode: CaptureMode
  created_at: string
  /** Designer free text. Always allowed, always optional, always the agent's tiebreaker. */
  note: string
  /**
   * The entry_id this one replaces. Present on EVERY entry, not just DevTools captures:
   * re-capture semantics generalize, and the packet is a STATE, not a log. The replaced
   * entry moves to the packet's `superseded` array (envelope 2) — it is provenance, and
   * keeping it inline meant every reader had to filter it back out.
   */
  supersedes?: string
  /** Ids into the packet's top-level `targets` map. Never inline target objects. */
  targets: string[]
  intent: EntryIntent
  /**
   * WHERE THIS MARK WAS MADE. The envelope's `page` records where the session began; a
   * designer may mark up /pricing, walk to /demo in the same tab, and mark again, and both
   * marks ride ONE build. Without this the second mark is submitted as though it happened
   * on the first page — and the route is the single thing that tells the resolver which
   * instance of a shared component the designer meant.
   *
   * Stamped at the moment the mark is made, not on navigation: a single-page app changes
   * route with `pushState` and never re-injects the content script, so anything that waits
   * for a page load would miss exactly the case a designer hits most.
   */
  page?: PageContext
}

/** Region/measurement geometry shared by the area modes. Re-exported for entry builders. */
export interface AreaGeometry {
  rect: Rect
  scroll: ScrollOffset
}

/**
 * The evidence packet. Closed envelope, open payloads.
 *
 * The backend validates exactly: `v`/`schema`, `build_id`, `mode`-required targets, `site`,
 * `page`, `client`. Everything else is carried through to the resolver as opaque JSON, and
 * anything questionable comes back as a `warnings[]` entry on the 202, never a failure.
 */
export interface EvidencePacket {
  /**
   * A bare version marker with nothing reading it yet — kept deliberately (see Capability).
   * A backend can always start treating ABSENT as v0 later; it can never recover a number
   * that was not recorded at the time.
   */
  v: 1
  schema: SchemaVersion
  capabilities: Capability[]

  build_id: string
  created_at: string
  /**
   * Generated ONCE when Build is pressed — never per HTTP attempt, or a retry defeats the
   * whole point. Equal to `build_id` by construction today; kept as its own field because
   * the two are conceptually different (one identifies the build, one deduplicates the
   * submission) and a future queued/offline path may resubmit under a new build id.
   */
  idempotency_key: string

  site: SitePointer
  page: PageContext
  environment: Environment
  build_hints: BuildHint[]
  assets: AssetRef[]

  /** Top-level map, keyed by target_id. An element picked by three marks is captured once. */
  targets: Record<string, TargetPacket>
  entries: PacketEntry[]
  /**
   * The entries a later capture REPLACED. Provenance only — nothing acts on these.
   *
   * They used to live inline in `entries`, which made "what is actually in this build"
   * a question every reader had to re-answer. Now `entries` IS the answer.
   */
  superseded: PacketEntry[]
}

export type { Rect, ScrollOffset, TargetPacket }
